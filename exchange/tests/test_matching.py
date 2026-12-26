"""Public submission behavior and post-event storage invariants."""

from copy import deepcopy
from dataclasses import FrozenInstanceError

import pytest

from exchange.models import OrderStatus, OrderType, Side, Trade
from exchange.order_book import OrderBook


def submit(book, key, side, price, quantity, kind=OrderType.LIMIT):
    before = book.orders
    result = book.submit_order(key, kind, side, price, quantity)
    records = book.orders
    incoming = records[key]
    assert result.order_id == key
    assert result.status is incoming.status
    assert result.remaining_quantity == incoming.remaining_quantity
    executed = sum(t.quantity for t in result.trades)
    if result.status is OrderStatus.EXPIRED:
        assert kind is OrderType.MARKET and result.expired_quantity > 0
    else:
        assert result.expired_quantity == 0
    assert executed + result.remaining_quantity + result.expired_quantity == quantity
    assert sum(o.remaining_quantity for o in before.values()) + quantity == (
        sum(o.remaining_quantity for o in records.values()) + 2 * executed + result.expired_quantity
    )
    for trade in result.trades:
        maker = before[trade.resting_order_id]
        assert trade.incoming_order_id == key
        assert maker.side is not side and maker.status is OrderStatus.RESTING
        assert trade.price == maker.price > 0
        assert 0 < trade.quantity <= maker.remaining_quantity
        assert records[maker.order_id].remaining_quantity == maker.remaining_quantity - trade.quantity

    assert book.best_bid() is None or book.best_ask() is None or book.best_bid() < book.best_ask()
    queued = []
    for direction, levels in ((Side.BUY, book.bids), (Side.SELL, book.asks)):
        for level, queue in levels.items():
            assert queue
            previous = 0
            for order_id in queue:
                order = records[order_id]
                assert order.side is direction and order.price == level
                assert order.order_type is OrderType.LIMIT
                assert order.arrival_sequence > previous
                previous = order.arrival_sequence
                queued.append(order_id)
    assert len(queued) == len(set(queued))
    assert set(queued) == book._queued_ids
    assert set(records) == book.seen_ids
    for order_id, order in records.items():
        assert type(order.remaining_quantity) is int
        if order_id in queued:
            assert order.status is OrderStatus.RESTING and order.remaining_quantity > 0
        else:
            assert order.status in (OrderStatus.FILLED, OrderStatus.EXPIRED)
            assert order.remaining_quantity == 0
    return result


@pytest.mark.parametrize("maker,taker,price,better_limit", [
    (Side.SELL, Side.BUY, 101, 105), (Side.BUY, Side.SELL, 99, 95),
])
@pytest.mark.parametrize("equal", [False, True])
def test_cross_executes_at_resting_price_and_preserves_fifo(maker, taker, price, better_limit, equal):
    book = OrderBook()
    submit(book, "A", maker, price, 5)
    submit(book, "B", maker, price, 3)
    original = book.get_order("A")
    result = submit(book, "C", taker, price if equal else better_limit, 2)
    assert result.trades == (Trade("C", "A", price, 2),)
    assert result.status is OrderStatus.FILLED
    assert book.get_order("A").remaining_quantity == 3
    assert book.get_order("A").arrival_sequence == original.arrival_sequence
    assert submit(book, "D", taker, price, 6).trades == (
        Trade("D", "A", price, 3), Trade("D", "B", price, 3)
    )
    assert not book.bids and not book.asks


@pytest.mark.parametrize("side,opposite,prices", [
    (Side.BUY, Side.SELL, (101, 102, 103)),
    (Side.SELL, Side.BUY, (99, 98, 97)),
])
def test_sweep_stops_at_limit_and_rests_remainder(side, opposite, prices):
    book = OrderBook()
    first, boundary, beyond = prices
    for key, price in (("A", beyond), ("B", boundary), ("C", first)):
        submit(book, key, opposite, price, 2)
    result = submit(book, "D", side, boundary, 7)
    assert result.trades == (Trade("D", "C", first, 2), Trade("D", "B", boundary, 2))
    assert result.status is OrderStatus.RESTING and result.remaining_quantity == 3
    assert book.get_order("D").arrival_sequence == 4
    assert book.get_order("A").remaining_quantity == 2
    assert (book.best_bid(), book.best_ask()) == tuple(sorted((boundary, beyond)))


@pytest.mark.parametrize("side,opposite", [(Side.BUY, Side.SELL), (Side.SELL, Side.BUY)])
@pytest.mark.parametrize("quantity,expired", [(4, 0), (6, 2)])
def test_market_sweep(side, opposite, quantity, expired):
    book = OrderBook()
    first, second = (101, 104) if side is Side.BUY else (104, 101)
    submit(book, "A", opposite, second, 3)
    submit(book, "B", opposite, first, 1)
    result = submit(book, "M", side, 0, quantity, OrderType.MARKET)
    assert result.trades == (Trade("M", "B", first, 1), Trade("M", "A", second, 3))
    assert result.expired_quantity == expired
    assert result.status is (OrderStatus.EXPIRED if expired else OrderStatus.FILLED)
    assert book.best_bid() is None and book.best_ask() is None


@pytest.mark.parametrize("side", [Side.BUY, Side.SELL])
def test_empty_market_expires(side):
    result = submit(OrderBook(), "M", side, 0, 8, OrderType.MARKET)
    assert result.trades == () and result.expired_quantity == 8
    assert result.status is OrderStatus.EXPIRED


@pytest.mark.parametrize("key,kind,side,price,qty", [
    ("A", OrderType.LIMIT, Side.BUY, 105, 1),
    ("B", OrderType.LIMIT, Side.BUY, 105, 1),
    ("C", OrderType.LIMIT, Side.BUY, 105, 1),
    ("D", OrderType.LIMIT, Side.BUY, 105, 1),
    ("", OrderType.LIMIT, Side.BUY, 105, 1),
    ("X", "L", Side.BUY, 105, 1),
    ("X", OrderType.LIMIT, "B", 105, 1),
    ("X", OrderType.MARKET, Side.BUY, 105, 1),
    ("X", OrderType.LIMIT, Side.BUY, 105.0, 1),
    ("X", OrderType.LIMIT, Side.BUY, 105, True),
])
def test_rejection_before_crossing_is_atomic(key, kind, side, price, qty):
    book = OrderBook()
    submit(book, "A", Side.SELL, 101, 1)
    submit(book, "B", Side.BUY, 0, 2, OrderType.MARKET)
    submit(book, "C", Side.SELL, 101, 1)
    submit(book, "D", Side.BUY, 101, 1)
    submit(book, "E", Side.SELL, 102, 2)
    originals = book._orders.copy()
    before = deepcopy(vars(book))
    with pytest.raises(ValueError):
        book.submit_order(key, kind, side, price, qty)
    assert vars(book) == before
    assert all(book._orders[k] is order for k, order in originals.items())


@pytest.mark.parametrize("side,prices", [(Side.BUY, (100, 99)), (Side.SELL, (101, 102))])
def test_exact_fill_promotes_next_best_level(side, prices):
    book = OrderBook()
    best = book.best_bid if side is Side.BUY else book.best_ask
    opposite = Side.SELL if side is Side.BUY else Side.BUY
    submit(book, "A", side, prices[0], 2)
    submit(book, "B", side, prices[1], 1)
    assert best() == prices[0]
    result = submit(book, "C", opposite, 0, 2, OrderType.MARKET)
    assert result.trades == (Trade("C", "A", prices[0], 2),)
    assert best() == prices[1]


def test_execution_result_and_snapshots_are_isolated():
    book = OrderBook()
    old = submit(book, "A", Side.SELL, 101, 4)
    result = submit(book, "B", Side.BUY, 102, 2)
    assert old.remaining_quantity == 4 and old.status is OrderStatus.RESTING
    assert isinstance(result.trades, tuple)
    with pytest.raises(FrozenInstanceError):
        result.remaining_quantity = 9
    with pytest.raises(FrozenInstanceError):
        result.trades[0].price = 9
    book.get_order("A").remaining_quantity = 0
    book.asks[101].clear()
    assert submit(book, "C", Side.BUY, 101, 2).trades == (Trade("C", "A", 101, 2),)


def test_worksheet_first_five_events():
    book = OrderBook()
    for key, side, price, qty in [
        ("A", Side.SELL, 102, 4), ("B", Side.SELL, 101, 3),
        ("C", Side.SELL, 101, 5), ("D", Side.BUY, 99, 6),
    ]:
        assert submit(book, key, side, price, qty).trades == ()
    result = submit(book, "E", Side.BUY, 102, 6)
    assert result.trades == (Trade("E", "B", 101, 3), Trade("E", "C", 101, 3))
    assert sum(t.price * t.quantity for t in result.trades) == 606
    assert book.get_order("B").status is book.get_order("E").status is OrderStatus.FILLED
    assert book.get_order("C").arrival_sequence == 3
    assert {p: list(q) for p, q in book.asks.items()} == {101: ["C"], 102: ["A"]}
    assert {p: list(q) for p, q in book.bids.items()} == {99: ["D"]}
    assert {k: o.remaining_quantity for k, o in book.orders.items()} == {
        "A": 4, "B": 0, "C": 2, "D": 6, "E": 0,
    }
