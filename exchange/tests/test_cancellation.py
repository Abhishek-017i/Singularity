from copy import deepcopy
from dataclasses import FrozenInstanceError

import pytest

from exchange.models import CancellationResult, OrderStatus, OrderType, Side
from exchange.order_book import OrderBook


def assert_atomic(book, operation, *args):
    records = book._orders.copy()
    before = deepcopy(vars(book))
    with pytest.raises(ValueError):
        operation(*args)
    assert vars(book) == before
    assert all(book._orders[key] is record for key, record in records.items())


@pytest.mark.parametrize("side", [Side.BUY, Side.SELL])
@pytest.mark.parametrize("target", ["A", "B", "C"])
def test_cancel_preserves_priority_and_identity(side, target):
    book = OrderBook()
    for key in "ABC":
        book.submit_order(key, OrderType.LIMIT, side, 100, 5)
    before = book.orders
    result = book.cancel_order(target)
    assert result == CancellationResult(target, 5)
    with pytest.raises(FrozenInstanceError):
        result.cancelled_quantity = 0
    expected = [key for key in "ABC" if key != target]
    levels = book.bids if side is Side.BUY else book.asks
    assert list(levels[100]) == expected
    assert set(expected) == book._queued_ids
    assert book.get_order(target).status is OrderStatus.CANCELLED
    assert book.get_order(target).remaining_quantity == 0
    assert book.seen_ids == set("ABC")
    assert book.next_arrival_sequence == 4
    for key, old in before.items():
        new = book.get_order(key)
        assert (new.order_id, new.order_type, new.side, new.price, new.arrival_sequence) == (
            old.order_id, old.order_type, old.side, old.price, old.arrival_sequence
        )
    other = Side.SELL if side is Side.BUY else Side.BUY
    sweep = book.submit_order("D", OrderType.MARKET, other, 0, 10)
    assert [trade.resting_order_id for trade in sweep.trades] == expected


@pytest.mark.parametrize("side,first,next_price", [(Side.BUY, 100, 99), (Side.SELL, 100, 101)])
def test_partial_cancel_promotes_next_then_clears_book(side, first, next_price):
    book = OrderBook()
    best = book.best_bid if side is Side.BUY else book.best_ask
    other = Side.SELL if side is Side.BUY else Side.BUY
    book.submit_order("A", OrderType.LIMIT, side, first, 7)
    book.submit_order("B", OrderType.LIMIT, side, next_price, 4)
    fill = book.submit_order("C", OrderType.MARKET, other, 0, 3)
    assert best() == first
    assert book.get_order("A").status is OrderStatus.RESTING
    removed = book.cancel_order("A")
    assert removed.cancelled_quantity == 4
    assert fill.trades[0].quantity + removed.cancelled_quantity == 7
    assert best() == next_price
    assert book.cancel_order("B").cancelled_quantity == 4
    assert best() is None and not book.bids and not book.asks
    assert not book._queued_ids


@pytest.mark.parametrize("key", ["unknown", "", " ", "A B", None, 1, [], "A", "B", "C", "D"])
def test_rejected_cancel_is_atomic(key):
    book = OrderBook()
    book.submit_order("A", OrderType.LIMIT, Side.BUY, 99, 1)
    book.submit_order("B", OrderType.MARKET, Side.SELL, 0, 2)
    book.submit_order("C", OrderType.LIMIT, Side.SELL, 101, 2)
    book.cancel_order("C")
    book.submit_order("D", OrderType.LIMIT, Side.BUY, 101, 1)
    book.submit_order("E", OrderType.LIMIT, Side.SELL, 101, 1)
    book.submit_order("F", OrderType.LIMIT, Side.SELL, 102, 1)
    assert book.get_order("D").status is OrderStatus.FILLED
    assert_atomic(book, book.cancel_order, key)
    assert_atomic(book, book.submit_order, "C", OrderType.LIMIT, Side.BUY, 102, 1)


def test_pending_and_missing_membership_rejected_before_mutation():
    book = OrderBook()
    record = book._register_order("A", OrderType.LIMIT, Side.BUY, 99, 3)
    assert_atomic(book, book.cancel_order, "A")
    book._rest_order(record)
    book._queued_ids.remove("A")
    assert_atomic(book, book.cancel_order, "A")
    book._queued_ids.add("A")
    book._bids[99].popleft()
    assert_atomic(book, book.cancel_order, "A")


def test_partial_incoming_remainder_can_be_cancelled_only_once():
    book = OrderBook()
    book.submit_order("A", OrderType.LIMIT, Side.SELL, 100, 2)
    result = book.submit_order("B", OrderType.LIMIT, Side.BUY, 101, 8)
    assert result.remaining_quantity == 6
    assert book.cancel_order("B").cancelled_quantity == 6
    assert book.get_order("B").remaining_quantity == 0
    assert book.get_order("B").status is OrderStatus.CANCELLED
    assert_atomic(book, book.cancel_order, "B")
    assert_atomic(book, book._rest_order, book._orders["B"])
    assert book.next_arrival_sequence == 3
