"""Separate Week 2 practice Lab02 TCP server (W2Guide02 wire format, port 8765).

Strictly isolated from production Contract 2 v1.0 (``exchange/main.py``).
Reuses the validated Week 1 ``exchange.order_book.OrderBook`` without modifying it.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import socket
import sys
import threading

if __package__ in (None, ""):
    _ROOT = str(Path(__file__).resolve().parents[2])
    _SELF_DIR = str(Path(__file__).resolve().parent)
    sys.path = [p for p in sys.path if p != _SELF_DIR]
    if _ROOT not in sys.path:
        sys.path.insert(0, _ROOT)

from exchange.models import OrderStatus, OrderType, Side
from exchange.order_book import OrderBook


class Lab02Server:
    def __init__(self, host: str = "127.0.0.1", port: int = 8765) -> None:
        self.host = host
        self.port = port
        self._lock = threading.Lock()
        self._book = OrderBook()
        self._next_oid = 1
        self._owner: dict[int, int] = {}
        self._clients: dict[int, socket.socket] = {}
        self._next_cid = 0
        self._sock: socket.socket | None = None
        self._stop = threading.Event()
        self.bound_port = port

    def start(self) -> int:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.host, self.port))
        srv.listen(16)
        srv.settimeout(0.25)
        self._sock = srv
        self.bound_port = srv.getsockname()[1]
        return self.bound_port

    def serve_forever(self) -> None:
        if self._sock is None:
            self.start()
        assert self._sock is not None
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with self._lock:
                cid = self._next_cid
                self._next_cid += 1
                self._clients[cid] = conn
            threading.Thread(target=self._handle_client, args=(cid, conn), daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def _quote(self) -> dict:
        bids = self._book.bids
        asks = self._book.asks
        bid = None
        ask = None
        if bids:
            bp = max(bids)
            bid = [bp, sum(self._book.get_order(oid).remaining_quantity for oid in bids[bp])]
        if asks:
            ap = min(asks)
            ask = [ap, sum(self._book.get_order(oid).remaining_quantity for oid in asks[ap])]
        return {"type": "book_update", "bid": bid, "ask": ask}

    @staticmethod
    def _send(sock: socket.socket, msg: dict) -> None:
        sock.sendall((json.dumps(msg, separators=(",", ":")) + "\n").encode("utf-8"))

    def _broadcast(self, msg: dict) -> None:
        for cid, s in list(self._clients.items()):
            try:
                self._send(s, msg)
            except OSError:
                self._clients.pop(cid, None)

    def _handle_client(self, cid: int, conn: socket.socket) -> None:
        buf = bytearray()
        try:
            while not self._stop.is_set():
                chunk = conn.recv(4096)
                if not chunk:
                    break
                buf.extend(chunk)
                while True:
                    nl = buf.find(b"\n")
                    if nl == -1:
                        break
                    raw = bytes(buf[:nl])
                    del buf[: nl + 1]
                    with self._lock:
                        self._process(cid, conn, raw)
        except OSError:
            pass
        finally:
            with self._lock:
                self._clients.pop(cid, None)
            try:
                conn.close()
            except OSError:
                pass

    def _process(self, cid: int, conn: socket.socket, raw: bytes) -> None:
        try:
            msg = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send(conn, {"type": "ack", "ok": False, "error": "malformed json"})
            return
        if not isinstance(msg, dict):
            self._send(conn, {"type": "ack", "ok": False, "error": "expected object"})
            return
        mtype = msg.get("type")
        if mtype == "new_order":
            side_s = msg.get("side")
            kind_s = msg.get("kind", "limit")
            price = msg.get("price")
            qty = msg.get("quantity")
            if side_s not in ("buy", "sell") or kind_s not in ("limit", "market"):
                self._send(conn, {"type": "ack", "ok": False, "error": "invalid side or kind"})
                return
            if type(qty) is not int or qty <= 0 or type(price) is not int:
                self._send(conn, {"type": "ack", "ok": False, "error": "invalid price or quantity"})
                return
            side = Side.BUY if side_s == "buy" else Side.SELL
            otype = OrderType.LIMIT if kind_s == "limit" else OrderType.MARKET
            bprice = 0 if otype is OrderType.MARKET else price
            oid = self._next_oid
            try:
                res = self._book.submit_order(str(oid), otype, side, bprice, qty)
            except ValueError as exc:
                self._send(conn, {"type": "ack", "ok": False, "error": str(exc)})
                return
            self._next_oid += 1
            self._owner[oid] = cid
            self._send(conn, {"type": "ack", "ok": True, "order_id": oid, "expired": res.expired_quantity})
            for tr in res.trades:
                self._broadcast({
                    "type": "fill",
                    "incoming": int(tr.incoming_order_id),
                    "resting": int(tr.resting_order_id),
                    "price": tr.price,
                    "quantity": tr.quantity,
                })
            self._broadcast(self._quote())
            return

        if mtype == "cancel":
            oid = msg.get("order_id")
            if type(oid) is not int or oid not in self._owner:
                self._send(conn, {"type": "ack", "ok": False, "error": "unknown order"})
                return
            if self._owner[oid] != cid:
                self._send(conn, {"type": "ack", "ok": False, "error": "not owner"})
                return
            ord_snap = self._book.get_order(str(oid))
            if ord_snap is None or ord_snap.status is not OrderStatus.RESTING:
                self._send(conn, {"type": "ack", "ok": False, "error": "not resting"})
                return
            cres = self._book.cancel_order(str(oid))
            self._send(conn, {"type": "ack", "ok": True, "order_id": oid, "expired": 0, "cancelled": cres.cancelled_quantity})
            self._broadcast(self._quote())
            return

        self._send(conn, {"type": "ack", "ok": False, "error": "unknown type"})


def main() -> int:
    parser = argparse.ArgumentParser(description="Week 2 Lab02 practice TCP server (port 8765).")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    srv = Lab02Server(host=args.host, port=args.port)
    srv.start()
    print("Ready", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
