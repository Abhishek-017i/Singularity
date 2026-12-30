"""Reproduce Week 1 checks without editing either input file."""
import csv
from pathlib import Path

import pytest

from backtester.lab1 import run
from backtester.lab1.nse_5day import run as tcs


@pytest.mark.parametrize("lab,final", [(run, "1038.94"), (tcs, "9944.22")])
def test_saved_ledger(lab, final, capsys):
    lab.run_backtest()
    output = capsys.readouterr().out
    assert output == lab.DATA_FILE.with_name("actual.txt").read_text()
    assert output.splitlines()[-1].split()[5] == final
    if lab is run:
        assert output == lab.DATA_FILE.with_name("expected.txt").read_text()


def test_a_no_fees(capsys):
    run.run_backtest(fee_rate=0)
    assert capsys.readouterr().out.splitlines()[-1].split()[5] == "1040.00"


@pytest.mark.parametrize("case,expected", [
    ("B", "999.00"), ("C", "939.04"), ("D", "Bad price on 2026-01-07"),
    ("E", "distinct"), ("extra", "exactly 5"), ("cash", "Insufficient cash"),
])
def test_changed_input(case, expected, tmp_path, capsys):
    with run.DATA_FILE.open(encoding="utf-8-sig") as f:
        header, *rows = csv.reader(f)
    if case == "B":
        for row in rows:
            row[1:] = ["100", "100"]
    elif case == "C":
        rows[-1][1] = "90"
    elif case == "D":
        rows[2][2] = "0"
    elif case == "E":
        rows[2] = rows[1].copy()
    elif case == "extra":
        rows.insert(2, rows[1])
    else:
        rows[1][1] = "1000"
    path = tmp_path / "prices.csv"
    with path.open("w", newline="") as f:
        csv.writer(f).writerows([header, *rows])
    if case in ("B", "C"):
        run.run_backtest(path)
        ledger = capsys.readouterr().out.splitlines()
        assert ledger[-1].split()[5] == expected
        if case == "C":
            assert ledger[:4] == run.DATA_FILE.with_name("expected.txt").read_text().splitlines()[:4]
    else:
        with pytest.raises(ValueError, match=expected):
            run.run_backtest(path)
