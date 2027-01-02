from collections import deque
from copy import deepcopy
from dataclasses import FrozenInstanceError, replace

import pytest

from exchange.models import Order, OrderStatus, OrderType, Side, Trade
from exchange.order_book import OrderBook


def register(book, order_id, side=Side.BUY, price=99, quantity=6):
    return book._register_order(order_id, OrderType.LIMIT, side, price, quantity)


def assert_storage(book):
    assert set(book.orders) == book.seen_ids
    queued = []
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


def assert_rejected(book, operation, *args, **kwargs):
    originals = book._orders.copy()
    before = deepcopy(vars(book))
    with pytest.raises(ValueError):
        operation(*args, **kwargs)
    assert vars(book) == before
    assert all(book._orders[key] is record for key, record in originals.items())
    assert_storage(book)


def test_empty_book():
    book = OrderBook()
    assert book.bids == book.asks == book.orders == {}
    assert book.seen_ids == set()
    assert book.next_arrival_sequence == 1
    assert book.best_bid() is None and book.best_ask() is None
    assert book.get_order("unknown") is None


def test_registration_and_sequence_are_local_to_each_book():
    book = OrderBook()
    order = register(book, "A")
    assert order == Order("A", OrderType.LIMIT, Side.BUY, 99, 6, 1, OrderStatus.PENDING)
    assert book.get_order("A") == order
    assert book.get_order("A") is not order
    assert book._orders["A"] is order
    assert book.seen_ids == {"A"}
    assert register(OrderBook(), "A").arrival_sequence == 1
    assert register(book, "B").arrival_sequence == 2
    assert_storage(book)


def test_trade_is_immutable():
    trade = Trade("E", "B", 101, 3)
    with pytest.raises(FrozenInstanceError):
        trade.quantity = 4


@pytest.mark.parametrize("field,invalid", [
    ("order_id", ""), ("order_id", "  "), ("order_id", "A B"), ("order_id", None),
    ("order_type", "X"), ("order_type", None), ("side", "X"), ("side", None),
    ("price", 0), ("price", -1), ("price", 99.0), ("price", True),
    ("price", False), ("price", "99"), ("price", None),
    ("quantity", 0), ("quantity", -1), ("quantity", 1.0), ("quantity", True),
    ("quantity", False), ("quantity", "1"), ("quantity", None),
])
def test_invalid_registration_is_atomic(field, invalid):
    book = OrderBook()
    book._rest_order(register(book, "A"))
    fields = dict(order_id="B", order_type=OrderType.LIMIT, side=Side.SELL, price=101, quantity=2)
    fields[field] = invalid
    assert_rejected(book, book._register_order, **fields)
    assert register(book, "B").arrival_sequence == 2
    assert_storage(book)


@pytest.mark.parametrize("price", [1, -1, 0.0, False, True])
def test_invalid_market_placeholder(price):
    book = OrderBook()
    assert_rejected(book, book._register_order, "M", OrderType.MARKET, Side.BUY, price, 3)


def test_market_order_cannot_rest():
    book = OrderBook()
    market = book._register_order("M", OrderType.MARKET, Side.SELL, 0, 3)
    assert_rejected(book, book._rest_order, market)
    assert book.best_ask() is None


@pytest.mark.parametrize("status", [
    OrderStatus.PENDING, OrderStatus.RESTING, OrderStatus.FILLED,
    OrderStatus.CANCELLED, OrderStatus.EXPIRED,
])
def test_accepted_id_is_permanent(status):
    book = OrderBook()
    order = register(book, "A")
    if status is OrderStatus.RESTING:
        book._rest_order(order)
    elif status is not OrderStatus.PENDING:
        # Seed a terminal record without implementing lifecycle transitions.
        order.status = status
        order.remaining_quantity = 0
    assert_rejected(book, register, book, "A", Side.SELL, 105)
    assert book.get_order("A") == order
    assert book.get_order("A") is not order
    assert book._orders["A"] is order
    assert register(book, "B").arrival_sequence == 2


@pytest.mark.parametrize("status", [OrderStatus.FILLED, OrderStatus.CANCELLED, OrderStatus.EXPIRED])
def test_terminal_status_blocks_rest_even_with_positive_quantity(status):
    book = OrderBook()
    order = register(book, "A")
    order.status = status
    assert_rejected(book, book._rest_order, order)


@pytest.mark.parametrize("quantity", [0, -1, True, 1.0])
def test_invalid_remainder_cannot_rest(quantity):
    book = OrderBook()
    order = register(book, "A")
    order.remaining_quantity = quantity
    assert_rejected(book, book._rest_order, order)


def test_unregistered_copy_and_double_rest_are_rejected():
    book = OrderBook()
    order = register(book, "A")
    assert_rejected(book, book._rest_order, replace(order, order_id="unknown"))
    assert_rejected(book, book._rest_order, replace(order))
    book._rest_order(order)
    assert_rejected(book, book._rest_order, order)


@pytest.mark.parametrize("side", [Side.BUY, Side.SELL])
def test_out_of_order_rest_is_atomic_at_same_price(side):
    book = OrderBook()
    early = register(book, "A", side)
    later = register(book, "B", side)
    book._rest_order(later)
    assert_rejected(book, book._rest_order, early)
    assert early.status is OrderStatus.PENDING


def test_best_prices_across_levels_and_cleanup():
    book = OrderBook()
    for key, side, price in [
        ("A", Side.BUY, 99), ("B", Side.BUY, 97), ("C", Side.BUY, 98),
        ("D", Side.SELL, 102), ("E", Side.SELL, 101), ("F", Side.SELL, 103),
    ]:
        book._rest_order(register(book, key, side, price))
    assert book.best_bid() == 99
    assert book.best_ask() == 101
    for side, levels, price in [(Side.BUY, book._bids, 99), (Side.SELL, book._asks, 101)]:
        levels[price + 10] = deque()
        book._remove_empty_level(side, price + 10)
        assert price + 10 not in levels
        book._remove_empty_level(side, price + 10)
        book._remove_empty_level(side, price)
        assert price in levels
        assert_storage(book)
    assert_rejected(book, book._remove_empty_level, "invalid", 99)
    assert_rejected(book, book._remove_empty_level, Side.SELL, 101.0)


def test_worksheet_events_one_to_four():
    book = OrderBook()
    events = [
        ("A", Side.SELL, 102, 4),
        ("B", Side.SELL, 101, 3),
        ("C", Side.SELL, 101, 5),
        ("D", Side.BUY, 99, 6),
    ]
    for sequence, (key, side, price, quantity) in enumerate(events, start=1):
        order = register(book, key, side, price, quantity)
        assert order.arrival_sequence == sequence
        book._rest_order(order)
        assert_storage(book)
        assert book.best_ask() == (102 if sequence == 1 else 101)
        assert book.best_bid() == (99 if sequence == 4 else None)

    assert book.bids == {99: deque(["D"])}
    assert book.asks == {101: deque(["B", "C"]), 102: deque(["A"])}
    assert {key: order.remaining_quantity for key, order in book.orders.items()} == {
        "A": 4, "B": 3, "C": 5, "D": 6,
    }

def test_audit_exploit_cannot_requeue_b_at_another_price():
    book = OrderBook()
    for key, price, qty in [("A", 102, 4), ("B", 101, 3), ("C", 101, 5)]:
        book._rest_order(register(book, key, Side.SELL, price, qty))
    snapshot = book.get_order("B")
    snapshot.status = OrderStatus.PENDING
    snapshot.price = 103
    assert_rejected(book, book._rest_order, snapshot)
    assert book.asks == {101: deque(["B", "C"]), 102: deque(["A"])}
    assert book.get_order("B").price == 101


def test_detached_records_and_read_only_book_properties():
    book = OrderBook()
    live = register(book, "A")
    expected = replace(live)
    for snapshot in (book.get_order("A"), book.orders["A"]):
        snapshot.order_id = "other"
        snapshot.side = Side.SELL
        snapshot.order_type = OrderType.MARKET
        snapshot.price = 0
        snapshot.arrival_sequence = 40
        snapshot.remaining_quantity = 0
        snapshot.status = OrderStatus.EXPIRED
    book.orders.clear()
    assert book.get_order("A") == expected
    assert book._orders["A"] is live
    assert isinstance(book.seen_ids, frozenset)
    for field in ("orders", "bids", "asks", "seen_ids", "next_arrival_sequence"):
        with pytest.raises(AttributeError):
            setattr(book, field, None)
    assert_storage(book)


def test_level_snapshots_are_detached_on_both_sides():
    book = OrderBook()
    book._rest_order(register(book, "B"))
    book._rest_order(register(book, "S", Side.SELL, 101))
    for levels, price in [(book.bids, 99), (book.asks, 101)]:
        levels[price].clear()
        levels.clear()
    assert book.bids == {99: deque(["B"])}
    assert book.asks == {101: deque(["S"])}
    assert_storage(book)


def test_membership_guard_even_if_internal_status_is_corrupted():
    book = OrderBook()
    first = register(book, "A")
    book._rest_order(first)
    book._rest_order(register(book, "B"))
    first.status = OrderStatus.PENDING
    first.arrival_sequence = 3
    before = deepcopy(vars(book))
    with pytest.raises(ValueError, match="already queued"):
        book._rest_order(first)
    assert vars(book) == before
    assert book._orders["A"] is first


@pytest.mark.parametrize("side,prices", [(Side.BUY, (99, 98)), (Side.SELL, (101, 102))])
def test_fifo_removal_promotes_next_price_then_empties_side(side, prices):
    book = OrderBook()
    best = book.best_bid if side is Side.BUY else book.best_ask
    first, second, last = [
        register(book, key, side, price)
        for key, price in zip("ABC", (prices[0], prices[0], prices[1]))
    ]
    for order in (first, second, last):
        book._rest_order(order)
    assert_rejected(book, book._remove_front, second)
    assert_rejected(book, book._remove_front, replace(first))
    assert_rejected(book, book._remove_front, replace(first, order_id="unknown"))
    book._remove_front(first)
    assert best() == prices[0]
    assert book._levels(side)[prices[0]] == deque(["B"])
    assert first.status is OrderStatus.PENDING and first.remaining_quantity == 6
    assert_rejected(book, book._remove_front, first)
    assert_rejected(book, register, book, "A")
    book._remove_front(second)
    assert prices[0] not in book._levels(side)
    assert best() == prices[1]
    assert_storage(book)
    book._remove_front(last)
    assert best() is None
    assert book._levels(side) == {}
    assert_storage(book)
