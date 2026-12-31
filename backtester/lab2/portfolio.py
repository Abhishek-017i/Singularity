"""Week 2 portfolio accounting. Execution supplies actual fill prices and fees."""
from dataclasses import dataclass
from datetime import date
from math import floor, fsum, isfinite, ulp
from types import MappingProxyType
from typing import Mapping

from .inputs import TOLERANCE


@dataclass(frozen=True)
class Balance:
    day: date
    cash: float
    holdings: Mapping[str, int]
    fees: float
    equity: float
    # Includes theoretical last-day orders for the worksheet.
    next_orders: Mapping[str, int] | None


def cash_after_fill(cash: float, notional: float, fee: float) -> float:
    """Allow two floating-point steps for rounding at the account's scale."""
    balance = cash - notional - fee
    if -max(TOLERANCE, 2 * ulp(cash)) <= balance < 0:
        return 0.0
    return balance


class Portfolio:
    """One shared cash account and a single opportunity to fill each target."""

    def __init__(self, tickers: tuple[str, ...], cash: float = 1000.0):
        if not tickers or len(set(tickers)) != len(tickers):
            raise ValueError("Expected a nonempty universe of unique tickers")
        if not isfinite(cash) or cash < 0:
            raise ValueError("Invalid starting cash")
        self._cash = cash
        self._held = dict.fromkeys(sorted(tickers), 0)
        self._targets = {}
        self._orders = {}
        self._day = None
        self._active = False
        self._finished = False
        self._fees = 0.0

    @property
    def cash(self) -> float:
        return self._cash

    @property
    def holdings(self) -> Mapping[str, int]:
        return MappingProxyType(self._held)

    def begin_day(self, day: date) -> tuple[tuple[str, int], ...]:
        """Return signed requests for this open, sells first, then buys, A–Z."""
        if self._finished or self._active:
            raise RuntimeError("Cannot open another session")
        if self._day is not None and day <= self._day:
            raise ValueError("Sessions must be strictly chronological")
        self._day = day
        self._active = True
        self._fees = 0.0
        self._orders = {t: n - self._held[t] for t, n in self._targets.items()
                        if n != self._held[t]}
        self._targets = {}
        return tuple(sorted(self._orders.items(), key=lambda pair: (pair[1] > 0, pair[0])))

    def record_fill(self, ticker: str, shares: int, price: float, fee: float) -> None:
        """Book a single execution. Any unfilled part expires at this open."""
        if not self._active:
            raise RuntimeError("No open session")
        if type(shares) is not int or shares == 0:
            raise ValueError("Expected a nonzero whole share quantity")
        request = self._orders.get(ticker, 0)
        if shares * request <= 0 or abs(shares) > abs(request):
            raise ValueError("Fill does not match an outstanding order")
        if not isfinite(price) or price <= 0 or not isfinite(fee) or fee < 0:
            raise ValueError("Invalid fill price or fee")
        remaining = cash_after_fill(self._cash, shares * price, fee)
        if not isfinite(remaining) or remaining < 0:
            raise ValueError("Invalid cash balance after fill")
        self._cash = remaining
        self._held[ticker] += shares
        self._fees += fee
        del self._orders[ticker]

    def close_day(self, closes: Mapping[str, float], weights: Mapping[str, float] | None,
                  *, last: bool = False) -> Balance:
        """Mark holdings to market and size every target from one equity value."""
        if not self._active:
            raise RuntimeError("No open session")
        if closes.keys() != self._held.keys() or any(
                not isfinite(p) or p <= 0 for p in closes.values()):
            raise ValueError("Expected a positive close for every ticker")
        equity = self._cash + fsum(n * closes[t] for t, n in self._held.items())
        if not isfinite(equity):
            raise ValueError("Nonfinite equity")
        targets = {}
        orders = None
        if weights is not None:
            if (weights.keys() != self._held.keys()
                    or any(not isfinite(w) or w < 0 for w in weights.values())
                    or fsum(weights.values()) > 1 + TOLERANCE):
                raise ValueError("Invalid closing weights")
            targets = {t: floor(equity * weights[t] / closes[t] + TOLERANCE)
                       for t in self._held}
            orders = MappingProxyType({t: n - self._held[t] for t, n in targets.items()})
        self._targets = {} if last else targets
        self._orders.clear()
        self._active = False
        self._finished = last
        return Balance(self._day, self._cash, MappingProxyType(self._held.copy()),
                       self._fees, equity, orders)
