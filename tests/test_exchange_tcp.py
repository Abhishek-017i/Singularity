"""Test suite for exchange/main.py covering ME-01 through ME-31 over MatchingEngine and TCP."""

from __future__ import annotations

import json
import socket
import threading
import time
from decimal import Decimal
from typing import Any, Dict, List

from exchange.main import ExchangeServer, MatchingEngine


def _new_order(
    oid: str,
    side: str,
    qty: int,
    price: float | None = 100.0,
    client_id: str = "c1",
    order_type: str = "limit",
) -> Dict[str, Any]:
    msg: Dict[str, Any] = {
        "type": "new_order",
        "client_id": client_id,
        "order_id": oid,
        "side": side,
        "order_type": order_type,
        "qty": qty,
    }
    if order_type == "limit" and price is not None:
        msg["price"] = price
    return msg


def _cancel(oid: str, client_id: str = "c1") -> Dict[str, Any]:
    return {"type": "cancel", "client_id": client_id, "order_id": oid}


def _send_and_read(sock: socket.socket, line: str) -> List[Dict[str, Any]]:
    sock.sendall((line + "\n").encode("utf-8"))
    out: List[Dict[str, Any]] = []
    buf = b""
    while True:
        chunk = sock.recv(4096)
        if not chunk:
            break
        buf += chunk
        while b"\n" in buf:
            raw, buf = buf.split(b"\n", 1)
            msg = json.loads(raw.decode("utf-8"))
            out.append(msg)
            if msg.get("type") == "book_update":
                return out
    return out


def test_me01_basic_cross_ordering():
    eng = MatchingEngine()
    r1 = eng.process_message(1, _new_order("s1", "sell", 10, 100.00, "seller"))
    assert [m["type"] for m in r1] == ["ack", "book_update"]

    r2 = eng.process_message(2, _new_order("b1", "buy", 10, 100.00, "buyer"))
    assert [m["type"] for m in r2] == ["ack", "fill", "book_update"]
    assert r2[1]["price"] == 100.00
    assert r2[1]["qty"] == 10
    assert r2[-1]["bids"] == [] and r2[-1]["asks"] == []


def test_me02_partial_fill_remainder_rests():
    eng = MatchingEngine()
    eng.process_message(1, _new_order("s1", "sell", 4, 100.00, "s"))
    r = eng.process_message(2, _new_order("b1", "buy", 10, 100.00, "b"))
    assert r[1]["type"] == "fill" and r[1]["qty"] == 4
    assert r[-1]["bids"] == [[100.0, 6]] and r[-1]["asks"] == []


def test_me03_multi_level_fill_at_resting_prices():
    eng = MatchingEngine()
    eng.process_message(1, _new_order("s1", "sell", 5, 100.00, "s"))
    eng.process_message(1, _new_order("s2", "sell", 5, 101.00, "s"))
    r = eng.process_message(2, _new_order("b1", "buy", 8, 105.00, "b"))
    fills = [m for m in r if m["type"] == "fill"]
    assert [(f["resting_id"], f["price"], f["qty"]) for f in fills] == [
        ("s1", 100.0, 5),
        ("s2", 101.0, 3),
    ]
    assert r[-1]["asks"] == [[101.0, 2]]


def test_me04_price_tie_fifo():
    eng = MatchingEngine()
    eng.process_message(1, _new_order("s1", "sell", 1, 100.00, "s1"))
    eng.process_message(2, _new_order("s2", "sell", 1, 100.00, "s2"))
    eng.process_message(3, _new_order("s3", "sell", 1, 100.00, "s3"))
    r = eng.process_message(4, _new_order("b1", "buy", 2, 100.00, "b"))
    fills = [m for m in r if m["type"] == "fill"]
    assert [f["resting_id"] for f in fills] == ["s1", "s2"]


def test_me05_fill_at_resting_not_incoming():
    eng = MatchingEngine()
    eng.process_message(1, _new_order("s1", "sell", 5, 99.50, "s"))
    r = eng.process_message(2, _new_order("b1", "buy", 5, 105.00, "b"))
    assert r[1]["price"] == 99.50


def test_me06_cancel_already_filled():
    eng = MatchingEngine()
    eng.process_message(1, _new_order("s1", "sell", 5, 100.00, "s"))
    eng.process_message(2, _new_order("b1", "buy", 5, 100.00, "b"))
    r = eng.process_message(1, _cancel("s1", "s"))
    assert r[0]["type"] == "reject" and r[0]["reason"] == "already_filled"


def test_me07_cancel_remainder_only():
    eng = MatchingEngine()
    eng.process_message(1, _new_order("s1", "sell", 10, 100.00, "s"))
    eng.process_message(2, _new_order("b1", "buy", 4, 100.00, "b"))
    r = eng.process_message(1, _cancel("s1", "s"))
    assert r[0]["type"] == "cancel" and r[0]["cancelled_qty"] == 6 and r[0]["remaining"] == 0
    assert r[-1]["asks"] == []


def test_me08_cancel_unknown_order():
    eng = MatchingEngine()
    r = eng.process_message(1, _cancel("missing", "c1"))
    assert r[0]["type"] == "reject" and r[0]["reason"] == "unknown_order"


def test_me09_double_cancel():
    eng = MatchingEngine()
    eng.process_message(1, _new_order("s1", "sell", 5, 100.00, "s"))
    eng.process_message(1, _cancel("s1", "s"))
    r = eng.process_message(1, _cancel("s1", "s"))
    assert r[0]["type"] == "reject" and r[0]["reason"] == "already_cancelled"


def test_me10_cancel_not_owner():
    eng = MatchingEngine()
    eng.process_message(1, _new_order("s1", "sell", 5, 100.00, "owner"))
    r = eng.process_message(2, _cancel("s1", "intruder"))
    assert r[0]["type"] == "reject" and r[0]["reason"] == "not_owner"
    assert r[-1]["asks"] == [[100.0, 5]]


def test_me11_bad_qty_engine_stays_up():
    eng = MatchingEngine()
    r1 = eng.process_message(1, _new_order("b1", "buy", 0, 100.00, "c"))
    assert r1[0]["type"] == "reject" and r1[0]["reason"] == "bad_qty"
    r2 = eng.process_message(1, _new_order("b2", "buy", 5, 100.00, "c"))
    assert r2[0]["type"] == "ack"


def test_me12_off_tick():
    eng = MatchingEngine(tick=Decimal("0.05"))
    r = eng.process_message(1, _new_order("b1", "buy", 5, 100.03, "c"))
    assert r[0]["type"] == "reject" and r[0]["reason"] == "off_tick"


def test_me13_me14_market_orders():
    eng = MatchingEngine()
    r_empty = eng.process_message(1, _new_order("m1", "buy", 5, None, "b", order_type="market"))
    assert r_empty[1]["type"] == "cancel" and r_empty[1]["reason"] == "market_unfilled"
    assert r_empty[1]["qty"] == 5 and r_empty[-1]["bids"] == []

    eng.process_message(2, _new_order("s1", "sell", 3, 100.00, "s"))
    r_part = eng.process_message(1, _new_order("m2", "buy", 5, None, "b", order_type="market"))
    fills = [m for m in r_part if m["type"] == "fill"]
    cancels = [m for m in r_part if m["type"] == "cancel"]
    assert fills[0]["qty"] == 3
    assert cancels[0]["qty"] == 2 and cancels[0]["reason"] == "market_unfilled"


def test_me15_me19_partial_fill_keeps_priority_and_qty():
    eng = MatchingEngine()
    eng.process_message(1, _new_order("s1", "sell", 10, 100.00, "s1"))
    eng.process_message(2, _new_order("s2", "sell", 10, 100.00, "s2"))
    eng.process_message(3, _new_order("b1", "buy", 4, 100.00, "b"))
    r = eng.process_message(3, _new_order("b2", "buy", 7, 100.00, "b"))
    fills = [m for m in r if m["type"] == "fill"]
    assert [(f["resting_id"], f["qty"]) for f in fills] == [("s1", 6), ("s2", 1)]


def test_me16_me27_bad_json_and_recovery():
    srv = ExchangeServer(host="127.0.0.1", port=0)
    port = srv.start()
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
            bad = _send_and_read(sock, "{not json")
            assert bad[0]["type"] == "error" and bad[-1]["type"] == "book_update"
            good = _send_and_read(sock, json.dumps(_new_order("b1", "buy", 5, 100.00, "c1")))
            assert good[0]["type"] == "ack" and good[-1]["bids"] == [[100.0, 5]]
    finally:
        srv.stop()


def test_me17_top_5_levels_summed():
    eng = MatchingEngine()
    for i in range(7):
        eng.process_message(1, _new_order(f"b{i}", "buy", 2, 100.00 - i, "c"))
        eng.process_message(1, _new_order(f"bx{i}", "buy", 3, 100.00 - i, "c"))
        eng.process_message(1, _new_order(f"s{i}", "sell", 4, 110.00 + i, "c"))
    snap = eng.book_update()
    assert len(snap["bids"]) == 5 and len(snap["asks"]) == 5
    assert snap["bids"][0] == [100.0, 5]
    assert snap["asks"][0] == [110.0, 4]


def test_me20_me21_me22_me23_me24_me31():
    eng = MatchingEngine()
    # ME-21: non-crossing both rest
    eng.process_message(1, _new_order("b1", "buy", 5, 99.00, "c1"))
    r = eng.process_message(1, _new_order("s1", "sell", 5, 101.00, "c1"))
    assert r[-1]["bids"] == [[99.0, 5]] and r[-1]["asks"] == [[101.0, 5]]

    # ME-20: better price fills before earlier worse one
    eng.process_message(1, _new_order("s2", "sell", 5, 100.00, "c1"))
    # ME-24: self-trade allowed
    r_self = eng.process_message(1, _new_order("b2", "buy", 3, 102.00, "c1"))
    assert r_self[1]["resting_id"] == "s2" and r_self[1]["price"] == 100.0

    # ME-22 & ME-23: cancel head promotes next
    eng.process_message(1, _new_order("s3", "sell", 5, 100.00, "c1"))
    eng.process_message(1, _cancel("s2", "c1"))
    r_next = eng.process_message(2, _new_order("b3", "buy", 20, 105.00, "c2"))
    # ME-31: takes whole opposite side and rests the rest (5 at 100 + 5 at 101 = 10 filled, 10 rest)
    fills = [m for m in r_next if m["type"] == "fill"]
    assert [(f["resting_id"], f["qty"]) for f in fills] == [("s3", 5), ("s1", 5)]
    assert r_next[-1]["asks"] == [] and r_next[-1]["bids"] == [[105.0, 10], [99.0, 5]]


def test_me25_me26_reason_order_and_id_consumed_per_conn():
    eng = MatchingEngine()
    # Both bad_qty and off_tick -> bad_qty comes first
    r1 = eng.process_message(1, _new_order("o1", "buy", -1, 100.003, "c1"))
    assert r1[0]["reason"] == "bad_qty"
    # Same conn reusing rejected id -> duplicate_id
    r2 = eng.process_message(1, _new_order("o1", "buy", 5, 100.00, "c1"))
    assert r2[0]["reason"] == "duplicate_id"
    # Different conn using same id -> allowed
    r3 = eng.process_message(2, _new_order("o1", "buy", 5, 100.00, "c2"))
    assert r3[0]["type"] == "ack"


def test_me28_me29_me30_limits_reset_and_disconnect():
    # ME-28: 32-char client_id accepted, 33-char rejected
    eng = MatchingEngine(tick=Decimal("0.05"))
    r_ok = eng.process_message(1, _new_order("x1", "buy", 5, 100.05, "a" * 32))
    assert r_ok[0]["type"] == "ack"
    r_bad = eng.process_message(1, _new_order("x2", "buy", 5, 100.05, "a" * 33))
    assert r_bad[0]["reason"] == "bad_client"

    # ME-29: reset clears book/ids/last_trade and keeps tick if omitted
    r_rst = eng.process_message(1, {"type": "reset"})
    assert r_rst[0]["tick"] == 0.05
    assert r_rst[-1]["bids"] == [] and r_rst[-1]["last_trade"] is None
    assert eng.process_message(1, _new_order("x1", "buy", 1, 100.05, "c1"))[0]["type"] == "ack"

    # ME-30: closed connection's order stays live over TCP
    srv = ExchangeServer(host="127.0.0.1", port=0)
    port = srv.start()
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=5) as s1:
            _send_and_read(s1, json.dumps(_new_order("rest1", "sell", 5, 100.00, "seller")))
        time.sleep(0.05)
        with socket.create_connection(("127.0.0.1", port), timeout=5) as s2:
            r = _send_and_read(s2, json.dumps(_new_order("take1", "buy", 5, 100.00, "buyer")))
            assert [m["type"] for m in r] == ["ack", "fill", "book_update"]
            assert r[1]["resting_id"] == "rest1"
    finally:
        srv.stop()
