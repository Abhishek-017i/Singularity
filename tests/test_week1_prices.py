from datetime import date
from decimal import Decimal
from fractions import Fraction

from research.week1_prices import adjust


def test_powergrid_ex_date_boundaries():
    first = date(2021, 7, 29)
    second = date(2023, 9, 12)
    events = [(first, Fraction(3, 4)), (second, Fraction(3, 4))]
    for day, price, volume in [(date(2021, 7, 28), 9, 16), (first, 12, 12), (second, 16, 9)]:
        values, qty, _ = adjust(day, [Decimal(16)] * 4, 9, events)
        assert values == [price] * 4 and qty == volume


def test_hdfcamc_bonus():
    values, qty, _ = adjust(date(2025, 11, 25), [Decimal("5336.50")], 395282,
                            [(date(2025, 11, 26), Fraction(1, 2))])
    assert values == [Decimal("2668.25")] and qty == 790564


def test_round_once_and_preserve_raw():
    raw = [Decimal("1060.30")]
    values, qty, _ = adjust(date(2022, 11, 9), raw, 11, [(date(2022, 11, 10), Fraction(1, 6))])
    assert values == [Decimal("176.716667")] and qty == 66
    assert raw == [Decimal("1060.30")]
    assert adjust(date(2022, 11, 9), raw, 11, []) == (raw, 11, 1)
