import csv
from fractions import Fraction

import pytest

from research.week1_actions import HEADER, audit, factor


def test_ratios():
    assert factor("Bonus 1:3") == ("bonus", Fraction(3, 4))
    assert factor("Face Value Split (Sub-Division) - From Rs 5/- Per Share To Rs 2/- Per Share") == ("split", Fraction(2, 5))
    assert factor("Dividend") is None
    with pytest.raises(ValueError):
        factor("Bonus revised")
    with pytest.raises(ValueError):
        factor("Bonus 1:0")


def test_review_and_missing_year_data(tmp_path):
    for year in range(2021, 2026):
        with (tmp_path / f"CA_{year}.csv").open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(HEADER)
            for month in "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split():
                w.writerow(["TEST", "Test", "EQ", "Dividend", "1", f"01-{month}-{year}", "-", "-", "-"])
            if year == 2022:
                w.writerows([["UNOMINDA", "Uno", "EQ", "Bonus 1:1", "2", "07-Jul-2022", "-", "-", "-"]] * 2)
            if year == 2025:
                w.writerow(["NAVA", "Nava", "EQ", "Face Value Split (Sub-Division) - From Rs 2/- Per Share To Re 1/- Per Share", "1", "20-Jan-2025", "-", "-", "-"])
                w.writerow(["HDFCAMC", "HDFC", "EQ", "Bonus 1:1", "5", "26-Nov-2025", "-", "-", "-"])
    summary, events = audit(tmp_path)
    assert summary[1][2] == 1
    assert [e[6] for e in events] == ["alias_hold", "identity_hold", "candidate"]
    assert Fraction("5336.50") * events[-1][4] == Fraction("2668.25")
    path = tmp_path / "CA_2021.csv"
    path.write_text(path.read_text().replace("01-Dec-2021", "02-Nov-2021"))
    with pytest.raises(ValueError, match="Missing months"):
        audit(tmp_path)
