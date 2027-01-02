"""TCP/JSON Limit Order Book & Matching Engine server (Contract 2).

CLI contract (from horizon.yaml):
    python exchange/main.py --port {port} [--host 0.0.0.0] [--tick 0.01]

Speaks line-delimited JSON (UTF-8, max 4096 bytes including newline) over TCP.
All matching runs under a single engine lock for strict price-time priority
and deterministic concurrency safety.
"""

from __future__ import annotations

import argparse
import json
import socket
import threading
from collections import deque
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Deque, Dict, List, Optional, Tuple


MAX_LINE_BYTES = 4096
MAX_CLIENT_ID_LEN = 32
TOP_LEVELS = 5
DEFAULT_TICK = Decimal("0.01")


@dataclass
class EngineOrder:
    order_id: str
    client_id: str
    conn_id: int
    side: str  # "buy" or "sell"
    order_type: str  # "limit" or "market"
    price_ticks: int  # 0 for market orders
    remaining: int
    status: str  # "RESTING", "FILLED", "CANCELLED", "EXPIRED"
    seq: int


class MatchingEngine:
    """Thread-safe single-security LOB with integer-tick exact arithmetic."""

    def __init__(self, tick: Decimal = DEFAULT_TICK) -> None:
        self._lock = threading.RLock()
        self._tick: Decimal = tick
        self._bids: Dict[int, Deque[EngineOrder]] = {}
        self._asks: Dict[int, Deque[EngineOrder]] = {}
        self._orders_by_key: Dict[Tuple[int, str], EngineOrder] = {}
        self._orders_by_id: Dict[str, List[EngineOrder]] = {}
        self._seen_ids_by_conn: Dict[int, set[str]] = {}
        self._seq: int = 1
        self._last_trade: Optional[float] = None
        self._conn_clients: Dict[int, str] = {}

    def _to_float_price(self, price_ticks: int) -> float:
        return float(self._tick * price_ticks)

    def _parse_tick_price(self, raw: Any) -> Tuple[Optional[int], Optional[str]]:
        if raw is None or isinstance(raw, bool):
            return None, "bad_price"
        try:
            dec = Decimal(str(raw))
        except (InvalidOperation, ValueError):
            return None, "bad_price"
        if not dec.is_finite() or dec <= 0:
            return None, "bad_price"
        quotient = dec / self._tick
        if quotient != quotient.to_integral_value():
            return None, "off_tick"
        return int(quotient), None

    def _parse_qty(self, raw: Any) -> Optional[int]:
        if raw is None or isinstance(raw, bool):
            return None
        if isinstance(raw, int):
            return raw if raw > 0 else None
        if isinstance(raw, float) and raw.is_integer():
            val = int(raw)
            return val if val > 0 else None
        return None

    def _normalize_side(self, raw: Any) -> Optional[str]:
        if not isinstance(raw, str):
            return None
        s = raw.strip().lower()
        if s in ("buy", "b"):
            return "buy"
        if s in ("sell", "s"):
            return "sell"
        return None

    def _normalize_order_type(self, raw: Any) -> Optional[str]:
        if raw is None:
            return "limit"
        if not isinstance(raw, str):
            return None
        t = raw.strip().lower()
        if t in ("limit", "l"):
            return "limit"
        if t in ("market", "m"):
            return "market"
        return None

    def book_update(self) -> Dict[str, Any]:
        """Snapshot top 5 summed price levels per side."""
        with self._lock:
            bid_prices = sorted(self._bids.keys(), reverse=True)[:TOP_LEVELS]
            ask_prices = sorted(self._asks.keys())[:TOP_LEVELS]
            bids = [
                [self._to_float_price(p), sum(o.remaining for o in self._bids[p])]
                for p in bid_prices
                if self._bids[p]
            ]
            asks = [
                [self._to_float_price(p), sum(o.remaining for o in self._asks[p])]
                for p in ask_prices
                if self._asks[p]
            ]
            return {
                "type": "book_update",
                "bids": bids,
                "asks": asks,
                "last_trade": self._last_trade,
            }

    def process_message(self, conn_id: int, msg: Any) -> List[Dict[str, Any]]:
        """Process one decoded JSON message and return ordered response messages."""
        with self._lock:
            if not isinstance(msg, dict):
                return [{"type": "error", "reason": "bad_message"}, self.book_update()]

            msg_type = msg.get("type")
            if not isinstance(msg_type, str):
                return [{"type": "error", "reason": "bad_message"}, self.book_update()]

            kind = msg_type.strip().lower()
            if kind == "new_order":
                return self._handle_new_order(conn_id, msg)
            if kind == "cancel":
                return self._handle_cancel(conn_id, msg)
            if kind == "reset":
                return self._handle_reset(msg)
            return [{"type": "error", "reason": "unknown_type"}, self.book_update()]

    def _reject(self, order_id: Any, reason: str) -> List[Dict[str, Any]]:
        return [
            {"type": "reject", "order_id": order_id, "reason": reason},
            self.book_update(),
        ]

    def _handle_new_order(self, conn_id: int, msg: Dict[str, Any]) -> List[Dict[str, Any]]:
        raw_oid = msg.get("order_id", msg.get("id"))
        if not isinstance(raw_oid, str) or not raw_oid or any(c.isspace() for c in raw_oid):
            return self._reject(raw_oid, "bad_id")
        order_id = raw_oid

        seen = self._seen_ids_by_conn.setdefault(conn_id, set())
        if order_id in seen:
            return self._reject(order_id, "duplicate_id")
        # ME-26: reserve valid order_id even if the order is subsequently rejected
        seen.add(order_id)

        raw_cid = msg.get("client_id", msg.get("client"))
        if raw_cid is None:
            raw_cid = self._conn_clients.get(conn_id, f"conn-{conn_id}")
        if not isinstance(raw_cid, str) or not raw_cid or len(raw_cid) > MAX_CLIENT_ID_LEN:
            return self._reject(order_id, "bad_client")
        client_id = raw_cid
        self._conn_clients[conn_id] = client_id

        side = self._normalize_side(msg.get("side"))
        if side is None:
            return self._reject(order_id, "bad_side")

        order_type = self._normalize_order_type(msg.get("order_type", msg.get("ord_type")))
        if order_type is None:
            return self._reject(order_id, "bad_type")

        qty = self._parse_qty(msg.get("qty", msg.get("quantity")))
        if qty is None:
            return self._reject(order_id, "bad_qty")

        price_ticks = 0
        if order_type == "limit":
            parsed_price, err = self._parse_tick_price(msg.get("price"))
            if err is not None or parsed_price is None:
                return self._reject(order_id, err or "bad_price")
            price_ticks = parsed_price

        order = EngineOrder(
            order_id=order_id,
            client_id=client_id,
            conn_id=conn_id,
            side=side,
            order_type=order_type,
            price_ticks=price_ticks,
            remaining=qty,
            status="PENDING",
            seq=self._seq,
        )
        self._seq += 1
        self._orders_by_key[(conn_id, order_id)] = order
        self._orders_by_id.setdefault(order_id, []).append(order)

        replies: List[Dict[str, Any]] = [
            {
                "type": "ack",
                "order_id": order_id,
                "client_id": client_id,
                "status": "accepted",
            }
        ]

        # Match against opposite side (price-time priority, fill at resting price)
        opposite = self._asks if side == "buy" else self._bids
        while order.remaining > 0 and opposite:
            best_price = min(opposite.keys()) if side == "buy" else max(opposite.keys())
            if order_type == "limit":
                if side == "buy" and best_price > order.price_ticks:
                    break
                if side == "sell" and best_price < order.price_ticks:
                    break

            queue = opposite[best_price]
            while queue and order.remaining > 0:
                resting = queue[0]
                fill_qty = min(order.remaining, resting.remaining)
                fill_price = self._to_float_price(resting.price_ticks)
                order.remaining -= fill_qty
                resting.remaining -= fill_qty
                self._last_trade = fill_price

                if resting.remaining == 0:
                    queue.popleft()
                    resting.status = "FILLED"

                replies.append(
                    {
                        "type": "fill",
                        "incoming_id": order.order_id,
                        "resting_id": resting.order_id,
                        "price": fill_price,
                        "qty": fill_qty,
                        "quantity": fill_qty,
                        "maker_client_id": resting.client_id,
                        "taker_client_id": order.client_id,
                    }
                )

            if not queue:
                del opposite[best_price]

        if order.remaining == 0:
            order.status = "FILLED"
        elif order_type == "market":
            unfilled = order.remaining
            order.remaining = 0
            order.status = "EXPIRED"
            replies.append(
                {
                    "type": "cancel",
                    "order_id": order.order_id,
                    "qty": unfilled,
                    "cancelled_qty": unfilled,
                    "remaining": 0,
                    "reason": "market_unfilled",
                }
            )
        else:
            levels = self._bids if side == "buy" else self._asks
            levels.setdefault(order.price_ticks, deque()).append(order)
            order.status = "RESTING"

        replies.append(self.book_update())
        return replies

    def _handle_cancel(self, conn_id: int, msg: Dict[str, Any]) -> List[Dict[str, Any]]:
        raw_oid = msg.get("order_id", msg.get("id"))
        if not isinstance(raw_oid, str) or not raw_oid:
            return self._reject(raw_oid, "unknown_order")

        # Look up on this connection first; fall back to global by order_id for cross-conn ownership checks
        order = self._orders_by_key.get((conn_id, raw_oid))
        if order is None:
            candidates = self._orders_by_id.get(raw_oid)
            if not candidates:
                return self._reject(raw_oid, "unknown_order")
            order = candidates[-1]

        req_cid = msg.get("client_id", msg.get("client"))
        if req_cid is None:
            req_cid = self._conn_clients.get(conn_id)
        if req_cid is not None and req_cid != order.client_id:
            return self._reject(raw_oid, "not_owner")
        if req_cid is None and order.conn_id != conn_id:
            return self._reject(raw_oid, "not_owner")

        if order.status == "FILLED":
            return self._reject(raw_oid, "already_filled")
        if order.status == "CANCELLED":
            return self._reject(raw_oid, "already_cancelled")
        if order.status != "RESTING":
            return self._reject(raw_oid, "already_cancelled")

        levels = self._bids if order.side == "buy" else self._asks
        queue = levels.get(order.price_ticks)
        if queue is not None:
            try:
                queue.remove(order)
            except ValueError:
                pass
            if not queue:
                del levels[order.price_ticks]

        cancelled = order.remaining
        order.remaining = 0
        order.status = "CANCELLED"
        return [
            {
                "type": "cancel",
                "order_id": order.order_id,
                "qty": cancelled,
                "cancelled_qty": cancelled,
                "remaining": 0,
            },
            self.book_update(),
        ]

    def _handle_reset(self, msg: Dict[str, Any]) -> List[Dict[str, Any]]:
        raw_tick = msg.get("tick", msg.get("tick_size"))
        if raw_tick is not None:
            if isinstance(raw_tick, bool):
                return [{"type": "error", "reason": "bad_tick"}, self.book_update()]
            try:
                new_tick = Decimal(str(raw_tick))
            except (InvalidOperation, ValueError):
                return [{"type": "error", "reason": "bad_tick"}, self.book_update()]
            if not new_tick.is_finite() or new_tick <= 0:
                return [{"type": "error", "reason": "bad_tick"}, self.book_update()]
            self._tick = new_tick

        self._bids.clear()
        self._asks.clear()
        self._orders_by_key.clear()
        self._orders_by_id.clear()
        self._seen_ids_by_conn.clear()
        self._last_trade = None
        self._seq = 1
        return [
            {"type": "ack", "status": "reset", "tick": float(self._tick)},
            self.book_update(),
        ]


class ExchangeServer:
    """Multi-client line-delimited JSON TCP server wrapping MatchingEngine."""

    def __init__(self, host: str = "0.0.0.0", port: int = 9000, tick: Decimal = DEFAULT_TICK) -> None:
        self.host = host
        self.port = port
        self.engine = MatchingEngine(tick=tick)
        self._sock: Optional[socket.socket] = None
        self._stop_event = threading.Event()
        self._next_conn_id = 1
        self._conn_lock = threading.Lock()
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
            with self._conn_lock:
                cid = self._next_conn_id
                self._next_conn_id += 1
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

    @staticmethod
    def _send_lines(conn: socket.socket, messages: List[Dict[str, Any]]) -> None:
        payload = "".join(json.dumps(m, separators=(",", ":")) + "\n" for m in messages).encode("utf-8")
        conn.sendall(payload)

    def _handle_client(self, conn_id: int, conn: socket.socket) -> None:
        buf = bytearray()
        with conn:
            while not self._stop_event.is_set():
                try:
                    chunk = conn.recv(4096)
                except OSError:
                    break
                if not chunk:
                    # ME-30: closed connection leaves resting orders untouched in the book
                    break
                buf.extend(chunk)
                while True:
                    nl = buf.find(b"\n")
                    if nl == -1:
                        if len(buf) > MAX_LINE_BYTES:
                            buf.clear()
                            try:
                                self._send_lines(
                                    conn,
                                    [{"type": "error", "reason": "line_too_long"}, self.engine.book_update()],
                                )
                            except OSError:
                                return
                        break
                    raw_line = bytes(buf[: nl + 1])
                    del buf[: nl + 1]
                    if len(raw_line) > MAX_LINE_BYTES:
                        replies = [{"type": "error", "reason": "line_too_long"}, self.engine.book_update()]
                    else:
                        text = raw_line.decode("utf-8", errors="replace").strip()
                        if not text:
                            continue
                        try:
                            msg = json.loads(text)
                        except json.JSONDecodeError:
                            replies = [{"type": "error", "reason": "bad_json"}, self.engine.book_update()]
                        else:
                            replies = self.engine.process_message(conn_id, msg)
                    try:
                        self._send_lines(conn, replies)
                    except OSError:
                        return


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Genesis 2.0 TCP/JSON Exchange Server.")
    parser.add_argument("--host", default="0.0.0.0", help="Bind host (default: 0.0.0.0)")
    parser.add_argument("--port", required=True, type=int, help="TCP port to listen on")
    parser.add_argument("--tick", default="0.01", help="Tick size (default: 0.01)")
    args = parser.parse_args(argv)

    server = ExchangeServer(host=args.host, port=args.port, tick=Decimal(args.tick))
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
