import csv
import subprocess
import sys
from pathlib import Path

import pytest

from backtester.lab2.inputs import load_inputs
from backtester.lab2.replay import replay
from backtester.lab2.strategy import decisions, main

LAB = Path(__file__).resolve().parents[1]
DAYS = ("05", "06", "07", "08", "09", "12")
A = [100, 110, 100, 95, 105, 112]
B = [50, 48, 52, 55, 50, 45]


def prices(folder, a=A, b=B, reverse=False):
    path = folder / "two stocks.csv"
    rows = []
    for i, day in enumerate(DAYS[:len(a)]):
        for ticker, opening, close in [
            ("A", [98, 102, 108, 99, 96, 104][i], a[i]),
            ("B", [51, 49, 50, 54, 53, 51][i], b[i]),
        ]:
            rows.append([f"2026-01-{day}", ticker, opening, max(opening, close),
                         min(opening, close), close, 1000])
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["date", "ticker", "open", "high", "low", "close", "volume"])
        writer.writerows(reversed(rows) if reverse else rows)
    return path


@pytest.mark.parametrize("mode", ["hold", "cross"])
def test_command_and_ledger(tmp_path, mode):
    data = prices(tmp_path, reverse=True)
    out = tmp_path / "my weights.csv"
    args = ["--mode", mode] if mode == "cross" else []
    subprocess.run([sys.executable, LAB / "strategy.py", "--data", data,
                    "--out", out, *args], cwd=tmp_path, check=True)
    assert out.read_text() == (LAB / "outputs" / f"{mode}.csv").read_text()
    ledger = list(replay(load_inputs(data, out)))
    expected = LAB / "outputs" / f"{mode}_fee0.001_slip0.000.txt"
    assert ledger == expected.read_text().splitlines()


@pytest.mark.parametrize("mode", ["hold", "cross"])
def test_every_prefix(tmp_path, mode):
    full = list(decisions(load_inputs(prices(tmp_path)), mode))
    for n in range(1, len(A)):
        part = list(decisions(load_inputs(prices(tmp_path, A[:n])), mode))
        assert part == [row for row in full if row[0].day <= int(DAYS[n-1])]


def test_changed_close_preserves_earlier_signals_and_same_open(tmp_path):
    def evaluate(closes):
        p, w = prices(tmp_path, closes), tmp_path / "out.csv"
        main(["--data", str(p), "--out", str(w), "--mode", "cross"])
        return w.read_text().splitlines()[1:], list(replay(load_inputs(p, w)))

    before, ledger = evaluate(A)
    after, changed = evaluate([100, 110, 100, 130, 105, 112])
    cutoff = "2026-01-08"
    assert before != after
    assert [r for r in before if r[:10] < cutoff] == [r for r in after if r[:10] < cutoff]
    first = ledger.index("FILL 2026-01-08 A 4 99.0000 0.3960")
    assert ledger[:first+1] == changed[:first+1]
    assert ledger[first+1] != changed[first+1]


def test_warmup_tie_and_no_rebalance_until_exit(tmp_path):
    data = load_inputs(prices(tmp_path, [1, 2, 3, 4, 1, 1], [0.2, 0.3, 0.1, 0.1, 0.1, 0.1]))
    rows = [(d.day, t, w) for d, t, w in decisions(data, "cross")]
    assert rows == [(7, "A", .4), (7, "B", 0), (9, "A", 0), (9, "B", 0)]


def test_unchanged_cash_strategy_writes_header_only(tmp_path):
    p, w = prices(tmp_path, [10]*6, [20]*6), tmp_path / "out.csv"
    main(["--data", str(p), "--out", str(w), "--mode", "cross"])
    assert w.read_text() == "date,ticker,target_weight\n"
    assert list(replay(load_inputs(p, w)))[-1].endswith("1000.0000 1000.0000")


def test_protect_input_file(tmp_path):
    p = prices(tmp_path)
    original = p.read_bytes()
    with pytest.raises(SystemExit):
        main(["--data", str(p), "--out", str(p)])
    assert p.read_bytes() == original


def test_second_stock_joins_then_both_exit(tmp_path):
    data = load_inputs(prices(tmp_path, [1, 2, 3, 4, 1, 1], [0.2, 0.1, 0.3, 0.1, 0.1, 0.1]))
    rows = [(d.day, t, w) for d, t, w in decisions(data, "cross")]
    assert rows == [(7, "A", .4), (7, "B", 0), (8, "A", .4), (8, "B", .4),
                    (9, "A", 0), (9, "B", 0)]
