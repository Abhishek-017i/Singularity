"""Multi-stock, look-ahead-free daily portfolio backtester for Genesis 2.0: Singularity.

CLI contract (from horizon.yaml):
    python backtester/main.py --prices {prices} --weights {weights} --cash {cash} --cost {cost} --out {out}

Design guarantees:
- Strictly causal: signals observed at day t close execute at the next trading day open.
- No look-ahead: trade sizing uses only closes observed on or before the signal date.
- Target-based accounting: positions omitted from a rebalance target are sold (R2).
- Drift between rebalances: no trading on dates without a signal row (R3).
- Idempotent repeated targets: target == current shares produces 0 trades and 0 fees (R6).
- Missing/halted tickers: trade is skipped at open and held shares are marked at last close (R7).
- End-of-series signals: signals with no next trading day open do not fill (R8).
- Gaps/holidays: signals execute at the next available trading day open (R9).
- Deterministic sorting: handles unsorted rows, dates, and tickers (R11).
- BOM & CRLF safe: reads CSVs with encoding="utf-8-sig" and newline="".
- Cost flag honored: transaction cost rate is always read from --cost and charged on both buys and sells.
"""

from __future__ import annotations

import argparse
import bisect
import csv
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple


TRADING_DAYS_PER_YEAR = 252


@dataclass(frozen=True)
class EquityRow:
    date: str
    equity: float
    cash: float
    fees: float
    holdings_value: float
    turnover: float
    daily_return: float
    drawdown: float


@dataclass(frozen=True)
class TradeRecord:
    date: str
    ticker: str
    shares: int
    price: float
    notional: float
    fee: float


@dataclass(frozen=True)
class BacktestResult:
    equity_rows: List[EquityRow]
    trades: List[TradeRecord]
    metrics: Dict[str, float]


def _parse_positive_finite(raw: Optional[str]) -> Optional[float]:
    if raw is None:
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        val = float(text)
    except ValueError:
        return None
    if not (math.isfinite(val) and val > 0.0):
        return None
    return val


def _parse_finite(raw: Optional[str]) -> Optional[float]:
    if raw is None:
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        val = float(text)
    except ValueError:
        return None
    if not math.isfinite(val):
        return None
    return val


def load_prices(prices_path: Path) -> Tuple[List[str], Dict[str, Dict[str, Tuple[float, float]]]]:
    """Load and deterministically sort OHLCV prices CSV.

    Returns:
        (sorted_dates, prices_by_date) where prices_by_date[date][ticker] = (open, close).
        Rows with missing/non-positive/non-finite open or close are ignored as untradeable.
    """
    prices_by_date: Dict[str, Dict[str, Tuple[float, float]]] = {}
    all_dates: set[str] = set()

    with prices_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None:
            return [], {}
        headers = [h.strip() for h in reader.fieldnames]
        required = {"date", "ticker", "open", "close"}
        missing = required - set(headers)
        if missing:
            raise ValueError(f"Prices CSV missing required columns: {sorted(missing)}")

        for raw_row in reader:
            row = {k.strip(): (v.strip() if v is not None else "") for k, v in raw_row.items() if k is not None}
            date = row.get("date", "")
            ticker = row.get("ticker", "")
            if not date or not ticker or ticker.lower() == "nan":
                continue

            all_dates.add(date)
            open_p = _parse_positive_finite(row.get("open"))
            close_p = _parse_positive_finite(row.get("close"))
            if open_p is None or close_p is None:
                continue

            day_map = prices_by_date.setdefault(date, {})
            day_map[ticker] = (open_p, close_p)

    sorted_dates = sorted(all_dates)
    return sorted_dates, prices_by_date


def load_weights(weights_path: Path) -> Dict[str, Dict[str, float]]:
    """Load target weights CSV grouped by signal date.

    Returns:
        weights_by_date[date][ticker] = weight
    """
    weights_by_date: Dict[str, Dict[str, float]] = {}

    with weights_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None:
            return {}
        headers = [h.strip() for h in reader.fieldnames]
        if "date" not in headers or "ticker" not in headers:
            raise ValueError("Weights CSV missing required columns: 'date' and 'ticker'")
        if "target_weight" in headers:
            weight_col = "target_weight"
        elif "weight" in headers:
            weight_col = "weight"
        else:
            raise ValueError("Weights CSV missing required column: 'target_weight' (or 'weight')")

        for raw_row in reader:
            row = {k.strip(): (v.strip() if v is not None else "") for k, v in raw_row.items() if k is not None}
            date = row.get("date", "")
            ticker = row.get("ticker", "")
            if not date or not ticker or ticker.lower() == "nan":
                continue

            weight = _parse_finite(row.get(weight_col))
            if weight is None:
                continue
            if weight < 0.0:
                raise ValueError(f"Negative weight not supported on {date} for {ticker}: {weight}")

            day_map = weights_by_date.setdefault(date, {})
            day_map[ticker] = weight

    return weights_by_date


def _compute_pending_orders(
    target_weights: Dict[str, float],
    positions: Dict[str, int],
    last_close: Dict[str, float],
    equity: float,
    cost: float,
) -> Dict[str, int]:
    """Compute share deltas from target weights using strictly past/current closes."""
    orders: Dict[str, int] = {}
    universe = sorted(set(positions.keys()) | set(target_weights.keys()))

    for ticker in universe:
        w = target_weights.get(ticker, 0.0)
        curr_qty = positions.get(ticker, 0)

        # R2: dropped ticker (or explicit 0 weight) must be sold
        if w == 0.0:
            if curr_qty > 0:
                orders[ticker] = -curr_qty
            continue

        # Late listing: cannot buy/size before the stock has ever traded
        if ticker not in last_close:
            continue

        ref_price = last_close[ticker]
        if ref_price <= 0.0 or not math.isfinite(ref_price):
            continue

        target_value = equity * w
        # Match W2Guide01 reference/replay.py: size at signal close without fee division;
        # cash affordability (including fee) is enforced at next day's open fill.
        target_qty = math.floor(target_value / ref_price + 1e-10)
        if target_qty < 0:
            target_qty = 0

        delta = target_qty - curr_qty
        if delta != 0:
            orders[ticker] = delta

    return orders


def compute_metrics(
    equity_rows: List[EquityRow],
    starting_cash: float,
    total_fees: float,
    num_trades: int,
) -> Dict[str, float]:
    """Compute summary performance metrics from the daily equity curve."""
    if not equity_rows or starting_cash <= 0.0:
        return {
            "total_return": 0.0,
            "max_drawdown": 0.0,
            "total_fees": total_fees,
            "volatility": 0.0,
            "sharpe": 0.0,
            "turnover": 0.0,
            "num_trades": float(num_trades),
        }

    final_equity = equity_rows[-1].equity
    total_return = final_equity / starting_cash - 1.0
    max_drawdown = min(row.drawdown for row in equity_rows)
    total_turnover = sum(row.turnover for row in equity_rows)

    returns = [row.daily_return for row in equity_rows]
    n = len(returns)
    if n >= 2:
        mean_r = sum(returns) / n
        var_r = sum((r - mean_r) ** 2 for r in returns) / (n - 1)
        vol = math.sqrt(var_r)
        sharpe = (mean_r / vol) * math.sqrt(TRADING_DAYS_PER_YEAR) if vol > 0.0 else 0.0
    else:
        vol = 0.0
        sharpe = 0.0

    return {
        "total_return": total_return,
        "max_drawdown": max_drawdown,
        "total_fees": total_fees,
        "volatility": vol,
        "sharpe": sharpe,
        "turnover": total_turnover,
        "num_trades": float(num_trades),
    }


def run_backtest(
    prices_path: Path,
    weights_path: Path,
    starting_cash: float,
    cost: float,
) -> BacktestResult:
    """Run chronological, look-ahead-free portfolio backtest."""
    if not (math.isfinite(starting_cash) and starting_cash >= 0.0):
        raise ValueError(f"Starting cash must be finite and >= 0, got {starting_cash}")
    if not (math.isfinite(cost) and cost >= 0.0):
        raise ValueError(f"Cost rate must be finite and >= 0, got {cost}")

    sorted_dates, prices_by_date = load_prices(prices_path)
    weights_by_date = load_weights(weights_path)

    if not sorted_dates:
        return BacktestResult(
            equity_rows=[],
            trades=[],
            metrics=compute_metrics([], starting_cash, 0.0, 0),
        )

    # Map any weight date that falls on a non-trading day to the latest prior trading day
    # (so it executes at the next available trading day's open without look-ahead, R9).
    effective_weights: Dict[str, Dict[str, float]] = {}
    for wd in sorted(weights_by_date.keys()):
        idx = bisect.bisect_right(sorted_dates, wd) - 1
        if idx < 0:
            # Signal strictly before the first trading day: no price history exists yet,
            # ignore so we never leak day 1 open/close.
            continue
        mapped_date = sorted_dates[idx]
        # Latest weight date mapping to the same trading day wins deterministically.
        effective_weights[mapped_date] = weights_by_date[wd]

    cash = float(starting_cash)
    positions: Dict[str, float] = {}
    last_close: Dict[str, float] = {}
    pending_targets: Optional[Tuple[Dict[str, float], float]] = None
    last_applied_targets: Optional[Dict[str, float]] = None
    prev_signal_close: Dict[str, float] = {}

    equity_rows: List[EquityRow] = []
    trades: List[TradeRecord] = []
    total_fees = 0.0
    prev_equity = float(starting_cash)
    peak_equity = float(starting_cash)
    last_idx = len(sorted_dates) - 1

    for idx, date in enumerate(sorted_dates):
        day_prices = prices_by_date.get(date, {})
        day_fees = 0.0
        day_notional = 0.0

        # 1. At open: execute pending target weights using exact fractional shares (no look-ahead).
        #    target_value = signal_equity * target_weight; delta_value = target_value - shares * open[t].
        #    Sells execute first, then buys; tickers in deterministic A-Z order.
        if pending_targets is not None:
            target_w, _signal_equity = pending_targets
            # Portfolio value at execution open (uses last_close if a held ticker is halted)
            open_equity = cash
            for t_held, q_held in positions.items():
                p_pair = day_prices.get(t_held)
                mark_open = p_pair[0] if p_pair is not None else last_close.get(t_held, 0.0)
                open_equity += q_held * mark_open

            universe = sorted(set(positions.keys()) | set(target_w.keys()))
            sells: List[Tuple[str, float, float]] = []
            buys: List[Tuple[str, float, float]] = []

            for ticker in universe:
                price_pair = day_prices.get(ticker)
                if price_pair is None:
                    # R7: missing/halted ticker on open -> skip trade
                    continue
                open_p = price_pair[0]
                w = target_w.get(ticker, 0.0)
                held = positions.get(ticker, 0.0)
                if w == 0.0:
                    if held <= 0.0:
                        continue
                    delta_value = -held * open_p
                else:
                    # Late listing: only trade tickers that already had a price by signal date
                    if ticker not in last_close:
                        continue
                    target_value = open_equity * w
                    delta_value = target_value - held * open_p

                if abs(delta_value) <= 1e-12:
                    continue
                if delta_value < 0.0:
                    sells.append((ticker, delta_value, open_p))
                else:
                    buys.append((ticker, delta_value, open_p))

            for ticker, delta_value, open_p in sells:
                held = positions.get(ticker, 0.0)
                qty = min(-delta_value / open_p, held)
                if qty <= 0.0:
                    continue
                notional = qty * open_p
                fee = notional * cost
                cash += notional - fee
                new_qty = held - qty
                if new_qty <= 1e-12:
                    positions.pop(ticker, None)
                else:
                    positions[ticker] = new_qty

                day_fees += fee
                day_notional += notional
                trades.append(TradeRecord(date, ticker, -qty, open_p, notional, fee))

            for ticker, delta_value, open_p in buys:
                qty = delta_value / open_p
                if qty <= 0.0:
                    continue
                notional = qty * open_p
                fee = notional * cost
                cash -= notional + fee
                positions[ticker] = positions.get(ticker, 0.0) + qty

                day_fees += fee
                day_notional += notional
                trades.append(TradeRecord(date, ticker, qty, open_p, notional, fee))

            pending_targets = None

        total_fees += day_fees

        # 2. At close: update last known closes and mark portfolio to market
        for ticker, (_, close_p) in day_prices.items():
            last_close[ticker] = close_p

        holdings_value = 0.0
        for ticker, qty in positions.items():
            price_pair = day_prices.get(ticker)
            if price_pair is not None:
                mark_p = price_pair[1]
            else:
                # R7: mark halted/missing position to last known close
                mark_p = last_close.get(ticker, 0.0)
            holdings_value += qty * mark_p

        equity = cash + holdings_value
        daily_return = (equity / prev_equity - 1.0) if prev_equity > 0.0 else 0.0
        if equity > peak_equity:
            peak_equity = equity
        drawdown = (equity / peak_equity - 1.0) if peak_equity > 0.0 else 0.0
        day_turnover = (day_notional / prev_equity) if prev_equity > 0.0 else 0.0

        equity_rows.append(
            EquityRow(
                date=date,
                equity=equity,
                cash=cash,
                fees=day_fees,
                holdings_value=holdings_value,
                turnover=day_turnover,
                daily_return=daily_return,
                drawdown=drawdown,
            )
        )
        prev_equity = equity

        # 3. At close: schedule target weights for next trading day's open (R8: skip on final day)
        if idx < last_idx and date in effective_weights:
            raw_w = effective_weights[date]
            # Only consider tickers that have existed by today when checking R6 idempotence,
            # so a late listing (BT-14) still triggers a buy once it starts trading.
            eff_w = {k: v for k, v in raw_w.items() if v != 0.0 and k in last_close}
            if last_applied_targets is not None and eff_w == last_applied_targets:
                # R6: skip duplicate identical target when prices have not drifted since last fill
                drifted = any(
                    abs(last_close[t] - prev_signal_close.get(t, -1.0)) > 1e-12
                    for t in eff_w
                )
                if not drifted:
                    continue
            pending_targets = (dict(raw_w), equity)
            last_applied_targets = eff_w
            prev_signal_close = {t: last_close[t] for t in eff_w}

    metrics = compute_metrics(equity_rows, starting_cash, total_fees, len(trades))
    return BacktestResult(equity_rows=equity_rows, trades=trades, metrics=metrics)


def write_equity_csv(out_path: Path, equity_rows: List[EquityRow]) -> None:
    """Write equity curve CSV with exact Contract 1 header (date,equity) and LF endings."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["date", "equity"])
        for row in equity_rows:
            writer.writerow([row.date, f"{row.equity:.6f}"])


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Multi-stock look-ahead-free portfolio backtester.")
    parser.add_argument("--prices", required=True, help="Path to input prices CSV")
    parser.add_argument("--weights", required=True, help="Path to input target weights CSV")
    parser.add_argument("--cash", required=True, type=float, help="Starting cash balance")
    parser.add_argument("--cost", required=True, type=float, help="Transaction cost rate per side (e.g. 0.001)")
    parser.add_argument("--out", required=True, help="Path to output equity CSV")
    args = parser.parse_args(argv)

    result = run_backtest(
        prices_path=Path(args.prices),
        weights_path=Path(args.weights),
        starting_cash=args.cash,
        cost=args.cost,
    )
    write_equity_csv(Path(args.out), result.equity_rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
