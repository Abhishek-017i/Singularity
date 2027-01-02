import pytest

from exchange.models import OrderType, Side
from exchange.parser import Cancellation, ParseError, Submission, parse_line


def test_valid_commands():
    assert parse_line(" L A B 99 2\n") == Submission("A", OrderType.LIMIT, Side.BUY, 99, 2)
    assert parse_line("M\tB S 0 4") == Submission("B", OrderType.MARKET, Side.SELL, 0, 4)
    assert parse_line("X A") == Cancellation("A")
    assert parse_line(" \t\n") is None


@pytest.mark.parametrize("line,expected", [
    ("L 01 B 100 5", Submission("01", OrderType.LIMIT, Side.BUY, 100, 5)),
    ("L 1 B 100 5", Submission("1", OrderType.LIMIT, Side.BUY, 100, 5)),
    ("M 00 S 0 3", Submission("00", OrderType.MARKET, Side.SELL, 0, 3)),
    ("M 0 S 0 3", Submission("0", OrderType.MARKET, Side.SELL, 0, 3)),
    ("X 007", Cancellation("007")),
])
def test_order_ids_preserve_leading_zeros(line, expected):
    assert parse_line(line) == expected


@pytest.mark.parametrize("line", [
    "Y A", "X A extra", "L A B 99", "M A S 0 2 extra", "L A Z 1 2",
    "L A B 0 3", "L A B -1 3", "M A B 1 2", "M A S 0 0", "L A B 1 -3",
    "L A B 1.0 2", "M A B 0 1e3", "L A S 1_0 2", "L A S 2 True", "L A S +1 2",
])
def test_invalid_input_retains_identifiable_id(line):
    with pytest.raises(ParseError) as error:
        parse_line(line)
    assert error.value.order_id == "A"


@pytest.mark.parametrize("line", ["X", "L", "M", "unknown"])
def test_missing_id(line):
    with pytest.raises(ParseError) as error:
        parse_line(line)
    assert error.value.order_id is None
