"""Comprehensive tests for exchange/contract2_adapter.py (Task 2.2.3).

Covers ME-01, ME-26, multi-level sweeps, FIFO, intermediate fill remaining,
market orders, self-trade, cross-connection routing, cancel precedence,
top-5 aggregation, last_trade, sequence, reset, disconnect/reconnect, and
a deterministic differential check against an independent reference engine.
"""

from __future__ import annotations

from collections import deque
import json
import random

import pytest

from exchange.contract2_adapter import Contract2Adapter, OutboundEvent
from exchange.contract2_protocol import LineFramer


def _send(adapter: Contract2Adapter, conn_id: int, obj: dict) -> tuple[OutboundEvent, ...]:
    raw = (json.dumps(obj) + "\n").encode("utf-8")
    frames = LineFramer().feed(raw)
    assert len(frames) == 1
    return adapter.handle_frame(conn_id, frames[0])


def _send_raw(adapter: Contract2Adapter, conn_id: int, raw: bytes) -> tuple[OutboundEvent, ...]:
    frames = LineFramer().feed(raw)
    assert len(frames) == 1
    return adapter.handle_frame(conn_id, frames[0])


def test_me01_worked_example():
    ad = Contract2Adapter()
    c0 = ad.register_connection()
    c1 = ad.register_connection()

    ev_r = _send(ad, c0, {"type": "reset", "tick": 5})
    assert ev_r == (
        OutboundEvent(None, {"type": "book_update", "seq": 0, "bids": [], "asks": [], "last_trade": None}),
    )

    ev1 = _send(ad, c0, {"type": "new_order", "client_id": "c1", "side": "sell", "price": 10000, "qty": 10})
    assert ev1 == (
        OutboundEvent(c0, {"type": "ack", "for": "new_order", "client_id": "c1", "order_id": 1, "status": "accepted"}),
        OutboundEvent(None, {"type": "book_update", "seq": 1, "bids": [], "asks": [[10000, 10]], "last_trade": None}),
    )

    ev2 = _send(ad, c1, {"type": "new_order", "client_id": "c2", "side": "buy", "price": 10000, "qty": 10})
    assert ev2 == (
        OutboundEvent(c1, {"type": "ack", "for": "new_order", "client_id": "c2", "order_id": 2, "status": "accepted"}),
        OutboundEvent(c1, {"type": "fill", "order_id": 2, "trade_id": 1, "side": "buy", "price": 10000, "qty": 10, "remaining": 0}),
        OutboundEvent(c0, {"type": "fill", "order_id": 1, "trade_id": 1, "side": "sell", "price": 10000, "qty": 10, "remaining": 0}),
        OutboundEvent(None, {"type": "book_update", "seq": 2, "bids": [], "asks": [], "last_trade": 10000}),
    )


def test_me26_duplicate_client_id_and_precedence():
    ad = Contract2Adapter(tick=5)
    c0, c1, c2 = ad.register_connection(), ad.register_connection(), ad.register_connection()

    assert _send(ad, c0, {"type": "new_order", "client_id": "x", "side": "buy", "price": 10000, "qty": 5})[0].payload["status"] == "accepted"
    assert _send(ad, c0, {"type": "new_order", "client_id": "x", "side": "buy", "price": 10000, "qty": 5})[0].payload["reason"] == "duplicate_client_id"
    assert _send(ad, c1, {"type": "new_order", "client_id": "x", "side": "buy", "price": 10000, "qty": 5})[0].payload["status"] == "accepted"

    # bad_qty reserves y
    assert _send(ad, c2, {"type": "new_order", "client_id": "y", "side": "buy", "price": 10000, "qty": 0})[0].payload["reason"] == "bad_qty"
    assert _send(ad, c2, {"type": "new_order", "client_id": "y", "side": "buy", "price": 10000, "qty": 5})[0].payload["reason"] == "duplicate_client_id"
    # off_tick comes BEFORE duplicate_client_id
    assert _send(ad, c2, {"type": "new_order", "client_id": "y", "side": "buy", "price": 10003, "qty": 5})[0].payload["reason"] == "off_tick"

    # Reset clears client IDs across all connections
    _send(ad, c0, {"type": "reset"})
    assert _send(ad, c0, {"type": "new_order", "client_id": "x", "side": "buy", "price": 10000, "qty": 1})[0].payload["status"] == "accepted"
    assert _send(ad, c2, {"type": "new_order", "client_id": "y", "side": "buy", "price": 10000, "qty": 1})[0].payload["status"] == "accepted"


def test_multi_level_sweep_fifo_and_intermediate_remaining():
    ad = Contract2Adapter()
    c0, c1, c2 = ad.register_connection(), ad.register_connection(), ad.register_connection()

    # Rest asks: oid 1 (p=100, q=3), oid 2 (p=100, q=5), oid 3 (p=102, q=4)
    _send(ad, c0, {"type": "new_order", "client_id": "a1", "side": "sell", "price": 100, "qty": 3})
    _send(ad, c1, {"type": "new_order", "client_id": "a2", "side": "sell", "price": 100, "qty": 5})
    _send(ad, c0, {"type": "new_order", "client_id": "a3", "side": "sell", "price": 102, "qty": 4})

    # Sweep with buy 10 @ 105 -> fills 3 (oid 1), 5 (oid 2), 2 (oid 3, leaves 2)
    evs = _send(ad, c2, {"type": "new_order", "client_id": "b1", "side": "buy", "price": 105, "qty": 10})
    assert evs == (
        OutboundEvent(c2, {"type": "ack", "for": "new_order", "client_id": "b1", "order_id": 4, "status": "accepted"}),
        OutboundEvent(c2, {"type": "fill", "order_id": 4, "trade_id": 1, "side": "buy", "price": 100, "qty": 3, "remaining": 7}),
        OutboundEvent(c0, {"type": "fill", "order_id": 1, "trade_id": 1, "side": "sell", "price": 100, "qty": 3, "remaining": 0}),
        OutboundEvent(c2, {"type": "fill", "order_id": 4, "trade_id": 2, "side": "buy", "price": 100, "qty": 5, "remaining": 2}),
        OutboundEvent(c1, {"type": "fill", "order_id": 2, "trade_id": 2, "side": "sell", "price": 100, "qty": 5, "remaining": 0}),
        OutboundEvent(c2, {"type": "fill", "order_id": 4, "trade_id": 3, "side": "buy", "price": 102, "qty": 2, "remaining": 0}),
        OutboundEvent(c0, {"type": "fill", "order_id": 3, "trade_id": 3, "side": "sell", "price": 102, "qty": 2, "remaining": 2}),
        OutboundEvent(None, {"type": "book_update", "seq": 4, "bids": [], "asks": [[102, 2]], "last_trade": 102}),
    )


def test_market_orders_and_self_trade():
    ad = Contract2Adapter()
    c0 = ad.register_connection()

    # Completely unfilled market order
    e_empty = _send(ad, c0, {"type": "new_order", "client_id": "m1", "side": "buy", "qty": 5, "order_type": "market", "price": "ignored"})
    assert e_empty[1] == OutboundEvent(c0, {"type": "cancelled", "order_id": 1, "remaining": 5, "reason": "market_unfilled"})
    assert e_empty[2].payload["bids"] == [] and e_empty[2].payload["asks"] == []

    # Cancel expired market order -> already_cancelled
    assert _send(ad, c0, {"type": "cancel", "order_id": 1})[0].payload["reason"] == "already_cancelled"

    # Self-trade: c0 rests sell 3 @ 200, then c0 submits market buy 5
    _send(ad, c0, {"type": "new_order", "client_id": "s1", "side": "sell", "price": 200, "qty": 3})
    em = _send(ad, c0, {"type": "new_order", "client_id": "m2", "side": "buy", "qty": 5, "order_type": "market"})
    assert em[1] == OutboundEvent(c0, {"type": "fill", "order_id": 3, "trade_id": 1, "side": "buy", "price": 200, "qty": 3, "remaining": 2})
    assert em[2] == OutboundEvent(c0, {"type": "fill", "order_id": 2, "trade_id": 1, "side": "sell", "price": 200, "qty": 3, "remaining": 0})
    assert em[3] == OutboundEvent(c0, {"type": "cancelled", "order_id": 3, "remaining": 2, "reason": "market_unfilled"})


def test_cancel_precedence_disconnect_reconnect_and_malformed():
    ad = Contract2Adapter()
    c0 = ad.register_connection()
    c1 = ad.register_connection()

    assert _send(ad, c0, {"type": "cancel", "order_id": 999})[0].payload["reason"] == "unknown_order"

    _send(ad, c0, {"type": "new_order", "client_id": "a", "side": "sell", "price": 100, "qty": 5})  # oid 1
    _send(ad, c0, {"type": "new_order", "client_id": "b", "side": "sell", "price": 101, "qty": 4})  # oid 2
    _send(ad, c1, {"type": "new_order", "client_id": "c", "side": "buy", "price": 100, "qty": 5})   # oid 3 fills oid 1

    # already_filled beats not_owner
    assert _send(ad, c1, {"type": "cancel", "order_id": 1})[0].payload["reason"] == "already_filled"
    # not_owner on resting oid 2
    assert _send(ad, c1, {"type": "cancel", "order_id": 2})[0].payload["reason"] == "not_owner"
    # c0 disconnects; oid 2 stays live, reconnected c2 cannot cancel oid 2
    ad.disconnect_connection(c0)
    c2 = ad.register_connection()
    assert _send(ad, c2, {"type": "cancel", "order_id": 2})[0].payload["reason"] == "not_owner"
    # c2 can still match against disconnected c0's resting oid 2
    ef = _send(ad, c2, {"type": "new_order", "client_id": "d", "side": "buy", "price": 101, "qty": 2})
    assert ef[1].target_conn == c2 and ef[2].target_conn == c0 and ef[2].payload["remaining"] == 2

    # Malformed increments seq and preserves last_trade=101
    bad_ev = _send_raw(ad, c2, b"not-json\n")
    assert bad_ev[0] == OutboundEvent(c2, {"type": "error", "reason": "malformed"})
    assert bad_ev[1].payload["last_trade"] == 101 and bad_ev[1].payload["seq"] == ad.seq

    # Invalid reset tick is malformed and preserves book + seq increment
    prev_seq = ad.seq
    bad_rst = _send_raw(ad, c2, b'{"type":"reset","tick":3}\n')
    assert bad_rst[0] == OutboundEvent(c2, {"type": "error", "reason": "malformed"})
    assert bad_rst[1].payload["seq"] == prev_seq + 1 and bad_rst[1].payload["asks"] == [[101, 2]]


def test_top_five_aggregation_and_reset_tick_persistence():
    ad = Contract2Adapter(tick=5)
    c0 = ad.register_connection()
    for i, p in enumerate((100, 105, 110, 115, 120, 125, 125)):
        _send(ad, c0, {"type": "new_order", "client_id": f"b{i}", "side": "buy", "price": p, "qty": 2})
    snap = _send(ad, c0, {"type": "new_order", "client_id": "b7", "side": "buy", "price": 130, "qty": 1})[-1].payload
    assert snap["bids"] == [[130, 1], [125, 4], [120, 2], [115, 2], [110, 2]]
    assert snap["asks"] == []

    # Reset without tick preserves tick=5
    r = _send(ad, c0, {"type": "reset"})
    assert r == (OutboundEvent(None, {"type": "book_update", "seq": 0, "bids": [], "asks": [], "last_trade": None}),)
    assert ad.tick == 5
    # Reset with tick=10 updates tick
    _send(ad, c0, {"type": "reset", "tick": 10})
    assert ad.tick == 10


def test_deterministic_differential_vs_independent_oracle():
    """Compare Contract2Adapter against a self-contained test-only reference engine."""
    rng = random.Random(20270101)
    ad = Contract2Adapter(tick=5)
    conns = [ad.register_connection() for _ in range(4)]

    # Minimal independent reference state
    ref_bids: dict[int, deque[list]] = {}
    ref_asks: dict[int, deque[list]] = {}
    ref_orders: dict[int, dict] = {}
    ref_used: dict[int, set[str]] = {c: set() for c in conns}
    ref_next_oid = 1
    ref_next_tid = 1
    ref_seq = 0
    ref_last_trade = None
    ref_tick = 5

    def ref_snap():
        b = [[p, sum(x[1] for x in ref_bids[p])] for p in sorted(ref_bids, reverse=True)[:5] if ref_bids[p]]
        a = [[p, sum(x[1] for x in ref_asks[p])] for p in sorted(ref_asks)[:5] if ref_asks[p]]
        return {"type": "book_update", "seq": ref_seq, "bids": b, "asks": a, "last_trade": ref_last_trade}

    for step in range(250):
        c = rng.choice(conns)
        act = rng.random()
        if act < 0.72:
            side = rng.choice(["buy", "sell"])
            otype = "limit" if rng.random() < 0.8 else "market"
            price = rng.choice([95, 100, 102, 105, 110, 0])
            qty = rng.choice([0, 1, 2, 3, 5])
            cid = f"k-{rng.randint(1, 30)}"
            msg = {"type": "new_order", "client_id": cid, "side": side, "order_type": otype, "qty": qty}
            if otype == "limit":
                msg["price"] = price
            actual = _send(ad, c, msg)

            # Reference
            used = ref_used[c]
            reason = None
            if qty < 1:
                reason = "bad_qty"
            elif otype == "limit" and price <= 0:
                reason = "bad_price"
            elif otype == "limit" and price % ref_tick != 0:
                reason = "off_tick"
            elif cid in used:
                reason = "duplicate_client_id"
            used.add(cid)
            expected = []
            if reason:
                ref_seq += 1
                expected.append((c, {"type": "ack", "for": "new_order", "client_id": cid, "status": "rejected", "reason": reason}))
            else:
                oid = ref_next_oid
                ref_next_oid += 1
                rec = [oid, qty, c, side, "PENDING", price]
                ref_orders[oid] = {"rec": rec, "side": side, "conn": c}
                expected.append((c, {"type": "ack", "for": "new_order", "client_id": cid, "order_id": oid, "status": "accepted"}))
                opp = ref_asks if side == "buy" else ref_bids
                while rec[1] > 0 and opp:
                    bp = min(opp) if side == "buy" else max(opp)
                    if otype == "limit" and ((side == "buy" and bp > price) or (side == "sell" and bp < price)):
                        break
                    q = opp[bp]
                    while q and rec[1] > 0:
                        rest = q[0]
                        fq = min(rec[1], rest[1])
                        rec[1] -= fq
                        rest[1] -= fq
                        tid = ref_next_tid
                        ref_next_tid += 1
                        ref_last_trade = bp
                        if rest[1] == 0:
                            q.popleft()
                            rest[4] = "FILLED"
                        expected.append((c, {"type": "fill", "order_id": oid, "trade_id": tid, "side": side, "price": bp, "qty": fq, "remaining": rec[1]}))
                        expected.append((rest[2], {"type": "fill", "order_id": rest[0], "trade_id": tid, "side": rest[3], "price": bp, "qty": fq, "remaining": rest[1]}))
                    if not q:
                        del opp[bp]
                if rec[1] == 0:
                    rec[4] = "FILLED"
                elif otype == "market":
                    exp_q = rec[1]
                    rec[1] = 0
                    rec[4] = "EXPIRED"
                    expected.append((c, {"type": "cancelled", "order_id": oid, "remaining": exp_q, "reason": "market_unfilled"}))
                else:
                    rec[4] = "RESTING"
                    lv = ref_bids if side == "buy" else ref_asks
                    lv.setdefault(price, deque()).append(rec)
                ref_seq += 1
            expected.append((None, ref_snap()))
            assert [(e.target_conn, e.payload) for e in actual] == expected, f"mismatch at step {step}"
        elif act < 0.96:
            oid = rng.randint(1, max(ref_next_oid + 2, 3))
            actual = _send(ad, c, {"type": "cancel", "order_id": oid})
            ref_seq += 1
            info = ref_orders.get(oid)
            if info is None:
                exp = [(c, {"type": "ack", "for": "cancel", "order_id": oid, "status": "rejected", "reason": "unknown_order"})]
            elif info["rec"][4] == "FILLED":
                exp = [(c, {"type": "ack", "for": "cancel", "order_id": oid, "status": "rejected", "reason": "already_filled"})]
            elif info["rec"][4] in ("CANCELLED", "EXPIRED"):
                exp = [(c, {"type": "ack", "for": "cancel", "order_id": oid, "status": "rejected", "reason": "already_cancelled"})]
            elif info["conn"] != c:
                exp = [(c, {"type": "ack", "for": "cancel", "order_id": oid, "status": "rejected", "reason": "not_owner"})]
            else:
                rec = info["rec"]
                lv = ref_bids if info["side"] == "buy" else ref_asks
                lv[rec[5]].remove(rec)
                if not lv[rec[5]]:
                    del lv[rec[5]]
                rem = rec[1]
                rec[1] = 0
                rec[4] = "CANCELLED"
                exp = [(c, {"type": "ack", "for": "cancel", "order_id": oid, "status": "cancelled", "remaining": rem})]
            exp.append((None, ref_snap()))
            assert [(e.target_conn, e.payload) for e in actual] == exp, f"cancel mismatch at step {step}"
        else:
            tick = rng.choice([None, 1, 5, 10])
            msg = {"type": "reset"} if tick is None else {"type": "reset", "tick": tick}
            actual = _send(ad, c, msg)
            if tick is not None:
                ref_tick = tick
            ref_bids.clear()
            ref_asks.clear()
            ref_orders.clear()
            ref_used = {cc: set() for cc in conns}
            ref_next_oid = 1
            ref_next_tid = 1
            ref_seq = 0
            ref_last_trade = None
            assert [(e.target_conn, e.payload) for e in actual] == [(None, ref_snap())]

        # Book invariants: uncrossed, non-negative remaining
        if ref_bids and ref_asks:
            assert max(ref_bids) < min(ref_asks)
