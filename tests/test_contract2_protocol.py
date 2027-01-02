"""Comprehensive unit, boundary, and fragmentation tests for exchange/contract2_protocol.py."""

import json
import random

import pytest

from exchange.contract2_protocol import (
    CancelRequest,
    LineFramer,
    LineFrame,
    MAX_LINE_BYTES,
    MalformedError,
    NewOrderRequest,
    ResetRequest,
    UTF8_BOM,
    build_ack_cancel_accepted,
    build_ack_cancel_rejected,
    build_ack_new_order_accepted,
    build_ack_new_order_rejected,
    build_book_update,
    build_cancelled_market_unfilled,
    build_error_malformed,
    build_fill,
    encode_message,
    parse_client_message,
    validate_new_order,
)


def _parse_line(raw: bytes):
    framer = LineFramer()
    frames = framer.feed(raw)
    assert len(frames) == 1
    return parse_client_message(frames[0])


def test_valid_messages_and_extra_fields_ignored():
    o = _parse_line(b'{"type":"new_order","client_id":"b-17","side":"buy","price":10025,"qty":10,"extra":123}\n')
    assert isinstance(o, NewOrderRequest)
    assert (o.client_id, o.order_type, o.raw_side, o.raw_price, o.raw_qty) == ("b-17", "limit", "buy", 10025, 10)
    assert validate_new_order(o, tick=5, used_client_ids=set()) is None

    # Market order ignores price field completely (even non-int/negative/missing)
    m = _parse_line(b'{"type":"new_order","client_id":"m-1","side":"sell","qty":5,"order_type":"market","price":"ignored"}\n')
    assert isinstance(m, NewOrderRequest) and m.order_type == "market"
    assert validate_new_order(m, tick=5, used_client_ids=set()) is None

    c = _parse_line(b'{"type":"cancel","order_id":5012,"extra":"ok"}\n')
    assert c == CancelRequest(order_id=5012)

    r1 = _parse_line(b'{"type":"reset"}\n')
    assert r1 == ResetRequest(tick=None)
    r2 = _parse_line(b'{"type":"reset","tick":5,"ignored":true}\n')
    assert r2 == ResetRequest(tick=5)


@pytest.mark.parametrize("raw", [
    b"\n",
    b"   \t \n",
    UTF8_BOM + b'{"type":"reset"}\n',
    b'\xff\xfe{"type":"reset"}\n',
    b"not json\n",
    b"[]\n",
    b"null\n",
    b"123\n",
    b'{"type":"reset"}{"type":"reset"}\n',
    b'{"type":"new_order","client_id":"a","side":"buy","qty":1,"price":NaN}\n',
    b'{"type":"new_order","client_id":"a","side":"buy","qty":1,"price":Infinity}\n',
    b'{"type":"new_order","client_id":"a","side":"buy","qty":1,"price":-Infinity}\n',
    b"{}\n",
    b'{"type":123}\n',
    b'{"type":"step"}\n',
    b'{"type":"unknown"}\n',
    b'{"type":"new_order","side":"buy","price":100,"qty":1}\n',  # missing client_id
    b'{"type":"new_order","client_id":"","side":"buy","price":100,"qty":1}\n',  # empty client_id
    b'{"type":"new_order","client_id":123,"side":"buy","price":100,"qty":1}\n',  # non-str client_id
    b'{"type":"new_order","client_id":"' + b"x" * 33 + b'","side":"bad"}\n',  # >32 chars, malformed before bad_side
    b'{"type":"new_order","client_id":"a","order_type":"ioc","side":"buy","price":100,"qty":1}\n',
    b'{"type":"new_order","client_id":"a","order_type":"LIMIT","side":"buy","price":100,"qty":1}\n',
    b'{"type":"new_order","client_id":"a","order_type":null,"side":"buy","price":100,"qty":1}\n',
    b'{"type":"cancel"}\n',
    b'{"type":"cancel","order_id":"5012"}\n',
    b'{"type":"cancel","order_id":5012.0}\n',
    b'{"type":"cancel","order_id":true}\n',
    b'{"type":"reset","tick":2}\n',
    b'{"type":"reset","tick":5.0}\n',
    b'{"type":"reset","tick":true}\n',
    b'{"type":"reset","tick":"5"}\n',
])
def test_malformed_lines(raw: bytes):
    assert isinstance(_parse_line(raw), MalformedError)


def test_unicode_client_id_character_length_boundary():
    cid_32 = "é" * 32  # 64 UTF-8 bytes, 32 Unicode characters -> VALID
    raw_ok = json.dumps({"type": "new_order", "client_id": cid_32, "side": "buy", "price": 100, "qty": 1}, ensure_ascii=False).encode("utf-8") + b"\n"
    res_ok = _parse_line(raw_ok)
    assert isinstance(res_ok, NewOrderRequest) and res_ok.client_id == cid_32

    cid_33 = "é" * 33
    raw_bad = json.dumps({"type": "new_order", "client_id": cid_33, "side": "buy", "price": 100, "qty": 1}, ensure_ascii=False).encode("utf-8") + b"\n"
    assert isinstance(_parse_line(raw_bad), MalformedError)


def test_semantic_rejection_precedence():
    used = {"dup"}
    # bad_side beats bad_qty, bad_price, off_tick, duplicate_client_id
    r1 = _parse_line(b'{"type":"new_order","client_id":"dup","side":"BUY","qty":0,"price":103}\n')
    assert validate_new_order(r1, tick=5, used_client_ids=used) == "bad_side"
    r1b = _parse_line(b'{"type":"new_order","client_id":"dup","side":"b","qty":0,"price":103}\n')
    assert validate_new_order(r1b, tick=5, used_client_ids=used) == "bad_side"

    # bad_qty beats bad_price, off_tick, duplicate_client_id (rejects bool, float, str, <=0)
    for bad_qty in ("0", "-1", "1.0", "true", '"1"'):
        rq = _parse_line(f'{{"type":"new_order","client_id":"dup","side":"buy","qty":{bad_qty},"price":103}}\n'.encode())
        assert validate_new_order(rq, tick=5, used_client_ids=used) == "bad_qty"

    # bad_price beats off_tick, duplicate_client_id (limit only)
    for bad_p in ("0", "-5", "100.0", "true", '"100"', "null"):
        rp = _parse_line(f'{{"type":"new_order","client_id":"dup","side":"buy","qty":1,"price":{bad_p}}}\n'.encode())
        assert validate_new_order(rp, tick=5, used_client_ids=used) == "bad_price"

    # off_tick beats duplicate_client_id (ME-26)
    ro = _parse_line(b'{"type":"new_order","client_id":"dup","side":"buy","qty":1,"price":10003}\n')
    assert validate_new_order(ro, tick=5, used_client_ids=used) == "off_tick"

    # duplicate_client_id last
    rd = _parse_line(b'{"type":"new_order","client_id":"dup","side":"buy","qty":1,"price":10005}\n')
    assert validate_new_order(rd, tick=5, used_client_ids=used) == "duplicate_client_id"


def test_4096_boundary_and_oversized_discard_behavior():
    # Exact 4096-byte valid line
    base = b'{"type":"reset","pad":"'
    tail = b'"}\n'
    pad_len = MAX_LINE_BYTES - len(base) - len(tail)
    exact_4096 = base + (b"a" * pad_len) + tail
    assert len(exact_4096) == MAX_LINE_BYTES
    assert isinstance(_parse_line(exact_4096), ResetRequest)

    # 4097-byte line -> exactly one oversized frame, buffer stays bounded
    over_4097 = base + (b"a" * (pad_len + 1)) + tail
    assert len(over_4097) == MAX_LINE_BYTES + 1
    framer = LineFramer()
    frames = framer.feed(over_4097)
    assert frames == [LineFrame(raw=b"", oversized=True)]
    assert framer.buffered_bytes == 0 and not framer.discarding

    # Oversized line fragmented across chunks + followed by valid line
    f2 = LineFramer()
    out = []
    out.extend(f2.feed(b"x" * 3000))
    assert f2.buffered_bytes == 3000 and not f2.discarding
    out.extend(f2.feed(b"x" * 2000))  # crosses 4096 -> emits single oversized frame & enters discard
    assert out == [LineFrame(raw=b"", oversized=True)]
    assert f2.buffered_bytes == 0 and f2.discarding
    out.extend(f2.feed(b"x" * 10000))  # discarded with bounded memory
    assert len(out) == 1 and f2.buffered_bytes == 0 and f2.discarding
    out.extend(f2.feed(b'tail\n{"type":"reset"}\n'))
    assert len(out) == 2 and out[1].oversized is False
    assert parse_client_message(out[1]) == ResetRequest(tick=None)

    # Multiple oversized lines in a single chunk
    f3 = LineFramer()
    chunk = (b"a" * 5000 + b"\n") + (b"b" * 5000 + b"\n") + b'{"type":"reset"}\n'
    got = f3.feed(chunk)
    assert [g.oversized for g in got] == [True, True, False]


def test_arbitrary_tcp_fragmentation_and_coalescing():
    stream = (
        b'{"type":"reset","tick":5}\n'
        b'{"type":"new_order","client_id":"c1","side":"buy","price":10005,"qty":3}\n'
        b'{"type":"cancel","order_id":7}\n'
    )
    rng = random.Random(42)
    ref = LineFramer().feed(stream)
    for _ in range(50):
        f = LineFramer()
        got = []
        pos = 0
        while pos < len(stream):
            step = rng.randint(1, 17)
            got.extend(f.feed(stream[pos : pos + step]))
            pos += step
        assert got == ref


def test_outbound_builders_exact_fields():
    assert build_ack_new_order_accepted("c1", 1) == {
        "type": "ack", "for": "new_order", "client_id": "c1", "order_id": 1, "status": "accepted"
    }
    assert build_ack_new_order_rejected("c1", "off_tick") == {
        "type": "ack", "for": "new_order", "client_id": "c1", "status": "rejected", "reason": "off_tick"
    }
    assert build_ack_cancel_accepted(1, 4) == {
        "type": "ack", "for": "cancel", "order_id": 1, "status": "cancelled", "remaining": 4
    }
    assert build_ack_cancel_rejected(1, "already_filled") == {
        "type": "ack", "for": "cancel", "order_id": 1, "status": "rejected", "reason": "already_filled"
    }
    assert build_fill(2, 1, "buy", 10000, 10, 0) == {
        "type": "fill", "order_id": 2, "trade_id": 1, "side": "buy", "price": 10000, "qty": 10, "remaining": 0
    }
    assert build_cancelled_market_unfilled(5, 3) == {
        "type": "cancelled", "order_id": 5, "remaining": 3, "reason": "market_unfilled"
    }
    assert build_book_update(2, [[10000, 10]], [], 10000) == {
        "type": "book_update", "seq": 2, "bids": [[10000, 10]], "asks": [], "last_trade": 10000
    }
    assert build_error_malformed() == {"type": "error", "reason": "malformed"}
    assert encode_message(build_error_malformed()) == b'{"type":"error","reason":"malformed"}\n'
