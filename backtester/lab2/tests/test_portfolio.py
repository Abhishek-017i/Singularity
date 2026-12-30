import csv
from datetime import date
from pathlib import Path

import pytest

from backtester.lab2.portfolio import Portfolio


def day(n):
    return date(2026, 1, n)


def test_six_day_worksheet():
    # Fill prices and charges are supplied independently of portfolio sizing.
    sessions = [
        ([], [100, 50], [.4, .3]),
        ([("A", 4, 102, .408), ("B", 6, 49, .294)], [110, 48], [0, .6]),
        ([("A", -4, 108, .432), ("B", 6, 50, .300)], [100, 52], None),
        ([], [95, 55], [0, 0]),
        ([("B", -12, 53, .636)], [105, 50], None),
        ([], [112, 45], [.5, 0]),
    ]
    account = Portfolio(("B", "A"))
    with (Path(__file__).parents[1] / "worksheet.csv").open() as f:
        rows = list(csv.DictReader(f))
    for i, (row, (fills, prices, weights)) in enumerate(zip(rows, sessions, strict=True)):
        assert account.begin_day(date.fromisoformat(row["date"])) == tuple(f[:2] for f in fills)
        for fill in fills:
            account.record_fill(*fill)
        result = account.close_day(dict(zip("AB", prices)),
                                   None if weights is None else dict(zip("AB", weights)),
                                   last=i == len(rows)-1)
        assert result.holdings == {t: int(row["shares_"+t]) for t in "AB"}
        assert result.cash == pytest.approx(float(row["cash"]))
        assert result.fees == pytest.approx(float(row["fees_today"]))
        assert result.equity == pytest.approx(float(row["equity"]))
        expected = {t: int(row["next_order_"+t]) for t in "AB" if row["next_order_"+t]}
        assert result.next_orders == (expected or None)
    with pytest.raises(RuntimeError):
        account.begin_day(day(13))


def buy_order():
    p = Portfolio(("A",))
    p.begin_day(day(5))
    p.close_day({"A": 100}, {"A": 1})
    assert p.begin_day(day(6)) == (("A", 10),)
    return p


def test_partial_buy_expires_and_final_holding_stays():
    p = buy_order()
    p.record_fill("A", 9, 102, .918)
    with pytest.raises(ValueError):
        p.record_fill("A", 1, 50, 0)
    p.close_day({"A": 110}, None)
    assert p.begin_day(day(7)) == ()
    end = p.close_day({"A": 112}, {"A": 0}, last=True)
    assert end.holdings["A"] == 9
    assert end.cash == pytest.approx(81.082)
    assert end.equity == pytest.approx(1089.082)
    assert end.fees == 0


def test_unfilled_order_expires():
    p = buy_order()
    p.close_day({"A": 1100}, None)
    assert p.begin_day(day(7)) == ()
    assert p.cash == 1000


def test_sells_before_buys_and_immutable_history():
    p = Portfolio(("Z", "B", "A"))
    prices = dict.fromkeys("ABZ", 100)
    p.begin_day(day(5))
    first = p.close_day(prices, {"A": 0, "B": 0, "Z": 1})
    p.begin_day(day(6))
    p.record_fill("Z", 10, 100, 0)
    p.close_day(prices, {"A": .5, "B": .5, "Z": 0})
    assert p.begin_day(day(7)) == (("Z", -10), ("A", 5), ("B", 5))
    assert first.holdings["Z"] == 0
    with pytest.raises(TypeError):
        p.holdings["Z"] = 0


@pytest.mark.parametrize("fill", [
    ("A", -1, 1, 0), ("A", 11, 1, 0), ("A", 0, 1, 0), ("A", 1.5, 1, 0),
    ("A", True, 1, 0), ("B", 1, 1, 0), ("A", 10, 100, .01),
    ("A", 1, 0, 0), ("A", 1, float("nan"), 0), ("A", 1, 1, -1),
    ("A", 1, 1, float("inf")),
])
def test_bad_fill_does_not_change_account_or_consume_order(fill):
    p = buy_order()
    with pytest.raises(ValueError):
        p.record_fill(*fill)
    assert p.cash == 1000 and p.holdings["A"] == 0
    p.record_fill("A", 10, 100, 0)
    assert p.cash == 0


def test_session_guards():
    p = Portfolio(("A",))
    with pytest.raises(RuntimeError):
        p.record_fill("A", 1, 1, 0)
    p.begin_day(day(5))
    with pytest.raises(RuntimeError):
        p.begin_day(day(6))
    with pytest.raises(ValueError):
        p.close_day({}, None)
    with pytest.raises(ValueError):
        p.close_day({"A": 1}, {"A": 1.2})
    p.close_day({"A": 1}, None)
    with pytest.raises(ValueError):
        p.begin_day(day(5))
    with pytest.raises(RuntimeError):
        p.close_day({"A": 1}, None)
