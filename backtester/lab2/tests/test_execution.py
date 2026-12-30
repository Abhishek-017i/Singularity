from datetime import date

import pytest

from backtester.lab2.execution import Execution, Fill
from backtester.lab2.portfolio import Portfolio


def day(n):
    return date(2026, 1, n)


def pending_buy():
    account = Portfolio(("A",))
    account.begin_day(day(5))
    account.close_day({"A": 100}, {"A": 1})
    return account


@pytest.mark.parametrize("fee,slip", [
    (-.1, 0), (1, 0), (float("nan"), 0), (0, -1), (0, 1), (0, float("inf")),
])
def test_invalid_rates(fee, slip):
    with pytest.raises(ValueError):
        Execution(fee, slip)


@pytest.mark.parametrize("bad", [{}, {"B": 100}, {"A": 0}, {"A": -10},
                                  {"A": float("inf")}, {"A": float("nan")}])
def test_bad_open_does_not_consume_pending_orders(bad):
    account = pending_buy()
    model = Execution(0)
    with pytest.raises(ValueError):
        model.execute_open(account, day(6), bad)
    assert model.execute_open(account, day(6), {"A": 100})[0].shares == 10


def test_cap_charges_only_filled_shares_and_expires_remainder():
    account = pending_buy()
    model = Execution()
    fill, = model.execute_open(account, day(6), {"A": 102})
    assert fill.shares == 9
    assert fill.fee == pytest.approx(.918)
    assert account.cash == pytest.approx(81.082)
    account.close_day({"A": 110}, None)
    assert model.execute_open(account, day(7), {"A": 10}) == ()


def test_stress_round_trip_uses_slipped_notional_on_both_sides():
    account = Portfolio(("A",))
    model = Execution(.001, .002)
    assert model.execute_open(account, day(5), {"A": 98}) == ()
    account.close_day({"A": 100}, {"A": .4})
    buy, = model.execute_open(account, day(6), {"A": 102})
    assert buy.shares == 4
    assert buy.price == pytest.approx(102.204)
    assert buy.fee == pytest.approx(.408816)
    account.close_day({"A": 110}, {"A": 0})
    sale, = model.execute_open(account, day(7), {"A": 108})
    assert sale.shares == -4
    assert sale.price == pytest.approx(107.784)
    assert sale.fee == pytest.approx(.431136)
    assert account.cash == pytest.approx(1021.480048)


@pytest.mark.parametrize("fee,slip,price,expected", [
    (0, 0, 100, 10), (.001, 0, 100, 9), (0, .002, 100, 9),
    (.001, .002, 99.8, 9), (0, 0, 100.0000000005, 9), (0, 0, 50, 10),
])
def test_affordability(fee, slip, price, expected):
    account = pending_buy()
    fill, = Execution(fee, slip).execute_open(account, day(6), {"A": price})
    assert fill.shares == expected
    assert account.cash >= 0


def test_no_cash_for_one_share_including_fee():
    account = pending_buy()
    assert Execution().execute_open(account, day(6), {"A": 1000}) == ()
    assert account.cash == 1000
    assert account.close_day({"A": 1000}, None).fees == 0


def test_shared_cash_sale_funds_alphabetical_buys():
    account = Portfolio(("Z", "B", "A"))
    model = Execution(0)
    marks = dict.fromkeys("ABZ", 100)
    model.execute_open(account, day(5), marks)
    account.close_day(marks, {"A": 0, "B": 0, "Z": 1})
    model.execute_open(account, day(6), marks)
    assert account.cash == 0
    account.close_day(marks, {"A": .5, "B": .5, "Z": 0})
    assert model.execute_open(account, day(7), {"Z": 100, "B": 150, "A": 150}) == (
        Fill(day(7), "Z", -10, 100, 0),
        Fill(day(7), "A", 5, 150, 0),
        Fill(day(7), "B", 1, 150, 0),
    )
    assert account.cash == 100
