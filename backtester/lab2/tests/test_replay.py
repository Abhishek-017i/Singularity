"""Exercise the lab command from an unrelated working directory."""
from pathlib import Path
import subprocess
import sys

import pytest

from backtester.lab2.inputs import load_inputs
from backtester.lab2.replay import replay

SCRIPT = Path(__file__).resolve().parents[1] / "replay.py"
PRICES = """date,ticker,open,high,low,close,volume
2026-01-02,A,100,100,100,100,30
2026-01-05,A,100,110,100,110,20
2026-01-06,A,120,121,120,121,5
2026-01-07,A,125,125,120,121,25
2026-01-08,A,128,130,128,130,30
"""
WEIGHTS = """date,ticker,target_weight
2026-01-02,A,0.5
2026-01-05,A,0
2026-01-08,A,1
"""
LEDGER = """DAY 2026-01-02 1000.0000 1000.0000
FILL 2026-01-05 A 5 100.0000 0.5000
DAY 2026-01-05 499.5000 1049.5000
FILL 2026-01-06 A -5 120.0000 0.6000
DAY 2026-01-06 1098.9000 1098.9000
DAY 2026-01-07 1098.9000 1098.9000
DAY 2026-01-08 1098.9000 1098.9000
"""


@pytest.fixture
def files(tmp_path):
    p, w = tmp_path / "market prices.csv", tmp_path / "weights.csv"
    p.write_text(PRICES)
    w.write_text(WEIGHTS)
    return p, w


def run(files, *rates):
    return subprocess.run([sys.executable, SCRIPT, *files, *rates], cwd=files[0].parent,
                          text=True, capture_output=True, timeout=10)


def test_exit_then_idle_and_last_signal(files):
    result = run(files)
    assert result.returncode == 0 and result.stderr == ""
    assert result.stdout == LEDGER
    assert run(files, ".001", "0").stdout == LEDGER


def test_fresh_account_each_run(files):
    data = load_inputs(*files)
    assert list(replay(data)) == list(replay(data)) == LEDGER.splitlines()


def test_explicit_costs(files):
    result = run(files, "0", ".01")
    assert result.returncode == 0
    assert "FILL 2026-01-05 A 5 101.0000 0.0000" in result.stdout
    assert "FILL 2026-01-06 A -5 118.8000 0.0000" in result.stdout
    assert result.stdout.endswith("DAY 2026-01-08 1089.0000 1089.0000\n")


@pytest.mark.parametrize("rates", [(".001",), ("0", "0", "0"), ("0", "nan")])
def test_invalid_rates(files, rates):
    result = run(files, *rates)
    assert result.returncode == 2 and result.stdout == ""
    assert "error:" in result.stderr and "Traceback" not in result.stderr


def test_invalid_last_decision_stops_before_first_fill(files):
    files[1].write_text(WEIGHTS + "2026-01-08,A,0\n")
    result = run(files)
    assert result.returncode == 2 and result.stdout == ""
    assert "2026-01-08 A" in result.stderr and "duplicate" in result.stderr


def test_changed_close_leaves_opening_fill_intact(files):
    files[0].write_text(PRICES.replace("100,110,100,110", "100,140,100,135"))
    lines = run(files).stdout.splitlines()
    assert lines[:2] == LEDGER.splitlines()[:2]
    assert lines[2] == "DAY 2026-01-05 499.5000 1174.5000"
