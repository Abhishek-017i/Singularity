"""Contract 2 v1.0 test suite for exchange/main.py covering ME-01 through ME-31."""

from __future__ import annotations

import json
import socket
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from exchange.main import MatchingEngine, ExchangeServer


def _send(eng: MatchingEngine, conn: int, obj: Dict[str, Any]) -> List[Tuple[Optional[int], Dict[str, Any]]]:
    raw = (json.dumps(obj, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")
    return eng.process_raw_line(conn, raw)


def _msgs(out: List[Tuple[Optional[int], Dict[str, Any]]]) -> List[Dict[str, Any]]:
    return [m for _, m in out]


def _order(
    client_id: str,
    side: str,
    qty: Any,
    price: Any = 10000,
    order_type: Optional[str] = None,
) -> Dict[str, Any]:
    msg: Dict[str, Any] = {
        "type": "new_order",
        "client_id": client_id,
        "side": side,
        "qty": qty,
    }
    if order_type is not None:
        msg["order_type"] = order_type
    if order_type != "market":
        msg["price"] = price
    return msg


def _read_until_book(sock: socket.socket, buf: bytearray) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    while True:
        nl = buf.find(b"\n")
        if nl != -1:
            raw = bytes(buf[:nl])
            del buf[: nl + 1]
            msg = json.loads(raw.decode("utf-8"))
            out.append(msg)
            if msg["type"] == "book_update":
                return out
            continue
        chunk = sock.recv(4096)
        if not chunk:
            return out
        buf.extend(chunk)


def test_me01_worked_example_exact():
    """Exact worked example from Contract 2 Spec p.6 (ME-01)."""
    eng = MatchingEngine()
    assert _msgs(_send(eng, 0, {"type": "reset", "tick": 5})) == [
        {"type": "book_update", "seq": 0, "bids": [], "asks": [], "last_trade": None}
    ]

    r1 = _send(eng, 0, _order("c1", "sell", 10, 10000))
    assert r1 == [
        (0, {"type": "ack", "for": "new_order", "client_id": "c1", "order_id": 1, "status": "accepted"}),
        (None, {"type": "book_update", "seq": 1, "bids": [], "asks": [[10000, 10]], "last_trade": None}),
    ]

    r2 = _send(eng, 1, _order("c2", "buy", 10, 10000))
    assert r2 == [
        (1, {"type": "ack", "for": "new_order", "client_id": "c2", "order_id": 2, "status": "accepted"}),
        (1, {"type": "fill", "order_id": 2, "trade_id": 1, "side": "buy", "price": 10000, "qty": 10, "remaining": 0}),
        (0, {"type": "fill", "order_id": 1, "trade_id": 1, "side": "sell", "price": 10000, "qty": 10, "remaining": 0}),
        (None, {"type": "book_update", "seq": 2, "bids": [], "asks": [], "last_trade": 10000}),
    ]


def test_me02_partial_fill_remainder_rests():
    eng = MatchingEngine()
    _send(eng, 0, _order("s1", "sell", 4, 10000))
    r = _msgs(_send(eng, 1, _order("b1", "buy", 10, 10000)))
    assert r[1] == {"type": "fill", "order_id": 2, "trade_id": 1, "side": "buy", "price": 10000, "qty": 4, "remaining": 6}
    assert r[2] == {"type": "fill", "order_id": 1, "trade_id": 1, "side": "sell", "price": 10000, "qty": 4, "remaining": 0}
    assert r[-1]["bids"] == [[10000, 6]] and r[-1]["asks"] == []


def test_me03_me05_multi_level_resting_prices():
    eng = MatchingEngine()
    _send(eng, 0, _order("s1", "sell", 5, 10000))
    _send(eng, 0, _order("s2", "sell", 5, 10100))
    r = _msgs(_send(eng, 1, _order("b1", "buy", 8, 10500)))
    fills = [m for m in r if m["type"] == "fill"]
    # Incoming fill then resting fill per trade, at resting price
    assert [(f["order_id"], f["price"], f["qty"], f["remaining"]) for f in fills] == [
        (3, 10000, 5, 3),
        (1, 10000, 5, 0),
        (3, 10100, 3, 0),
        (2, 10100, 3, 2),
    ]
    assert r[-1]["asks"] == [[10100, 2]] and r[-1]["last_trade"] == 10100


def test_me04_me15_me19_fifo_and_partial_fill_keeps_priority():
    eng = MatchingEngine()
    _send(eng, 0, _order("s1", "sell", 3, 10000))
    _send(eng, 1, _order("s2", "sell", 2, 10000))
    _send(eng, 2, _order("s3", "sell", 2, 10000))
    r1 = _msgs(_send(eng, 3, _order("b1", "buy", 1, 10000)))
    assert r1[2]["order_id"] == 1 and r1[2]["remaining"] == 2
    r2 = _msgs(_send(eng, 3, _order("b2", "buy", 3, 10000)))
    resting_ids = [m["order_id"] for m in r2 if m["type"] == "fill" and m["side"] == "sell"]
    assert resting_ids == [1, 2]


def test_me06_me07_me08_me09_me10_cancels():
    eng = MatchingEngine()
    _send(eng, 0, _order("s1", "sell", 10, 10000))
    _send(eng, 1, _order("b1", "buy", 4, 10000))

    # ME-06: already_filled
    r_filled = _msgs(_send(eng, 1, {"type": "cancel", "order_id": 2}))
    assert r_filled[0] == {"type": "ack", "for": "cancel", "order_id": 2, "status": "rejected", "reason": "already_filled"}

    # ME-08: unknown_order
    r_unk = _msgs(_send(eng, 0, {"type": "cancel", "order_id": 999}))
    assert r_unk[0] == {"type": "ack", "for": "cancel", "order_id": 999, "status": "rejected", "reason": "unknown_order"}

    # ME-10: not_owner (order stays)
    r_owner = _msgs(_send(eng, 1, {"type": "cancel", "order_id": 1}))
    assert r_owner[0] == {"type": "ack", "for": "cancel", "order_id": 1, "status": "rejected", "reason": "not_owner"}
    assert r_owner[-1]["asks"] == [[10000, 6]]

    # ME-07: cancel remainder only
    r_ok = _msgs(_send(eng, 0, {"type": "cancel", "order_id": 1}))
    assert r_ok[0] == {"type": "ack", "for": "cancel", "order_id": 1, "status": "cancelled", "remaining": 6}
    assert r_ok[-1]["asks"] == []

    # ME-09: double cancel -> already_cancelled
    r_dup = _msgs(_send(eng, 0, {"type": "cancel", "order_id": 1}))
    assert r_dup[0] == {"type": "ack", "for": "cancel", "order_id": 1, "status": "rejected", "reason": "already_cancelled"}


def test_me11_me12_bad_qty_and_off_tick():
    eng = MatchingEngine(tick=5)
    for bad_qty in (0, -3, 1.5, "5", True):
        r = _msgs(_send(eng, 0, _order(f"q{bad_qty}", "buy", bad_qty, 10000)))
        assert r[0]["status"] == "rejected" and r[0]["reason"] == "bad_qty" and "order_id" not in r[0]
    r_tick = _msgs(_send(eng, 0, _order("t1", "buy", 5, 10003)))
    assert r_tick[0]["reason"] == "off_tick"
    assert _msgs(_send(eng, 0, _order("ok1", "buy", 5, 10005)))[0]["status"] == "accepted"


def test_me13_me14_market_orders_and_cancel_after():
    eng = MatchingEngine()
    r1 = _msgs(_send(eng, 0, _order("m1", "buy", 5, order_type="market")))
    assert r1[0]["status"] == "accepted"
    assert r1[1] == {"type": "cancelled", "order_id": 1, "remaining": 5, "reason": "market_unfilled"}
    assert r1[-1]["bids"] == []

    # Market leftover counts as already_cancelled
    assert _msgs(_send(eng, 0, {"type": "cancel", "order_id": 1}))[0]["reason"] == "already_cancelled"

    _send(eng, 1, _order("s1", "sell", 3, 10000))
    r2 = _msgs(_send(eng, 0, _order("m2", "buy", 5, order_type="market")))
    assert [m["type"] for m in r2] == ["ack", "fill", "fill", "cancelled", "book_update"]
    assert r2[3] == {"type": "cancelled", "order_id": 3, "remaining": 2, "reason": "market_unfilled"}


def test_me16_me27_malformed_lines():
    eng = MatchingEngine()
    bad_lines = [
        b"\n",
        b"   \n",
        b"\xef\xbb\xbf" + b'{"type":"reset"}\n',  # BOM
        b"\xff\xfe\n",  # invalid UTF-8
        b'{"type":"reset"}{"type":"reset"}\n',  # two objects
        b'{"type":"step"}\n',
        b'{"type":"new_order","client_id":"","side":"buy","qty":1,"price":100}\n',
        b'{"type":"new_order","client_id":"' + (b"a" * 40) + b'","side":"bad","qty":1,"price":100}\n',
        b'{"type":"new_order","client_id":"c1","side":"buy","qty":1,"price":100,"order_type":"ioc"}\n',
        b'{"type":"cancel","order_id":"1"}\n',
        b'{"type":"reset","tick":3}\n',
    ]
    for raw in bad_lines:
        r = _msgs(eng.process_raw_line(0, raw))
        assert r[0] == {"type": "error", "reason": "malformed"}
        assert r[1]["type"] == "book_update"

    # Engine stays up and valid order works
    assert _msgs(_send(eng, 0, _order("ok", "buy", 2, 10000)))[0]["status"] == "accepted"


def test_me17_top_5_levels_summed():
    eng = MatchingEngine()
    for i in range(7):
        _send(eng, 0, _order(f"b{i}", "buy", 2, 10000 - i))
        _send(eng, 0, _order(f"bx{i}", "buy", 3, 10000 - i))
        _send(eng, 0, _order(f"s{i}", "sell", 4, 11000 + i))
    r = _msgs(_send(eng, 0, _order("extra", "buy", 1, 9000)))
    snap = r[-1]
    assert len(snap["bids"]) == 5 and len(snap["asks"]) == 5
    assert snap["bids"][0] == [10000, 5]
    assert snap["asks"][0] == [11000, 4]


def test_me20_me21_me22_me23_me24_me31():
    eng = MatchingEngine()
    _send(eng, 0, _order("b1", "buy", 5, 9900))
    r = _msgs(_send(eng, 0, _order("s1", "sell", 5, 10100)))
    assert r[-1]["bids"] == [[9900, 5]] and r[-1]["asks"] == [[10100, 5]]

    _send(eng, 0, _order("s2", "sell", 5, 10000))
    # ME-24 self-trade + ME-20 better price first
    r_self = _msgs(_send(eng, 0, _order("b2", "buy", 3, 10200)))
    assert r_self[1]["price"] == 10000 and r_self[2]["order_id"] == 3

    # ME-22 & ME-23 cancel head promotes next
    _send(eng, 0, _order("s3", "sell", 5, 10000))
    _send(eng, 0, {"type": "cancel", "order_id": 3})
    r_sweep = _msgs(_send(eng, 1, _order("b3", "buy", 20, 10500)))
    resting = [(m["order_id"], m["price"], m["qty"]) for m in r_sweep if m["type"] == "fill" and m["side"] == "sell"]
    assert resting == [(5, 10000, 5), (2, 10100, 5)]
    assert r_sweep[-1]["asks"] == [] and r_sweep[-1]["bids"] == [[10500, 10], [9900, 5]]


def test_me25_me26_worked_example_exact():
    """Exact worked example from Contract 2 Spec p.7 (ME-26)."""
    eng = MatchingEngine()
    _send(eng, 0, {"type": "reset", "tick": 5})

    assert _msgs(_send(eng, 0, _order("x", "buy", 5, 10000)))[0]["status"] == "accepted"
    assert _msgs(_send(eng, 0, _order("x", "buy", 5, 10000)))[0]["reason"] == "duplicate_client_id"
    assert _msgs(_send(eng, 1, _order("x", "buy", 5, 10000)))[0]["status"] == "accepted"
    assert _msgs(_send(eng, 2, _order("y", "buy", 0, 10000)))[0]["reason"] == "bad_qty"
    assert _msgs(_send(eng, 2, _order("y", "buy", 5, 10000)))[0]["reason"] == "duplicate_client_id"
    assert _msgs(_send(eng, 2, _order("y", "buy", 5, 10003)))[0]["reason"] == "off_tick"


def test_me28_me29_limits_and_reset():
    eng = MatchingEngine()
    assert eng.tick == 1
    _send(eng, 0, {"type": "reset", "tick": 5})
    assert eng.tick == 5

    # 32 Unicode chars ('é' is 2 bytes in UTF-8, 1 char in Python) -> accepted!
    assert _msgs(_send(eng, 0, _order("é" * 32, "buy", 1, 10000)))[0]["status"] == "accepted"
    assert _msgs(_send(eng, 0, _order("é" * 33, "buy", 1, 10000)))[0] == {"type": "error", "reason": "malformed"}

    # Exact 4,096 bytes with newline is allowed; 4,097 is malformed
    base = '{"type":"reset","tick":5}\n'
    padded_ok = base[:-1] + " " * (4096 - len(base)) + "\n"
    assert len(padded_ok.encode("utf-8")) == 4096
    assert _msgs(eng.process_raw_line(0, padded_ok.encode("utf-8")))[0]["seq"] == 0
    padded_bad = base[:-1] + " " * (4097 - len(base)) + "\n"
    assert _msgs(eng.process_raw_line(0, padded_bad.encode("utf-8")))[0] == {"type": "error", "reason": "malformed"}

    # Reset without tick keeps tick=5, clears book & client_ids, seq=0, NO ack
    r_rst = _msgs(_send(eng, 0, {"type": "reset"}))
    assert r_rst == [{"type": "book_update", "seq": 0, "bids": [], "asks": [], "last_trade": None}]
    assert eng.tick == 5


def test_me30_tcp_broadcast_and_disconnect_keeps_orders():
    srv = ExchangeServer(host="127.0.0.1", port=0)
    port = srv.start()
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        s1 = socket.create_connection(("127.0.0.1", port), timeout=5)
        b1 = bytearray()
        s1.sendall(b'{"type":"reset","tick":5}\n')
        assert _read_until_book(s1, b1)[-1]["seq"] == 0

        s1.sendall(json.dumps(_order("sell1", "sell", 5, 10000)).encode("utf-8") + b"\n")
        assert _read_until_book(s1, b1)[-1]["asks"] == [[10000, 5]]
        s1.close()
        time.sleep(0.05)

        s2 = socket.create_connection(("127.0.0.1", port), timeout=5)
        b2 = bytearray()
        s2.sendall(json.dumps(_order("buy1", "buy", 5, 10000)).encode("utf-8") + b"\n")
        r = _read_until_book(s2, b2)
        assert [m["type"] for m in r] == ["ack", "fill", "book_update"]
        assert r[1]["price"] == 10000 and r[1]["qty"] == 5 and r[1]["remaining"] == 0
        assert r[2]["asks"] == [] and r[2]["last_trade"] == 10000
        s2.close()
    finally:
        srv.stop()
