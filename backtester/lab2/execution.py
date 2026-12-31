"""Price and book pending orders using only the next session's opening prices."""
from dataclasses import dataclass
from datetime import date
from math import floor, isfinite
from typing import Mapping

from .inputs import TOLERANCE
from .portfolio import Portfolio, cash_after_fill


@dataclass(frozen=True)
class Fill:
    day: date
    ticker: str
    shares: int
    price: float
    fee: float


@dataclass(frozen=True)
class Execution:
    fee_rate: float = 0.001
    slippage: float = 0.0

    def __post_init__(self):
        for name, value in (("fee rate", self.fee_rate), ("slippage", self.slippage)):
            if not 0 <= value < 1:
                raise ValueError(f"{name} must be in [0, 1)")

    def _buy_quantity(self, requested: int, price: float, cash: float) -> int:
        unit_cost = price * (1 + self.fee_rate)
        if cash >= requested * unit_cost:
            shares = requested
        else:
            shares = min(requested, floor(cash / unit_cost + TOLERANCE))
        # Share-count tolerance can be too generous in currency units.
        # Check the same subtraction order as Portfolio.record_fill.
        notional = shares * price
        if cash_after_fill(cash, notional, notional * self.fee_rate) < 0:
            # Above 2**53 shares, subtracting one can leave the same float.
            # Search only when the initial estimate exceeds available cash.
            low, high = 0, shares
            while high - low > 1:
                mid = (low + high) // 2
                amount = mid * price
                if cash_after_fill(cash, amount, amount * self.fee_rate) < 0:
                    high = mid
                else:
                    low = mid
            return low
        return shares

    def execute_open(self, account: Portfolio, day: date,
                     opens: Mapping[str, float]) -> tuple[Fill, ...]:
        """Consume a single open. The portfolio supplies sells before buys."""
        if opens.keys() != account.holdings.keys():
            raise ValueError("Expected one opening price per portfolio ticker")
        for ticker, price in opens.items():
            if (not isfinite(price * (1 + self.slippage) * (1 + self.fee_rate))
                    or price * (1 - self.slippage) <= 0):
                raise ValueError(f"Invalid opening price for {ticker}")

        fills = []
        for ticker, shares in account.begin_day(day):
            if shares > 0:
                price = opens[ticker] * (1 + self.slippage)
                shares = self._buy_quantity(shares, price, account.cash)
                if not shares:
                    continue
            else:
                price = opens[ticker] * (1 - self.slippage)
            fee = abs(shares) * price * self.fee_rate
            account.record_fill(ticker, shares, price, fee)
            fills.append(Fill(day, ticker, shares, price, fee))
        return tuple(fills)
