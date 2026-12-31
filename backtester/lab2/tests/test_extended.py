"""Independent integer accounting checks for the floating-point replay."""
from datetime import date, timedelta
from random import Random

import pytest

from backtester.lab2.execution import Execution
from backtester.lab2.portfolio import Portfolio

START = date(2021, 1, 1)


@pytest.mark.parametrize("cash,close,expected", [
    (805805, 8.05805, 100000), (805805, 8.05, 100000), (805804.99, 8.05, 99999),
])
def test_fee_boundary(cash, close, expected):
    account = Portfolio(("A",), cash)
    account.begin_day(START)
    account.close_day({"A": close}, {"A": 1})
    fill, = Execution().execute_open(account, START + timedelta(days=1), {"A": 8.05})
    assert fill.shares == expected
    assert account.cash == pytest.approx(0 if expected == 100000 else 8.04805, abs=1e-9)


def test_gap_then_crash_and_exit():
    account = Portfolio(("A",))
    model = Execution(0)
    account.begin_day(START)
    account.close_day({"A": .01}, {"A": 1})
    buy, = model.execute_open(account, START + timedelta(days=1), {"A": 500})
    assert buy.shares == 2
    assert account.close_day({"A": .01}, {"A": 0}).equity == .02
    sell, = model.execute_open(account, START + timedelta(days=2), {"A": .01})
    assert sell.shares == -2
    assert account.cash == .02


# Cents and two basis-point factors need ten decimal places in rupees.
SCALE = 10**10
CENT = SCALE // 100


def money(units):
    return pytest.approx(units / SCALE, abs=1e-8, rel=0)


@pytest.mark.parametrize("seed", range(100))
def test_integer_ledger(seed):
    rng = Random(seed)
    symbols = "ABCD"
    fee = rng.choice([0, 1, 10, 50])
    slip = rng.choice([0, 2, 20, 100])
    model = Execution(fee / 10000, slip / 10000)
    account = Portfolio(tuple(reversed(symbols)))
    cash = 1000 * SCALE
    held = dict.fromkeys(symbols, 0)
    orders = {}
    for i in range(20):
        day = START + timedelta(days=i)
        opens = {t: rng.randint(1000, 15000) for t in symbols}
        closes = {t: opens[t] + rng.randint(-500, 500) for t in symbols}
        fills = model.execute_open(account, day, {t: p / 100 for t, p in opens.items()})
        expected = []
        fees = 0
        for side in (-1, 1):
            for t in symbols:
                qty = orders.get(t, 0)
                if side * qty <= 0:
                    continue
                base = opens[t] * (10000 + side * slip)
                price = base * 10000
                if side == 1:
                    qty = min(qty, cash // (price + base * fee))
                if qty:
                    cost = abs(qty) * base * fee
                    fees += cost
                    cash -= qty * price + cost
                    held[t] += qty
                    expected.append((day, t, qty, money(price), money(cost)))
        assert [(f.day, f.ticker, f.shares, f.price, f.fee) for f in fills] == expected
        equity = cash + sum(held[t] * closes[t] * CENT for t in symbols)
        weights = None
        orders = {}
        if i % 5 != 3:
            cuts = [0, *sorted(rng.randint(0, 100) for _ in range(3)), 100]
            pct = {t: cuts[j+1] - cuts[j] for j, t in enumerate(symbols)}
            if i == 18:
                pct = dict.fromkeys(symbols, 0)
            weights = {t: pct[t] / 100 for t in symbols}
            orders = {t: equity * pct[t] // (closes[t] * CENT * 100) - held[t]
                      for t in symbols}
        result = account.close_day({t: p / 100 for t, p in closes.items()}, weights, last=i == 19)
        assert result.next_orders == (orders if weights is not None else None)
        assert result.holdings == held
        assert result.cash >= 0
        assert result.cash == money(cash)
        assert result.fees == money(fees)
        assert result.equity == money(equity)


def test_large_order_when_one_share_is_below_float_resolution():
    account = Portfolio(("A",), 1e20)
    account.begin_day(START)
    account.close_day({"A": 10}, {"A": 1})
    fill, = Execution(.001, .002).execute_open(
        account, START + timedelta(days=1), {"A": 18.01})
    assert fill.shares == pytest.approx(1e20 / (18.01 * 1.002 * 1.001), rel=1e-15)
    assert 0 <= account.cash < 1e5
