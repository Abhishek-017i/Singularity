"""Preflight the Week 2 replay inputs without executing any orders."""
import argparse
import csv
from dataclasses import dataclass
from datetime import date
from math import fsum, isfinite
from pathlib import Path

PRICE_FIELDS = ("date", "ticker", "open", "high", "low", "close", "volume")
WEIGHT_FIELDS = ("date", "ticker", "target_weight")
TOLERANCE = 1e-10


class InputError(ValueError):
    """Invalid lab data or execution rates."""


@dataclass(frozen=True)
class Session:
    day: date
    opens: dict[str, float]
    closes: dict[str, float]
    # None means no decision. A complete zero vector means exit.
    weights: dict[str, float] | None


@dataclass(frozen=True)
class ReplayInputs:
    tickers: tuple[str, ...]
    sessions: tuple[Session, ...]
    fee: float
    slippage: float


def _number(raw, where):
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError):
        raise InputError(f"{where} must be numeric, got {raw!r}") from None
    if not isfinite(value):
        raise InputError(f"{where} must be finite")
    return value


def _rate(raw, name):
    value = _number(raw, name)
    if not 0 <= value < 1:
        raise InputError(f"{name} must be in [0, 1)")
    return value


def _rows(path, required):
    """Yield unique keys with source locations, independent of CSV row order."""
    seen = set()
    try:
        with Path(path).open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, strict=True)
            header = next(reader, [])
            if len(header) != len(set(header)):
                raise InputError(f"{path}: duplicate column name")
            missing = sorted(set(required) - set(header))
            if missing:
                raise InputError(f"{path}: missing columns {', '.join(missing)}")
            for values in reader:
                line = reader.line_num
                if not values:
                    continue
                where = f"{path}:{line}"
                if len(values) != len(header):
                    raise InputError(f"{where}: expected {len(header)} fields, got {len(values)}")
                row = dict(zip(header, values))
                try:
                    day = date.fromisoformat(row["date"])
                    if day.isoformat() != row["date"]:
                        raise ValueError
                except ValueError:
                    raise InputError(f"{where}: expected YYYY-MM-DD, got {row['date']!r}") from None
                ticker = row["ticker"].strip()
                if not ticker:
                    raise InputError(f"{where}: empty ticker")
                where += f" ({day} {ticker})"
                if (day, ticker) in seen:
                    raise InputError(f"{where}: duplicate date and ticker")
                seen.add((day, ticker))
                yield day, ticker, row, where
    except csv.Error as exc:
        raise InputError(f"{path}: malformed CSV near line {reader.line_num}: {exc}") from exc
    except (OSError, UnicodeError) as exc:
        raise InputError(f"{path}: {exc}") from exc


def _check_universe(path, day, rows, names):
    missing = sorted(names - rows.keys())
    extra = sorted(rows.keys() - names)
    if missing or extra:
        raise InputError(f"{path}: {day}: missing tickers {missing}, unexpected tickers {extra}")


def load_inputs(prices, weights=None, fee=0.001, slippage=0.0) -> ReplayInputs:
    """Validate the fixed universe. Omit weights for price-only strategy input."""
    fee = _rate(fee, "fee")
    slippage = _rate(slippage, "slippage")
    bars = {}
    for day, ticker, row, where in _rows(prices, PRICE_FIELDS):
        opening = _number(row["open"], f"{where} open")
        closing = _number(row["close"], f"{where} close")
        if min(opening, closing) <= 0:
            raise InputError(f"{where}: open and close must be positive")
        bars.setdefault(day, {})[ticker] = (opening, closing)
    if not bars:
        raise InputError(f"{prices}: no price rows")
    days = sorted(bars)
    names = set(bars[days[0]])
    tickers = tuple(sorted(names))
    for day in days:
        _check_universe(prices, day, bars[day], names)

    decisions = {}
    weight_rows = () if weights is None else _rows(weights, WEIGHT_FIELDS)
    for day, ticker, row, where in weight_rows:
        if day not in bars:
            raise InputError(f"{where}: no prices for decision date")
        weight = _number(row["target_weight"], f"{where} target_weight")
        if not 0 <= weight <= 1 + TOLERANCE:
            raise InputError(f"{where}: target_weight outside [0, 1]")
        decisions.setdefault(day, {})[ticker] = weight

    sessions = []
    for day in days:
        targets = decisions.get(day)
        if targets is not None:
            _check_universe(weights, day, targets, names)
            total = fsum(targets.values())
            if total > 1 + TOLERANCE:
                raise InputError(f"{weights}: {day}: total weight {total:g} exceeds 1")
            targets = {t: targets[t] for t in tickers}
        sessions.append(Session(day, {t: bars[day][t][0] for t in tickers},
                                {t: bars[day][t][1] for t in tickers}, targets))
    return ReplayInputs(tickers, tuple(sessions), fee, slippage)


def parse_cli(description, argv=None) -> ReplayInputs:
    """Share the positional lab arguments between preflight and replay."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("prices")
    parser.add_argument("weights")
    parser.add_argument("rates", nargs="*", metavar="RATE")
    args = parser.parse_args(argv)
    if len(args.rates) not in (0, 2):
        parser.error("supply both fee and slippage, or omit both")
    try:
        return load_inputs(args.prices, args.weights, *args.rates)
    except InputError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    data = parse_cli(__doc__)
    count = sum(s.weights is not None for s in data.sessions)
    print(f"Valid: {len(data.sessions)} sessions, {len(data.tickers)} tickers, "
          f"{count} decision dates, fee={data.fee:g}, slippage={data.slippage:g}")
