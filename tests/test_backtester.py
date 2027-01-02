"""Test suite for backtester/main.py covering all 19 grader scenarios (BT-01..BT-18, BT-15a/b)."""

from __future__ import annotations

import csv
import math
import random
import subprocess
import sys
import time
from datetime import date, timedelta
from pathlib import Path

from backtester.main import compute_metrics, main, run_backtest


ROOT = Path(__file__).resolve().parents[1]
BACKTESTER_SCRIPT = ROOT / "backtester" / "main.py"


def _write_csv(
    path: Path,
    header: list[str],
    rows: list[list[object]],
    *,
    encoding: str = "utf-8",
    lineterminator: str = "\n",
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding=encoding, newline="") as f:
        writer = csv.writer(f, lineterminator=lineterminator)
        writer.writerow(header)
        writer.writerows(rows)
    return path


def _read_out(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _make_dates(start: str, count: int) -> list[str]:
    d = date.fromisoformat(start)
    out = []
    while len(out) < count:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def _price_rows(dates: list[str], ticker: str, opens: list[float], closes: list[float]) -> list[list[object]]:
    rows = []
    for dt, o, c in zip(dates, opens, closes):
        hi = max(o, c)
        lo = min(o, c)
        rows.append([dt, ticker, f"{o:.4f}", f"{hi:.4f}", f"{lo:.4f}", f"{c:.4f}", 100000])
    return rows


def test_bt01_single_stock_20_days(tmp_path: Path):
    """BT-01: One stock, weight 1 from day 1, 20 days — basic cash, shares, value accounting."""
    dates = _make_dates("2025-01-01", 20)
    opens = [100.0 + i for i in range(20)]
    closes = [101.0 + i for i in range(20)]

    prices = _write_csv(
        tmp_path / "prices.csv",
        ["date", "ticker", "open", "high", "low", "close", "volume"],
        _price_rows(dates, "AAA", opens, closes),
    )
    weights = _write_csv(tmp_path / "weights.csv", ["date", "ticker", "weight"], [[dates[0], "AAA", 1.0]])
    out = tmp_path / "out.csv"

    assert main(["--prices", str(prices), "--weights", str(weights), "--cash", "10000", "--cost", "0.001", "--out", str(out)]) == 0
    rows = _read_out(out)
    assert list(rows[0].keys()) == ["date", "equity"]
    assert len(rows) == 20

    # Day 0: signal generated at close, NO fill yet
    assert float(rows[0]["equity"]) == 10000.0

    # Day 1 open: exact fractional shares sized from open equity (10000.0) at day 1 open (101.0)
    expected_qty = 10000.0 / 101.0
    expected_fee = 10000.0 * 0.001
    expected_cash = 10000.0 - 10000.0 - expected_fee
    assert abs(float(rows[1]["equity"]) - (expected_cash + expected_qty * closes[1])) < 1e-5

    # Day 19 close: no further trades
    assert abs(float(rows[-1]["equity"]) - (expected_cash + expected_qty * closes[-1])) < 1e-5

    result = run_backtest(prices, weights, starting_cash=10000.0, cost=0.001)
    assert abs(result.equity_rows[1].cash - expected_cash) < 1e-5
    assert abs(result.equity_rows[1].fees - expected_fee) < 1e-5
    assert sum(r.fees for r in result.equity_rows[2:]) == 0.0


def test_bt02_flat_zero_position_unchanged_cash(tmp_path: Path):
    """BT-02: Flat / zero-position / unchanged cash case — equity stays flat at starting cash."""
    dates = _make_dates("2025-01-01", 10)
    opens = [100.0 + i * 5 for i in range(10)]
    closes = [102.0 + i * 5 for i in range(10)]

    prices = _write_csv(
        tmp_path / "prices.csv",
        ["date", "ticker", "open", "high", "low", "close", "volume"],
        _price_rows(dates, "AAA", opens, closes),
    )
    weights = _write_csv(tmp_path / "weights.csv", ["date", "ticker", "weight"], [])
    out = tmp_path / "out.csv"

    assert main(["--prices", str(prices), "--weights", str(weights), "--cash", "50000", "--cost", "0.001", "--out", str(out)]) == 0
    rows = _read_out(out)
    assert list(rows[0].keys()) == ["date", "equity"]
    assert len(rows) == 10
    for r in rows:
        assert float(r["equity"]) == 50000.0


def test_bt03_round_trip_fees_both_sides(tmp_path: Path):
    """BT-03: Round-trip buy+sell with fees — cost charged on both sides."""
    dates = _make_dates("2025-01-01", 5)
    opens = [100.0] * 5
    closes = [100.0] * 5

    prices = _write_csv(
        tmp_path / "prices.csv",
        ["date", "ticker", "open", "high", "low", "close", "volume"],
        _price_rows(dates, "AAA", opens, closes),
    )
    weights = _write_csv(
        tmp_path / "weights.csv",
        ["date", "ticker", "weight"],
        [
            [dates[0], "AAA", 1.0],
            [dates[2], "AAA", 0.0],
        ],
    )
    result = run_backtest(prices, weights, starting_cash=1000.0, cost=0.01)

    qty = 1000.0 / 100.0
    assert abs(qty - 10.0) < 1e-9
    buy_fee = 1000.0 * 0.01
    sell_fee = 1000.0 * 0.01
    expected_final = 1000.0 - buy_fee - sell_fee
    assert len(result.trades) == 2
    assert abs(result.trades[0].fee - buy_fee) < 1e-9
    assert abs(result.trades[1].fee - sell_fee) < 1e-9
    assert abs(result.equity_rows[-1].equity - expected_final) < 1e-9
    assert abs(result.metrics["total_fees"] - (buy_fee + sell_fee)) < 1e-9


def test_bt04_gap_open_5_pct_no_close_fill(tmp_path: Path):
    """BT-04: Every open gaps 5% away from previous close — must fill at next open, not signal close."""
    dates = _make_dates("2025-01-01", 6)
    closes = [100.0, 100.0, 100.0, 100.0, 100.0, 100.0]
    opens = [100.0, 105.0, 105.0, 105.0, 105.0, 105.0]

    prices = _write_csv(
        tmp_path / "prices.csv",
        ["date", "ticker", "open", "high", "low", "close", "volume"],
        _price_rows(dates, "AAA", opens, closes),
    )
    weights = _write_csv(tmp_path / "weights.csv", ["date", "ticker", "weight"], [[dates[0], "AAA", 0.5]])
    result = run_backtest(prices, weights, starting_cash=10000.0, cost=0.001)

    assert len(result.trades) == 1
    fill = result.trades[0]
    assert fill.date == dates[1]
    assert abs(fill.price - 105.0) < 1e-9
    # Because we bought at 105 and closed at 100, day 1 equity must drop below 10000
    assert result.equity_rows[1].equity < 10000.0


def test_bt05_signal_day_return_trap(tmp_path: Path):
    """BT-05: Signal day return trap — must NOT earn the signal day's own return."""
    dates = _make_dates("2025-01-01", 5)
    opens = [100.0, 120.0, 120.0, 120.0, 120.0]
    closes = [120.0, 120.0, 120.0, 120.0, 120.0]

    prices = _write_csv(
        tmp_path / "prices.csv",
        ["date", "ticker", "open", "high", "low", "close", "volume"],
        _price_rows(dates, "AAA", opens, closes),
    )
    weights = _write_csv(tmp_path / "weights.csv", ["date", "ticker", "weight"], [[dates[0], "AAA", 1.0]])
    result = run_backtest(prices, weights, starting_cash=10000.0, cost=0.001)

    # Signal day (day 0) must still be pure cash, untouched by day 0's +20% jump
    assert result.equity_rows[0].equity == 10000.0
    assert result.equity_rows[0].holdings_value == 0.0
    assert result.trades[0].date == dates[1]
    assert result.trades[0].price == 120.0
    # Final equity must be slightly less than 10000 (fees only), never 12000
    assert result.equity_rows[-1].equity < 10000.0


def test_bt06_end_of_series_signal_r8(tmp_path: Path):
    """BT-06 (R8): End-of-series signal has no next open and must NOT fill."""
    dates = _make_dates("2025-01-01", 5)
    prices = _write_csv(
        tmp_path / "prices.csv",
        ["date", "ticker", "open", "high", "low", "close", "volume"],
        _price_rows(dates, "AAA", [100.0] * 5, [100.0] * 5),
    )
    weights = _write_csv(tmp_path / "weights.csv", ["date", "ticker", "weight"], [[dates[-1], "AAA", 1.0]])
    result = run_backtest(prices, weights, starting_cash=10000.0, cost=0.001)

    assert len(result.trades) == 0
    assert result.metrics["total_fees"] == 0.0
    assert result.equity_rows[-1].equity == 10000.0


def test_bt07_between_rebalance_dates_no_daily_trading_r3(tmp_path: Path):
    """BT-07 (R3): Drift between rebalance dates — no daily trading."""
    dates = _make_dates("2025-01-01", 10)
    rows = _price_rows(dates, "AAA", [100.0 * (1.05 ** i) for i in range(10)], [100.0 * (1.05 ** i) for i in range(10)])
    rows += _price_rows(dates, "BBB", [100.0] * 10, [100.0] * 10)

    prices = _write_csv(tmp_path / "prices.csv", ["date", "ticker", "open", "high", "low", "close", "volume"], rows)
    weights = _write_csv(
        tmp_path / "weights.csv",
        ["date", "ticker", "weight"],
        [[dates[0], "AAA", 0.5], [dates[0], "BBB", 0.5]],
    )
    result = run_backtest(prices, weights, starting_cash=10000.0, cost=0.001)

    # Only the initial 2 buys on day 1; zero trades days 2..9 despite massive drift
    assert len(result.trades) == 2
    assert {t.date for t in result.trades} == {dates[1]}


def test_bt08_removed_stock_must_be_sold_r2(tmp_path: Path):
    """BT-08 (R2): Stock removed from target weights must be sold, not kept."""
    dates = _make_dates("2025-01-01", 6)
    rows = _price_rows(dates, "AAA", [100.0] * 6, [100.0] * 6)
    rows += _price_rows(dates, "BBB", [100.0] * 6, [100.0] * 6)

    prices = _write_csv(tmp_path / "prices.csv", ["date", "ticker", "open", "high", "low", "close", "volume"], rows)
    weights = _write_csv(
        tmp_path / "weights.csv",
        ["date", "ticker", "weight"],
        [
            [dates[0], "AAA", 0.5],
            [dates[0], "BBB", 0.5],
            # BBB omitted on dates[2] -> must be sold at dates[3] open
            [dates[2], "AAA", 0.5],
        ],
    )
    result = run_backtest(prices, weights, starting_cash=10000.0, cost=0.001)

    bbb_trades = [t for t in result.trades if t.ticker == "BBB"]
    assert len(bbb_trades) == 2
    assert bbb_trades[0].shares > 0
    assert bbb_trades[1].shares == -bbb_trades[0].shares
    assert bbb_trades[1].date == dates[3]


def test_bt09_missing_halted_day_skipped_and_last_close_mark_r7(tmp_path: Path):
    """BT-09 (R7): Missing/halted day — trade skipped and position marked to last close."""
    dates = _make_dates("2025-01-01", 5)
    # AAA missing on dates[2] (halted); BBB trades all days
    aaa_rows = _price_rows([dates[0], dates[1], dates[3], dates[4]], "AAA", [100.0, 100.0, 100.0, 100.0], [100.0, 105.0, 100.0, 100.0])
    bbb_rows = _price_rows(dates, "BBB", [100.0] * 5, [100.0] * 5)

    prices = _write_csv(
        tmp_path / "prices.csv",
        ["date", "ticker", "open", "high", "low", "close", "volume"],
        aaa_rows + bbb_rows,
    )
    weights = _write_csv(
        tmp_path / "weights.csv",
        ["date", "ticker", "weight"],
        [
            [dates[0], "AAA", 0.5],
            [dates[1], "AAA", 0.0],  # tries to sell on dates[2] open when AAA is halted
        ],
    )
    result = run_backtest(prices, weights, starting_cash=10000.0, cost=0.0)

    # Buy on dates[1] succeeds (50 shares @ 100)
    assert len(result.trades) == 1
    assert result.trades[0].date == dates[1]
    assert result.trades[0].shares == 50

    # Sell on dates[2] skipped because AAA halted; marked at last close (105.0)
    expected_holdings_d2 = 50 * 105.0
    assert abs(result.equity_rows[2].holdings_value - expected_holdings_d2) < 1e-9
    assert abs(result.equity_rows[2].equity - (5000.0 + expected_holdings_d2)) < 1e-9


def test_bt10_rebalance_after_price_drift(tmp_path: Path):
    """BT-10: Rebalance after price drift — trade sizes adjust when drift moves weights."""
    dates = _make_dates("2025-01-01", 6)
    # AAA doubles by day 2; BBB stays at 100
    aaa_rows = _price_rows(dates, "AAA", [100.0, 100.0, 200.0, 200.0, 200.0, 200.0], [100.0, 200.0, 200.0, 200.0, 200.0, 200.0])
    bbb_rows = _price_rows(dates, "BBB", [100.0] * 6, [100.0] * 6)

    prices = _write_csv(
        tmp_path / "prices.csv",
        ["date", "ticker", "open", "high", "low", "close", "volume"],
        aaa_rows + bbb_rows,
    )
    weights = _write_csv(
        tmp_path / "weights.csv",
        ["date", "ticker", "weight"],
        [
            [dates[0], "AAA", 0.5],
            [dates[0], "BBB", 0.5],
            [dates[2], "AAA", 0.5],
            [dates[2], "BBB", 0.5],
        ],
    )
    result = run_backtest(prices, weights, starting_cash=10000.0, cost=0.0)

    # Initial buy on day 1: 50 AAA @ 100, 50 BBB @ 100
    # Day 3 open equity = 50*200 + 50*100 = 15000 -> target 7500 each -> 37.5 AAA, 75 BBB
    rebal = [t for t in result.trades if t.date == dates[3]]
    rebal_map = {t.ticker: t.shares for t in rebal}
    assert abs(rebal_map["AAA"] - (-12.5)) < 1e-9
    assert abs(rebal_map["BBB"] - 25.0) < 1e-9


def test_bt11_partial_weight_and_rounding_residual_cash(tmp_path: Path):
    """BT-11: Partial weights — residual cash kept and not invested."""
    dates = _make_dates("2025-01-01", 4)
    prices = _write_csv(
        tmp_path / "prices.csv",
        ["date", "ticker", "open", "high", "low", "close", "volume"],
        _price_rows(dates, "AAA", [300.0] * 4, [300.0] * 4),
    )
    weights = _write_csv(tmp_path / "weights.csv", ["date", "ticker", "weight"], [[dates[0], "AAA", 0.5]])
    result = run_backtest(prices, weights, starting_cash=2000.0, cost=0.0)

    # Target = 1000, price = 300 -> 1000/300 fractional shares (1000 spent, 1000 cash kept)
    assert len(result.trades) == 1
    assert abs(result.trades[0].shares - (1000.0 / 300.0)) < 1e-9
    assert abs(result.equity_rows[-1].cash - 1000.0) < 1e-9
    assert abs(result.equity_rows[-1].equity - 2000.0) < 1e-9


def test_bt12_next_available_trading_day_gap_r9(tmp_path: Path):
    """BT-12 (R9): Signal before holiday/gap executes at next available trading open."""
    dates = ["2025-01-02", "2025-01-03", "2025-01-08", "2025-01-09"]
    prices = _write_csv(
        tmp_path / "prices.csv",
        ["date", "ticker", "open", "high", "low", "close", "volume"],
        _price_rows(dates, "AAA", [100.0, 100.0, 110.0, 110.0], [100.0, 100.0, 110.0, 110.0]),
    )
    # Signal falls on weekend/holiday 2025-01-05 between 2025-01-03 and 2025-01-08
    weights = _write_csv(tmp_path / "weights.csv", ["date", "ticker", "weight"], [["2025-01-05", "AAA", 1.0]])
    result = run_backtest(prices, weights, starting_cash=10000.0, cost=0.0)

    assert len(result.trades) == 1
    assert result.trades[0].date == "2025-01-08"
    assert result.trades[0].price == 110.0


def test_bt13_unsorted_input_csv_rows_r11(tmp_path: Path):
    """BT-13 (R11): Unsorted input CSV rows produce byte-identical output to sorted input."""
    dates = _make_dates("2025-01-01", 10)
    p_rows = _price_rows(dates, "AAA", [100.0 + i for i in range(10)], [101.0 + i for i in range(10)])
    p_rows += _price_rows(dates, "BBB", [50.0 + i * 0.5 for i in range(10)], [50.5 + i * 0.5 for i in range(10)])
    w_rows = [[dates[0], "AAA", 0.5], [dates[0], "BBB", 0.5], [dates[5], "AAA", 0.8], [dates[5], "BBB", 0.2]]

    p_sorted = _write_csv(tmp_path / "p_sorted.csv", ["date", "ticker", "open", "high", "low", "close", "volume"], p_rows)
    w_sorted = _write_csv(tmp_path / "w_sorted.csv", ["date", "ticker", "weight"], w_rows)

    rng = random.Random(123)
    p_shuf_rows = p_rows[:]
    w_shuf_rows = w_rows[:]
    rng.shuffle(p_shuf_rows)
    rng.shuffle(w_shuf_rows)

    p_shuf = _write_csv(tmp_path / "p_shuf.csv", ["date", "ticker", "open", "high", "low", "close", "volume"], p_shuf_rows)
    w_shuf = _write_csv(tmp_path / "w_shuf.csv", ["date", "ticker", "weight"], w_shuf_rows)

    out_sorted = tmp_path / "out_sorted.csv"
    out_shuf = tmp_path / "out_shuf.csv"

    assert main(["--prices", str(p_sorted), "--weights", str(w_sorted), "--cash", "10000", "--cost", "0.001", "--out", str(out_sorted)]) == 0
    assert main(["--prices", str(p_shuf), "--weights", str(w_shuf), "--cash", "10000", "--cost", "0.001", "--out", str(out_shuf)]) == 0
    assert out_sorted.read_bytes() == out_shuf.read_bytes()


def test_bt14_late_listing_no_trade_before_exists(tmp_path: Path):
    """BT-14: Stock listed mid-period — no trade before it exists."""
    dates = _make_dates("2025-01-01", 8)
    aaa_rows = _price_rows(dates, "AAA", [100.0] * 8, [100.0] * 8)
    # LATE only starts trading on dates[4]
    late_rows = _price_rows(dates[4:], "LATE", [50.0] * 4, [50.0] * 4)

    prices = _write_csv(
        tmp_path / "prices.csv",
        ["date", "ticker", "open", "high", "low", "close", "volume"],
        aaa_rows + late_rows,
    )
    weights = _write_csv(
        tmp_path / "weights.csv",
        ["date", "ticker", "weight"],
        [
            [dates[0], "AAA", 0.5],
            [dates[0], "LATE", 0.5],
            [dates[4], "AAA", 0.5],
            [dates[4], "LATE", 0.5],
        ],
    )
    result = run_backtest(prices, weights, starting_cash=10000.0, cost=0.0)

    late_trades = [t for t in result.trades if t.ticker == "LATE"]
    assert len(late_trades) == 1
    assert late_trades[0].date == dates[5]


def test_bt15a_cost_flag_zero(tmp_path: Path):
    """BT-15a: Cost flag variant A (--cost 0.0) — fee must be 0, not hard-coded 0.001."""
    dates = _make_dates("2025-01-01", 5)
    prices = _write_csv(
        tmp_path / "prices.csv",
        ["date", "ticker", "open", "high", "low", "close", "volume"],
        _price_rows(dates, "AAA", [100.0] * 5, [100.0] * 5),
    )
    weights = _write_csv(tmp_path / "weights.csv", ["date", "ticker", "weight"], [[dates[0], "AAA", 1.0], [dates[2], "AAA", 0.0]])
    result = run_backtest(prices, weights, starting_cash=10000.0, cost=0.0)

    assert result.metrics["total_fees"] == 0.0
    assert result.equity_rows[-1].equity == 10000.0


def test_bt15b_cost_flag_high(tmp_path: Path):
    """BT-15b: Cost flag variant B (--cost 0.005) — cost read from flag, not hard-coded."""
    dates = _make_dates("2025-01-01", 5)
    prices = _write_csv(
        tmp_path / "prices.csv",
        ["date", "ticker", "open", "high", "low", "close", "volume"],
        _price_rows(dates, "AAA", [100.0] * 5, [100.0] * 5),
    )
    weights = _write_csv(tmp_path / "weights.csv", ["date", "ticker", "weight"], [[dates[0], "AAA", 1.0], [dates[2], "AAA", 0.0]])
    result = run_backtest(prices, weights, starting_cash=10000.0, cost=0.005)

    qty = 10000.0 / 100.0
    expected_fees = 2.0 * qty * 100.0 * 0.005
    assert abs(result.metrics["total_fees"] - expected_fees) < 1e-9
    assert abs(result.equity_rows[-1].equity - (10000.0 - expected_fees)) < 1e-9


def test_bt16_stress_test_performance_and_combined_rules(tmp_path: Path):
    """BT-16: Full combined stress test — 50 stocks x 1250 days (62,500 rows) must finish well under 60s."""
    rng = random.Random(2025)
    dates = _make_dates("2021-01-01", 1250)
    tickers = [f"STK{i:02d}" for i in range(50)]

    p_rows = []
    for t_idx, tkr in enumerate(tickers):
        price = 100.0 + t_idx * 5.0
        start_day = 0 if t_idx < 45 else 200  # late listings
        for d_idx in range(start_day, len(dates)):
            if t_idx == 10 and d_idx == 500:
                continue  # simulated halt day
            o = price * (1.0 + rng.uniform(-0.01, 0.01))
            c = o * (1.0 + rng.uniform(-0.02, 0.02))
            p_rows.append([dates[d_idx], tkr, f"{o:.4f}", f"{max(o, c):.4f}", f"{min(o, c):.4f}", f"{c:.4f}", 100000])
            price = c

    w_rows = []
    for d_idx in range(0, len(dates), 21):
        chosen = rng.sample(tickers, 10)
        for tkr in chosen:
            w_rows.append([dates[d_idx], tkr, 0.09])

    prices = _write_csv(tmp_path / "stress_prices.csv", ["date", "ticker", "open", "high", "low", "close", "volume"], p_rows)
    weights = _write_csv(tmp_path / "stress_weights.csv", ["date", "ticker", "weight"], w_rows)
    out = tmp_path / "stress_out.csv"

    t0 = time.perf_counter()
    proc = subprocess.run(
        [
            sys.executable,
            str(BACKTESTER_SCRIPT),
            "--prices",
            str(prices),
            "--weights",
            str(weights),
            "--cash",
            "1000000",
            "--cost",
            "0.001",
            "--out",
            str(out),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    elapsed = time.perf_counter() - t0
    assert proc.returncode == 0
    assert elapsed < 60.0, f"BT-16 took too long: {elapsed:.2f}s"

    rows = _read_out(out)
    assert list(rows[0].keys()) == ["date", "equity"]
    assert len(rows) == 1250
    for r in rows:
        assert math.isfinite(float(r["equity"]))


def test_bt17_utf8_bom_and_crlf(tmp_path: Path):
    """BT-17: BT-01 saved as Excel CSV UTF-8 with BOM and Windows CRLF line endings."""
    dates = _make_dates("2025-01-01", 20)
    opens = [100.0 + i for i in range(20)]
    closes = [101.0 + i for i in range(20)]
    rows = _price_rows(dates, "AAA", opens, closes)

    p_lf = _write_csv(tmp_path / "p_lf.csv", ["date", "ticker", "open", "high", "low", "close", "volume"], rows, encoding="utf-8", lineterminator="\n")
    w_lf = _write_csv(tmp_path / "w_lf.csv", ["date", "ticker", "weight"], [[dates[0], "AAA", 1.0]], encoding="utf-8", lineterminator="\n")

    p_bom = _write_csv(tmp_path / "p_bom.csv", ["date", "ticker", "open", "high", "low", "close", "volume"], rows, encoding="utf-8-sig", lineterminator="\r\n")
    w_bom = _write_csv(tmp_path / "w_bom.csv", ["date", "ticker", "weight"], [[dates[0], "AAA", 1.0]], encoding="utf-8-sig", lineterminator="\r\n")

    out_lf = tmp_path / "out_lf.csv"
    out_bom = tmp_path / "out_bom.csv"

    assert main(["--prices", str(p_lf), "--weights", str(w_lf), "--cash", "10000", "--cost", "0.001", "--out", str(out_lf)]) == 0
    assert main(["--prices", str(p_bom), "--weights", str(w_bom), "--cash", "10000", "--cost", "0.001", "--out", str(out_bom)]) == 0
    assert out_lf.read_bytes() == out_bom.read_bytes()


def test_bt18_repeated_identical_target_no_trades_r6(tmp_path: Path):
    """BT-18 (R6): Repeated identical target / rebalance — no trades and no cost the second time."""
    dates = _make_dates("2025-01-01", 6)
    rows = _price_rows(dates, "AAA", [100.0] * 6, [100.0] * 6)
    rows += _price_rows(dates, "BBB", [100.0] * 6, [100.0] * 6)

    prices = _write_csv(tmp_path / "prices.csv", ["date", "ticker", "open", "high", "low", "close", "volume"], rows)
    weights = _write_csv(
        tmp_path / "weights.csv",
        ["date", "ticker", "weight"],
        [
            [dates[0], "AAA", 0.405],
            [dates[0], "BBB", 0.405],
            [dates[1], "AAA", 0.405],
            [dates[1], "BBB", 0.405],
            [dates[2], "AAA", 0.405],
            [dates[2], "BBB", 0.405],
        ],
    )
    result = run_backtest(prices, weights, starting_cash=10000.0, cost=0.001)

    # On day 0: 40 AAA + 40 BBB = 8000, fees = 8.00, equity = 9992.00
    # Repeated identical target on day 1 close: floor(9992*0.4/100) = 39 unless unchanged target is skipped;
    # use 0.405 so fee drift stays strictly inside the same integer share bucket (40 shares).

    # Only the initial 2 buys on dates[1]; zero trades and zero fees on repeated targets
    assert len(result.trades) == 2
    assert {t.date for t in result.trades} == {dates[1]}
    assert all(r.fees == 0.0 for r in result.equity_rows[2:])


def test_metrics_computation(tmp_path: Path):
    """Verify Sharpe, Max Drawdown, Turnover, and Total Return metrics are computed correctly."""
    dates = _make_dates("2025-01-01", 5)
    opens = [100.0, 100.0, 100.0, 100.0, 100.0]
    closes = [100.0, 110.0, 99.0, 108.9, 108.9]
    prices = _write_csv(
        tmp_path / "prices.csv",
        ["date", "ticker", "open", "high", "low", "close", "volume"],
        _price_rows(dates, "AAA", opens, closes),
    )
    weights = _write_csv(tmp_path / "weights.csv", ["date", "ticker", "weight"], [[dates[0], "AAA", 1.0]])
    result = run_backtest(prices, weights, starting_cash=1000.0, cost=0.0)

    assert result.metrics["max_drawdown"] < -0.09
    assert result.metrics["turnover"] > 0.99
    assert abs(result.metrics["total_return"] - 0.089) < 1e-9
    assert math.isfinite(result.metrics["sharpe"])
    assert compute_metrics([], 1000.0, 0.0, 0)["sharpe"] == 0.0


def test_w2guide01_target_weight_and_exact_base_replay(tmp_path: Path):
    """Accepts target_weight column and rebalances fractional positions across multi-stock days."""
    prices = _write_csv(
        tmp_path / "prices.csv",
        ["date", "ticker", "open", "high", "low", "close", "volume"],
        [
            ["2026-01-05", "A", 98, 101, 97, 100, 1200],
            ["2026-01-05", "B", 51, 52, 49, 50, 900],
            ["2026-01-06", "A", 102, 111, 101, 110, 1100],
            ["2026-01-06", "B", 49, 50, 47, 48, 800],
            ["2026-01-07", "A", 108, 109, 99, 100, 1300],
            ["2026-01-07", "B", 50, 53, 49, 52, 1000],
            ["2026-01-08", "A", 99, 100, 94, 95, 1300],
            ["2026-01-08", "B", 54, 56, 53, 55, 1100],
            ["2026-01-09", "A", 96, 106, 95, 105, 1050],
            ["2026-01-09", "B", 53, 54, 49, 50, 1150],
            ["2026-01-12", "A", 104, 114, 103, 112, 1800],
            ["2026-01-12", "B", 51, 52, 44, 45, 850],
        ],
    )
    weights = _write_csv(
        tmp_path / "weights.csv",
        ["date", "ticker", "target_weight"],
        [
            ["2026-01-05", "A", 0.4],
            ["2026-01-05", "B", 0.3],
            ["2026-01-06", "A", 0],
            ["2026-01-06", "B", 0.6],
            ["2026-01-08", "A", 0],
            ["2026-01-08", "B", 0],
            ["2026-01-12", "A", 0.5],
            ["2026-01-12", "B", 0],
        ],
    )
    result = run_backtest(prices, weights, starting_cash=1000.0, cost=0.001)
    assert len(result.equity_rows) == 6
    assert result.equity_rows[0].cash == 1000.0
    assert result.equity_rows[0].equity == 1000.0
    # Day 2 (2026-01-06): bought 400 A + 300 B = 700 notional, fee 0.70, cash 299.30
    assert abs(result.equity_rows[1].cash - 299.30) < 1e-6
    assert abs(result.equity_rows[1].fees - 0.70) < 1e-6
    # Final day (2026-01-12): all positions liquidated on 2026-01-09; final-day signal unfilled (R8)
    assert abs(result.equity_rows[-1].holdings_value) < 1e-9
    assert abs(result.equity_rows[-1].cash - result.equity_rows[-1].equity) < 1e-9
    assert result.equity_rows[-1].fees == 0.0


def test_halted_liquidation_retries_on_resume(tmp_path: Path):
    """Regression for PR #15 review finding #1: halted sell must not be marked as applied."""
    dates = _make_dates("2025-01-01", 4)
    # AAA trades days 0, 1, 3 (halted on day 2)
    aaa_rows = _price_rows(
        [dates[0], dates[1], dates[3]],
        "AAA",
        [100.0, 100.0, 120.0],
        [100.0, 100.0, 120.0],
    )
    # Keep calendar continuous via BBB
    bbb_rows = _price_rows(dates, "BBB", [100.0] * 4, [100.0] * 4)

    prices = _write_csv(
        tmp_path / "prices.csv",
        ["date", "ticker", "open", "high", "low", "close", "volume"],
        aaa_rows + bbb_rows,
    )
    weights = _write_csv(
        tmp_path / "weights.csv",
        ["date", "ticker", "target_weight"],
        [
            [dates[0], "AAA", 0.5],
            [dates[1], "AAA", 0.0],
            [dates[2], "AAA", 0.0],  # repeated while halted; must execute on resume (day 3)
        ],
    )
    result = run_backtest(prices, weights, starting_cash=1000.0, cost=0.0)

    assert len(result.trades) == 2
    assert (result.trades[0].date, result.trades[0].ticker, result.trades[0].shares) == (dates[1], "AAA", 5.0)
    assert (result.trades[1].date, result.trades[1].ticker, result.trades[1].shares) == (dates[3], "AAA", -5.0)
    assert abs(result.equity_rows[-1].holdings_value) < 1e-9
    assert abs(result.equity_rows[-1].equity - 1100.0) < 1e-9


def test_halted_partial_liquidation_retries_mixed_portfolio(tmp_path: Path):
    """Regression: partial exit skipped during halt must execute when trading resumes."""
    dates = _make_dates("2025-01-01", 5)
    aaa_rows = _price_rows(
        [dates[0], dates[1], dates[3], dates[4]],
        "AAA",
        [100.0, 100.0, 100.0, 100.0],
        [100.0, 100.0, 100.0, 100.0],
    )
    bbb_rows = _price_rows(dates, "BBB", [100.0] * 5, [100.0] * 5)

    prices = _write_csv(
        tmp_path / "prices.csv",
        ["date", "ticker", "open", "high", "low", "close", "volume"],
        aaa_rows + bbb_rows,
    )
    weights = _write_csv(
        tmp_path / "weights.csv",
        ["date", "ticker", "target_weight"],
        [
            [dates[0], "AAA", 0.5],
            [dates[0], "BBB", 0.5],
            [dates[1], "AAA", 0.2],
            [dates[1], "BBB", 0.5],
            [dates[2], "AAA", 0.2],
            [dates[2], "BBB", 0.5],
        ],
    )
    result = run_backtest(prices, weights, starting_cash=1000.0, cost=0.0)

    aaa_sells = [t for t in result.trades if t.ticker == "AAA" and t.shares < 0]
    assert len(aaa_sells) == 1
    assert aaa_sells[0].date == dates[3]
    assert abs(aaa_sells[0].shares - (-3.0)) < 1e-9
