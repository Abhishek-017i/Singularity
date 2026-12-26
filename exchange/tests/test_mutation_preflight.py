"""Fast, deterministic, non-hanging preflight invariants for the order book.

These tests verify critical structural invariants immediately after single
operations so defects such as stale empty price levels or duplicate active IDs
fail deterministically before longer matching workloads run.
"""

from collections import deque
from copy import deepcopy

import pytest

from exchange.models import CancellationResult, OrderStatus, OrderType, Side
from exchange.order_book import OrderBook


def _assert_storage_invariants(book: OrderBook) -> None:
    assert set(book.orders) == book.seen_ids
    queued: list[str] = []
    for side, levels in ((Side.BUY, book.bids), (Side.SELL, book.asks)):
        for price, queue in levels.items():
            assert type(price) is int and price > 0
            assert isinstance(queue, deque) and queue
            previous = 0
            for order_id in queue:
                order = book.orders[order_id]
                assert order.order_id == order_id
                assert order.status is OrderStatus.RESTING
                assert order.order_type is OrderType.LIMIT
                assert order.side is side and order.price == price
                assert order.remaining_quantity > 0
                assert order.arrival_sequence > previous
                previous = order.arrival_sequence
                queued.append(order_id)
    assert len(queued) == len(set(queued))
    assert set(queued) == book._queued_ids
    assert set(queued) == {
        key for key, order in book.orders.items() if order.status is OrderStatus.RESTING
    }
    assert [record.arrival_sequence for record in book.orders.values()] == list(
        range(1, book.next_arrival_sequence)
    )


@pytest.mark.parametrize(
    "side,best_price,next_price",
    [(Side.BUY, 100, 99), (Side.SELL, 100, 101)],
)
def test_cancel_final_order_removes_empty_level(side, best_price, next_price):
    book = OrderBook()
    levels = (lambda: book.bids) if side is Side.BUY else (lambda: book.asks)
    best = book.best_bid if side is Side.BUY else book.best_ask

    book.submit_order("A", OrderType.LIMIT, side, best_price, 5)
    book.submit_order("B", OrderType.LIMIT, side, next_price, 3)

    # Cancel final order at best_price; inspect immediately without submitting another order.
    assert book.cancel_order("A") == CancellationResult("A", 5)
    assert best_price not in levels()
    assert best() == next_price
    _assert_storage_invariants(book)

    # Cancel final remaining order on the side; inspect empty book invariants.
    assert book.cancel_order("B") == CancellationResult("B", 3)
    assert next_price not in levels()
    assert levels() == {}
    assert best() is None
    _assert_storage_invariants(book)


@pytest.mark.parametrize("side", [Side.BUY, Side.SELL])
def test_duplicate_active_id_rejected_atomically(side):
    book = OrderBook()
    price = 99 if side is Side.BUY else 101
    book.submit_order("DUP", OrderType.LIMIT, side, price, 4)

    originals = book._orders.copy()
    before = deepcopy(vars(book))
    with pytest.raises(ValueError):
        book.submit_order("DUP", OrderType.LIMIT, side, price, 7)

    assert vars(book) == before
    assert all(book._orders[key] is record for key, record in originals.items())
    _assert_storage_invariants(book)
