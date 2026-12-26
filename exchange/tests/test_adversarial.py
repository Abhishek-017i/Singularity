"""Deterministic stress cases with explicit expected executions."""

from copy import deepcopy
from dataclasses import FrozenInstanceError
from enum import Enum
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock

import pytest

from exchange.models import OrderStatus, OrderType, Side
from exchange.order_book import OrderBook
from exchange.parser import ParseError, parse_line


BUY, SELL = Side.BUY, Side.SELL
LIMIT, MARKET = OrderType.LIMIT, OrderType.MARKET
CLI = Path(__file__).resolve().parents[1] / "book.py"


def cli(tmp_path, data):
    source = tmp_path / "orders.txt"
    source.write_bytes(data)
    return subprocess.run([sys.executable, str(CLI), str(source)], check=True, capture_output=True)


def test_raw_lf_events_and_final_newline(tmp_path):
    result = cli(tmp_path, b"L A B 1 2\r\nM B S 0 1\r\nX A")
    assert result.stdout == b"REST A 1 2\nFILL B A 1 1\nCANCEL A 1\n"
    assert result.stderr == b""


@pytest.mark.parametrize("field,invalid", [
    ("order_type", Mock(spec=OrderType)), ("side", Mock(spec=Side)),
])
def test_enum_impersonation_is_atomic(field, invalid):
    book = OrderBook()
    book.submit_order("A", LIMIT, SELL, 10, 1)
    fields = dict(order_id="B", order_type=LIMIT, side=BUY, price=10, quantity=1)
    fields[field] = invalid
    reject(book, book.submit_order, **fields)

def check_book(book, identities, balances):
    """Check every accepted order against the test's per-ID share ledger."""
    records = book.orders
    assert set(identities) == set(records) == book.seen_ids == set(balances)
    assert book.next_arrival_sequence == len(records) + 1
    bids, asks = book.bids, book.asks
    assert book.best_bid() == max(bids, default=None)
    assert book.best_ask() == min(asks, default=None)
    assert not bids or not asks or max(bids) < min(asks)
    queued = set()
    for side, levels in ((BUY, bids), (SELL, asks)):
        for price, queue in levels.items():
            assert queue and type(price) is int and price > 0
            last = 0
            for key in queue:
                assert key not in queued
                queued.add(key)
                record = records[key]
                assert record.side is side and record.price == price
                assert record.order_type is LIMIT and record.arrival_sequence > last
                last = record.arrival_sequence
    assert queued == book._queued_ids
    for key, record in records.items():
        assert identities[key] == (record.order_id, record.order_type, record.side,
                                   record.price, record.arrival_sequence)
        assert type(record.remaining_quantity) is int
        assert record.remaining_quantity == balances[key]
        if key in queued:
            assert record.status is OrderStatus.RESTING and balances[key] > 0
        else:
            assert balances[key] == 0
            assert record.status in (OrderStatus.FILLED, OrderStatus.EXPIRED, OrderStatus.CANCELLED)


def reject(book, operation, *args, **kwargs):
    """Compare full values and live object identities across rejection."""
    refs = book._orders.copy()
    before = deepcopy(vars(book))
    with pytest.raises(ValueError):
        operation(*args, **kwargs)
    assert vars(book) == before
    assert all(book._orders[key] is old for key, old in refs.items())


class Script:
    """Account for hand-specified fills, cancellations and expiry after each event."""

    def __init__(self):
        self.book = OrderBook()
        self.identities = {}
        self.balances = {}

    def add(self, key, side, price, qty, fills=(), expired=0):
        kind = MARKET if price == 0 else LIMIT
        result = self.book.submit_order(key, kind, side, price, qty)
        assert result.order_id == key
        assert [(t.incoming_order_id, t.resting_order_id, t.price, t.quantity)
                for t in result.trades] == [(key, *fill) for fill in fills]
        self.identities[key] = (key, kind, side, price, len(self.identities) + 1)
        self.balances[key] = qty
        for maker, execution_price, amount in fills:
            assert amount > 0 and execution_price == self.identities[maker][3] > 0
            assert self.identities[maker][2] is not side
            self.balances[maker] -= amount
            self.balances[key] -= amount
            if not self.balances[maker]:
                assert self.book.get_order(maker).status is OrderStatus.FILLED
        assert result.expired_quantity == expired
        self.balances[key] -= expired
        assert result.remaining_quantity == self.balances[key]
        expected = OrderStatus.FILLED
        if expired:
            assert kind is MARKET
            expected = OrderStatus.EXPIRED
        elif self.balances[key]:
            expected = OrderStatus.RESTING
        assert result.status is self.book.get_order(key).status is expected
        check_book(self.book, self.identities, self.balances)
        return result

    def cancel(self, key, amount):
        result = self.book.cancel_order(key)
        assert result.cancelled_quantity == self.balances[key] == amount
        self.balances[key] = 0
        assert result.status is self.book.get_order(key).status is OrderStatus.CANCELLED
        check_book(self.book, self.identities, self.balances)

    def reject(self, operation, *args):
        reject(self.book, operation, *args)
        check_book(self.book, self.identities, self.balances)


@pytest.mark.parametrize("maker,taker,step", [(BUY, SELL, -1), (SELL, BUY, 1)])
@pytest.mark.parametrize("limit_offset", [-1, 0, 1, 2])
def test_late_better_price_and_inclusive_boundary(maker, taker, step, limit_offset):
    s = Script()
    s.add("far", maker, 100 + 2 * step, 1)
    s.add("near", maker, 100 + step, 1)
    s.add("best", maker, 100, 1)
    sweep = (("best", 100, 1), ("near", 100 + step, 1), ("far", 100 + 2 * step, 1))
    s.add("take", taker, 100 + limit_offset * step, 4, sweep[:limit_offset + 1])
    s.cancel("take", 3 - limit_offset)


@pytest.mark.parametrize("maker,taker", [(BUY, SELL), (SELL, BUY)])
@pytest.mark.parametrize("victim", ["head", "middle", "tail"])
def test_repeated_partial_then_cancel_and_recreate(maker, taker, victim):
    s = Script()
    s.add("head", maker, 50, 7)
    s.add("middle", maker, 50, 2)
    s.add("tail", maker, 50, 3)
    s.add("m1", taker, 0, 1, [("head", 50, 1)])
    s.add("l1", taker, 50, 4, [("head", 50, 4)])
    sizes = {"head": 2, "middle": 2, "tail": 3}
    s.cancel(victim, sizes.pop(victim))
    s.add("drain", taker, 0, sum(sizes.values()), [(k, 50, q) for k, q in sizes.items()])
    s.add("new", maker, 50, 1)
    s.add("last", taker, 50, 1, [("new", 50, 1)])


@pytest.mark.parametrize("available,delta", [(2, -1), (1, 0), (1, 1), (10**35, -1), (10**35, 0), (10**35, 1)])
@pytest.mark.parametrize("kind", [LIMIT, MARKET])
def test_liquidity_boundary(available, delta, kind):
    s = Script()
    price = 10**28 + 1
    s.add("maker", SELL, price, available)
    incoming = available + delta
    fills = [("maker", price, min(available, incoming))]
    s.add("sweep", BUY, price if kind is LIMIT else 0, incoming, fills,
          expired=1 if kind is MARKET and delta == 1 else 0)
    if delta == 1 and kind is LIMIT:
        s.cancel("sweep", 1)


def test_mixed_two_sided_exhaustion_and_rejected_id_recovery():
    s = Script()
    b = s.book
    s.reject(b.cancel_order, "a")
    s.add("a", BUY, 99, 6)
    s.add("b", SELL, 101, 4)
    s.reject(b.submit_order, "c", LIMIT, SELL, 99, False)
    s.add("c", SELL, 98, 8, [("a", 99, 6)])
    s.add("d", BUY, 0, 3, [("c", 98, 2), ("b", 101, 1)])
    s.cancel("b", 3)
    s.reject(b.cancel_order, "b")
    s.reject(b.cancel_order, "b")
    s.add("e", SELL, 101, 5)
    s.add("f", BUY, 101, 7, [("e", 101, 5)])
    s.add("g", BUY, 101, 1)
    s.add("h", SELL, 0, 4, [("f", 101, 2), ("g", 101, 1)], expired=1)
    s.add("i", SELL, 0, 2, expired=2)
    s.add("j", BUY, 99, 4)
    s.add("k", SELL, 99, 1, [("j", 99, 1)])
    s.cancel("j", 3)
    for key in ("a", "b", "h", "i"):
        s.reject(b.submit_order, key, LIMIT, SELL, 100, 2)
        s.reject(b.cancel_order, key)
    s.add("l", SELL, 101, 1)
    assert b.next_arrival_sequence == 13


@pytest.mark.parametrize("state", ["resting", "filled", "expired", "cancelled"])
def test_duplicate_cannot_cross_or_reactivate(state):
    s = Script()
    if state == "expired":
        s.add("id", BUY, 0, 3, expired=3)
    else:
        s.add("id", SELL, 101, 3)
        if state == "filled":
            s.add("buy", BUY, 101, 3, [("id", 101, 3)])
        elif state == "cancelled":
            s.cancel("id", 3)
    s.add("live", SELL, 102, 4)
    s.reject(s.book.submit_order, "id", LIMIT, BUY, 103, 10)
    if state != "resting":
        s.reject(s.book._rest_order, s.book._orders["id"])
    s.add("next", BUY, 100, 1)


class Other(Enum):
    BUY = "B"
    LIMIT = "L"


@pytest.mark.parametrize("field,invalid", [
    ("order_id", ""), ("order_id", "\t "), ("order_id", "a\u2003b"), ("order_id", []),
    ("order_id", None), ("order_type", Other.LIMIT), ("order_type", {}), ("order_type", None),
    ("side", Other.BUY), ("side", ["B"]), ("side", None),
    ("price", -1), ("price", 0), ("price", 10.0), ("price", True), ("price", None),
    ("price", [10]), ("quantity", 0), ("quantity", -2), ("quantity", 2.0),
    ("quantity", False), ("quantity", None), ("quantity", {"amount": 1}),
])
def test_invalid_public_request_with_two_live_sides(field, invalid):
    s = Script()
    s.add("ask", SELL, 10, 1)
    s.add("bid", BUY, 8, 1)
    fields = dict(order_id="X", order_type=LIMIT, side=BUY, price=10, quantity=1)
    fields[field] = invalid
    reject(s.book, s.book.submit_order, **fields)
    s.add("X", BUY, 10, 1, [("ask", 10, 1)])


def test_isolation_over_partial_fill_and_cancel():
    s = Script()
    s.add("a", BUY, 99, 4)
    s.add("b", SELL, 102, 2)
    old = s.book.get_order("a")
    result = s.add("c", SELL, 0, 1, [("a", 99, 1)])
    with pytest.raises(FrozenInstanceError):
        result.trades[0].quantity = 9
    with pytest.raises(FrozenInstanceError):
        result.status = OrderStatus.PENDING
    registry = s.book.orders
    registry["a"].price = 1
    registry.clear()
    s.book.bids[99].append("ghost")
    s.book.asks.clear()
    assert old.remaining_quantity == 4
    s.cancel("a", 3)
    old.status = OrderStatus.RESTING
    s.book.get_order("a").remaining_quantity = 5
    s.reject(s.book.cancel_order, "a")
    s.add("d", SELL, 0, 3, expired=3)


@pytest.mark.parametrize("data,expected", [
    (b"", b""),
    (b"\n\t \r\n", b""),
    (b"  L\tA  B  01  2  \n", b"REST A 1 2\nOPEN A B 1 2\n"),
    (b"\xef\xbb\xbfL A S 2 1\r\nM B B 0 3\r\n", b"REST A 2 1\nFILL B A 2 1\nEXPIRE B 2\n"),
    (b"M x S 0 1", b"EXPIRE x 1\n"),
    (b"L a B 1 1\nL A S 1 1\n", b"REST a 1 1\nFILL A a 1 1\n"),
    (b"L Z S 9 1\nL A B 5 3\nL Y S 7 2\nL B B 6 1\nM C B 0 1",
     b"REST Z 9 1\nREST A 5 3\nREST Y 7 2\nREST B 6 1\nFILL C Y 7 1\n"
     b"OPEN Z S 9 1\nOPEN A B 5 3\nOPEN Y S 7 1\nOPEN B B 6 1\n"),
])
def test_raw_output_contract(tmp_path, data, expected):
    result = cli(tmp_path, data)
    assert result.stdout == expected
    assert result.stderr == b""


def test_repeatable_diagnostics_and_recovery(tmp_path):
    data = b"\nX\nL A S 4 2\nL B B 4\nX A extra\nbad\nM B B 0 1\nX A\nX A\n"
    for _ in range(2):
        result = cli(tmp_path, data)
        assert result.stderr.splitlines() == [b"line 2: missing order ID", b"line 6: missing order ID"]
        assert result.stdout == (
            b"REST A 4 2\nREJECT B\nREJECT A\nFILL B A 4 1\nCANCEL A 1\nREJECT A\n"
        )


@pytest.mark.parametrize("bad", [
    "L b S 9", "M b B 0 1 2", "X b 1", "Z b B 9 1", "L b BUY 9 1",
    "L b B 9.1 2", "L b S 9 1e2", "L b B 1E3 1", "M b B 0 1.0",
    "L b S ３ 1", "M b S 0 ٢", "M b S ０ 1", "L b S 0x10 1", "L b S 1 2_0",
    "L b B 1 +1", "M b S -0 1", "L b S 1 0", "M b B 2 1",
])
def test_malformed_row_does_not_reserve_id(bad, tmp_path):
    with pytest.raises(ParseError) as error:
        parse_line(bad)
    assert error.value.order_id == "b"
    data = f"L a S 9 1\n{bad}\nL b B 9 1\n".encode()
    assert cli(tmp_path, data).stdout == b"REST a 9 1\nREJECT b\nFILL b a 9 1\n"


def test_long_valid_numeric_tokens(tmp_path):
    digits = b"9" * 600
    result = cli(tmp_path, b"L a B " + digits + b" " + digits)
    assert result.stdout == b"REST a " + digits + b" " + digits + b"\nOPEN a B " + digits + b" " + digits + b"\n"


def test_interpreter_conversion_limit_recovers(tmp_path, monkeypatch):
    if not hasattr(sys, "get_int_max_str_digits"):
        pytest.skip("Interpreter has no decimal conversion limit")
    monkeypatch.setenv("PYTHONINTMAXSTRDIGITS", "4300")
    digits = b"9" * 5000
    data = b"L A B " + digits + b" 1\nM B S 0 " + digits + b"\nL A B 5 1"
    result = cli(tmp_path, data)
    assert result.stdout == b"REJECT A\nREJECT B\nREST A 5 1\nOPEN A B 5 1\n"
    assert result.stderr == b""
