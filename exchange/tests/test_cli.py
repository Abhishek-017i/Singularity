import csv
import subprocess
import sys
from pathlib import Path

from exchange.book import run


EXCHANGE = Path(__file__).resolve().parents[1]


def test_default_script_and_explicit_module_paths(tmp_path):
    with (EXCHANGE / "worksheet.csv").open(encoding="utf-8-sig", newline="") as source:
        events = [row["input"] for row in csv.DictReader(source)]
    path = tmp_path / "orders.txt"
    path.write_text("\n".join(events), encoding="utf-8")
    expected = """REST A 102 4
REST B 101 3
REST C 101 5
REST D 99 6
FILL E B 101 3
FILL E C 101 3
CANCEL C 2
FILL F A 102 4
EXPIRE F 2
REST G 99 2
FILL H D 99 6
FILL H G 99 1
REJECT D
OPEN G B 99 1
"""
    for cwd, args in [(tmp_path, [str(EXCHANGE / "book.py")]),
                      (EXCHANGE.parent, ["-m", "exchange.book", str(path)])]:
        process = subprocess.run([sys.executable, *args], cwd=cwd, check=True,
                                 capture_output=True, text=True)
        assert process.stdout == expected
        assert process.stderr == ""


def test_rejection_remainder_and_open_arrival_order(tmp_path, capsys):
    path = tmp_path / "input.txt"
    path.write_text(
        "\nX\nL A B 90 2\nL B S 105 1\nL C B 98 1\n"
        "L D B 105 bad\nL D B 106 3\nX Z\nL D S 1 2\n", encoding="utf-8"
    )
    run(path)
    captured = capsys.readouterr()
    assert captured.err == "line 2: missing order ID\n"
    assert captured.out.splitlines() == [
        "REST A 90 2", "REST B 105 1", "REST C 98 1", "REJECT D",
        "FILL D B 105 1", "REST D 106 2", "REJECT Z", "REJECT D",
        "OPEN A B 90 2", "OPEN C B 98 1", "OPEN D B 106 2",
    ]
