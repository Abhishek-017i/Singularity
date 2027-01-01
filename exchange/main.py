"""Contract 2 v1.0 TCP/JSON Limit Order Book & Matching Engine server.

CLI contract (from horizon.yaml):
    python exchange/main.py --port {port} [--host 0.0.0.0]

Follows Singularity Contract 2 Spec v1.0 strictly:
- Line-delimited JSON, UTF-8 without BOM, max 4,096 bytes per line (newline included).
- Prices are integers in paise; tick is 1, 5, or 10 (starts at 1; changed only by reset).
- Strict integer checks (rejects bool, float, string).
- Exact reply ordering under one lock: ack -> fills (incoming then resting) -> cancelled -> book_update to ALL.
- reset clears book, orders, used client_ids, last_trade, and broadcasts book_update with seq=0 (no ack).
- Disconnected clients' resting orders remain live until filled or reset.
"""

from __future__ import annotations

import argparse
import json
import socket
import threading
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple


MAX_LINE_BYTES = 4096
MAX_CLIENT_ID_LEN = 32
TOP_LEVELS = 5
VALID_TICKS = (1, 5, 10)
UTF8_BOM = b"\xef\xbb\xbf"


def _is_int(value: Any) -> bool:
    """Strict integer check: rejects bool, float, and string."""
    return type(value) is int


@dataclass
class OrderRecord:
    order_id: int
    client_id: str
    conn_id: int
    side: str  # "buy" or "sell"
    order_type: str  # "limit" or "market"
    price: int  # paise (0 for market)
    remaining: int
    status: str  # "RESTING", "FILLED", "CANCELLED"


Outgoing = List[Tuple[Optional[int], Dict[str, Any]]]
# target conn_id -> message; target None means broadcast to ALL active connections


class MatchingEngine:
    """Thread-safe Contract 2 v1.0 matching engine using exact integer paise."""

    def __init__(self, tick: int = 1) -> None:
        if not _is_int(tick) or tick not in VALID_TICKS:
            raise ValueError(f"tick must be one of {VALID_TICKS}")
        self._lock = threading.RLock()
        self._tick: int = tick
        self._bids: Dict[int, Deque[OrderRecord]] = {}
        self._asks: Dict[int, Deque[OrderRecord]] = {}
        self._orders: Dict[int, OrderRecord] = {}
        self._used_client_ids: Dict[int, set[str]] = {}
        self._next_order_id: int = 1
        self._next_trade_id: int = 1
        self._seq: int = 0
        self._last_trade: Optional[int] = None

    @property
    def tick(self) -> int:
        return self._tick

    def _make_book_update(self, *, increment: bool = True) -> Dict[str, Any]:
        if increment:
            self._seq += 1
        bid_prices = sorted(self._bids.keys(), reverse=True)[:TOP_LEVELS]
        ask_prices = sorted(self._asks.keys())[:TOP_LEVELS]
        bids = [[p, sum(o.remaining for o in self._bids[p])] for p in bid_prices if self._bids[p]]
        asks = [[p, sum(o.remaining for o in self._asks[p])] for p in ask_prices if self._asks[p]]
        return {
            "type": "book_update",
            "seq": self._seq,
            "bids": bids,
            "asks": asks,
            "last_trade": self._last_trade,
        }

    def _malformed(self, conn_id: int) -> Outgoing:
        return [
            (conn_id, {"type": "error", "reason": "malformed"}),
            (None, self._make_book_update()),
        ]

    def process_raw_line(self, conn_id: int, raw_line: bytes) -> Outgoing:
        """Validate transport + JSON + schema and execute one command under lock."""
        with self._lock:
            if len(raw_line) > MAX_LINE_BYTES:
                return self._malformed(conn_id)
            if raw_line.startswith(UTF8_BOM):
                return self._malformed(conn_id)
            try:
                text = raw_line.decode("utf-8")
            except UnicodeDecodeError:
                return self._malformed(conn_id)

            stripped = text.strip()
            if not stripped:
                return self._malformed(conn_id)

            try:
                decoder = json.JSONDecoder()
                msg, end = decoder.raw_decode(stripped)
            except json.JSONDecodeError:
                return self._malformed(conn_id)

            # Reject trailing data / multiple JSON objects on one line
            if stripped[end:].strip():
                return self._malformed(conn_id)

            return self._process_message(conn_id, msg)

    def _process_message(self, conn_id: int, msg: Any) -> Outgoing:
        if not isinstance(msg, dict):
            return self._malformed(conn_id)

        msg_type = msg.get("type")
        if not isinstance(msg_type, str):
            return self._malformed(conn_id)

        if msg_type == "new_order":
            return self._handle_new_order(conn_id, msg)
        if msg_type == "cancel":
            return self._handle_cancel(conn_id, msg)
        if msg_type == "reset":
            return self._handle_reset(conn_id, msg)
        return self._malformed(conn_id)

    def _reject_new_order(self, conn_id: int, client_id: str, reason: str) -> Outgoing:
        return [
            (
                conn_id,
                {
                    "type": "ack",
                    "for": "new_order",
                    "client_id": client_id,
                    "status": "rejected",
                    "reason": reason,
                },
            ),
            (None, self._make_book_update()),
        ]

    def _reject_cancel(self, conn_id: int, order_id: int, reason: str) -> Outgoing:
        return [
            (
                conn_id,
                {
                    "type": "ack",
                    "for": "cancel",
                    "order_id": order_id,
                    "status": "rejected",
                    "reason": reason,
                },
            ),
            (None, self._make_book_update()),
        ]

    def _handle_new_order(self, conn_id: int, msg: Dict[str, Any]) -> Outgoing:
        # Section 8 malformed checks BEFORE Section 7 rejection reasons
        client_id = msg.get("client_id")
        if not isinstance(client_id, str) or not (1 <= len(client_id) <= MAX_CLIENT_ID_LEN):
            return self._malformed(conn_id)

        if "order_type" in msg:
            order_type = msg["order_type"]
            if not isinstance(order_type, str) or order_type not in ("limit", "market"):
                return self._malformed(conn_id)
        else:
            order_type = "limit"

        # Record client_id as used on this connection even if rejected (ME-26).
        # Check duplicate AFTER bad_side, bad_qty, bad_price, off_tick per Section 7.
        used = self._used_client_ids.setdefault(conn_id, set())
        is_duplicate = client_id in used
        used.add(client_id)

        # Section 7 exact rejection priority:
        # 1. bad_side
        side = msg.get("side")
        if not isinstance(side, str) or side not in ("buy", "sell"):
            return self._reject_new_order(conn_id, client_id, "bad_side")

        # 2. bad_qty
        qty = msg.get("qty")
        if not _is_int(qty) or qty < 1:
            return self._reject_new_order(conn_id, client_id, "bad_qty")

        # 3. bad_price & 4. off_tick (limit orders only)
        price = 0
        if order_type == "limit":
            raw_price = msg.get("price")
            if not _is_int(raw_price) or raw_price <= 0:
                return self._reject_new_order(conn_id, client_id, "bad_price")
            if raw_price % self._tick != 0:
                return self._reject_new_order(conn_id, client_id, "off_tick")
            price = raw_price

        # 5. duplicate_client_id
        if is_duplicate:
            return self._reject_new_order(conn_id, client_id, "duplicate_client_id")

        order_id = self._next_order_id
        self._next_order_id += 1
        order = OrderRecord(
            order_id=order_id,
            client_id=client_id,
            conn_id=conn_id,
            side=side,
            order_type=order_type,
            price=price,
            remaining=qty,
            status="PENDING",
        )
        self._orders[order_id] = order

        outgoing: Outgoing = [
            (
                conn_id,
                {
                    "type": "ack",
                    "for": "new_order",
                    "client_id": client_id,
                    "order_id": order_id,
                    "status": "accepted",
                },
            )
        ]

        # Match: best price first, FIFO at each price level, fill at resting price
        opposite = self._asks if side == "buy" else self._bids
        while order.remaining > 0 and opposite:
            best_price = min(opposite.keys()) if side == "buy" else max(opposite.keys())
            if order_type == "limit":
                if side == "buy" and best_price > order.price:
                    break
                if side == "sell" and best_price < order.price:
                    break

            queue = opposite[best_price]
            while queue and order.remaining > 0:
                resting = queue[0]
                fill_qty = min(order.remaining, resting.remaining)
                trade_id = self._next_trade_id
                self._next_trade_id += 1
                fill_price = resting.price

                order.remaining -= fill_qty
                resting.remaining -= fill_qty
                self._last_trade = fill_price

                if resting.remaining == 0:
                    queue.popleft()
                    resting.status = "FILLED"

                # Incoming order's fill FIRST, then resting order's fill
                outgoing.append(
                    (
                        order.conn_id,
                        {
                            "type": "fill",
                            "order_id": order.order_id,
                            "trade_id": trade_id,
                            "side": order.side,
                            "price": fill_price,
                            "qty": fill_qty,
                            "remaining": order.remaining,
                        },
                    )
                )
                outgoing.append(
                    (
                        resting.conn_id,
                        {
                            "type": "fill",
                            "order_id": resting.order_id,
                            "trade_id": trade_id,
                            "side": resting.side,
                            "price": fill_price,
                            "qty": fill_qty,
                            "remaining": resting.remaining,
                        },
                    )
                )

            if not queue:
                del opposite[best_price]

        if order.remaining == 0:
            order.status = "FILLED"
        elif order_type == "market":
            unfilled = order.remaining
            order.remaining = 0
            order.status = "CANCELLED"
            outgoing.append(
                (
                    conn_id,
                    {
                        "type": "cancelled",
                        "order_id": order.order_id,
                        "remaining": unfilled,
                        "reason": "market_unfilled",
                    },
                )
            )
        else:
            levels = self._bids if side == "buy" else self._asks
            levels.setdefault(order.price, deque()).append(order)
            order.status = "RESTING"

        outgoing.append((None, self._make_book_update()))
        return outgoing

    def _handle_cancel(self, conn_id: int, msg: Dict[str, Any]) -> Outgoing:
        order_id = msg.get("order_id")
        if not _is_int(order_id):
            return self._malformed(conn_id)

        order = self._orders.get(order_id)
        if order is None:
            return self._reject_cancel(conn_id, order_id, "unknown_order")
        if order.status == "FILLED":
            return self._reject_cancel(conn_id, order_id, "already_filled")
        if order.status == "CANCELLED":
            return self._reject_cancel(conn_id, order_id, "already_cancelled")
        if order.conn_id != conn_id:
            return self._reject_cancel(conn_id, order_id, "not_owner")

        levels = self._bids if order.side == "buy" else self._asks
        queue = levels.get(order.price)
        if queue is not None:
            try:
                queue.remove(order)
            except ValueError:
                pass
            if not queue:
                del levels[order.price]

        removed = order.remaining
        order.remaining = 0
        order.status = "CANCELLED"

        return [
            (
                conn_id,
                {
                    "type": "ack",
                    "for": "cancel",
                    "order_id": order.order_id,
                    "status": "cancelled",
                    "remaining": removed,
                },
            ),
            (None, self._make_book_update()),
        ]

    def _handle_reset(self, conn_id: int, msg: Dict[str, Any]) -> Outgoing:
        if "tick" in msg:
            new_tick = msg["tick"]
            if not _is_int(new_tick) or new_tick not in VALID_TICKS:
                return self._malformed(conn_id)
            self._tick = new_tick

        self._bids.clear()
        self._asks.clear()
        self._orders.clear()
        self._used_client_ids.clear()
        self._last_trade = None
        self._seq = 0
        # Section 9: reset replies with book_update seq=0 to every client, and NO ack.
        return [(None, self._make_book_update(increment=False))]


class ExchangeServer:
    """Multi-client TCP server delivering Contract 2 v1.0 messages strictly in order."""

    def __init__(self, host: str = "0.0.0.0", port: int = 9000, tick: int = 1) -> None:
        self.host = host
        self.port = port
        self.engine = MatchingEngine(tick=tick)
        self._sock: Optional[socket.socket] = None
        self._stop_event = threading.Event()
        self._clients_lock = threading.Lock()
        self._clients: Dict[int, socket.socket] = {}
        self._dispatch_lock = threading.Lock()
        self._next_conn_id = 1
        self.bound_port: int = port

    def start(self) -> int:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.host, self.port))
        srv.listen(64)
        srv.settimeout(0.5)
        self._sock = srv
        self.bound_port = srv.getsockname()[1]
        return self.bound_port

    def serve_forever(self) -> None:
        if self._sock is None:
            self.start()
        assert self._sock is not None
        while not self._stop_event.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            with self._clients_lock:
                cid = self._next_conn_id
                self._next_conn_id += 1
                self._clients[cid] = conn
            t = threading.Thread(target=self._handle_client, args=(cid, conn), daemon=True)
            t.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        with self._clients_lock:
            conns = list(self._clients.values())
            self._clients.clear()
        for c in conns:
            try:
                c.close()
            except OSError:
                pass

    def _encode(self, msg: Dict[str, Any]) -> bytes:
        return (json.dumps(msg, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")

    def _send_to(self, target: Optional[int], msg: Dict[str, Any]) -> None:
        data = self._encode(msg)
        if target is None:
            with self._clients_lock:
                targets = list(self._clients.items())
            for cid, sock in targets:
                try:
                    sock.sendall(data)
                except OSError:
                    pass
        else:
            with self._clients_lock:
                sock = self._clients.get(target)
            if sock is not None:
                try:
                    sock.sendall(data)
                except OSError:
                    pass

    def _dispatch_line(self, conn_id: int, raw_line: bytes) -> None:
        # Serialize processing + delivery so every client observes messages in exact spec order
        with self._dispatch_lock:
            outgoing = self.engine.process_raw_line(conn_id, raw_line)
            for target, msg in outgoing:
                self._send_to(target, msg)

    def _handle_client(self, conn_id: int, conn: socket.socket) -> None:
        buf = bytearray()
        discarding = False
        try:
            while not self._stop_event.is_set():
                try:
                    chunk = conn.recv(4096)
                except OSError:
                    break
                if not chunk:
                    break
                buf.extend(chunk)
                while True:
                    nl = buf.find(b"\n")
                    if nl == -1:
                        if discarding:
                            buf.clear()
                        elif len(buf) > MAX_LINE_BYTES:
                            buf.clear()
                            discarding = True
                        break
                    raw_line = bytes(buf[: nl + 1])
                    del buf[: nl + 1]
                    if discarding:
                        discarding = False
                        self._dispatch_line(conn_id, b"x" * (MAX_LINE_BYTES + 1))
                    else:
                        self._dispatch_line(conn_id, raw_line)
        finally:
            # ME-30: disconnect removes socket only; resting orders remain live in the book
            with self._clients_lock:
                self._clients.pop(conn_id, None)
            try:
                conn.close()
            except OSError:
                pass


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Genesis 2.0 Contract 2 v1.0 TCP/JSON Exchange.")
    parser.add_argument("--host", default="0.0.0.0", help="Bind host (default: 0.0.0.0)")
    parser.add_argument("--port", required=True, type=int, help="TCP port to listen on")
    args = parser.parse_args(argv)

    server = ExchangeServer(host=args.host, port=args.port)
    server.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
