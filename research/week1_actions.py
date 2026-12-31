"""Offline review of annual NSE equity exports. Never publishes adjusted prices."""
import argparse
import csv
from datetime import date, datetime
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import re

from research.data_pipeline.trading_calendar import TradingCalendar

HEADER = ["SYMBOL", "COMPANY NAME", "SERIES", "PURPOSE", "FACE VALUE", "EX-DATE",
          "RECORD DATE", "BOOK CLOSURE START DATE", "BOOK CLOSURE END DATE"]
CONFIG = Path(__file__).parent / "config"


def factor(purpose):
    bonus = re.fullmatch(r"Bonus (\d+):(\d+)", purpose, re.I)
    split = re.fullmatch(r"Face Value Split \(Sub-Division\) - From Rs (\d+)/- Per Share To R[se] (\d+)/- Per Share", purpose, re.I)
    if bonus or split:
        a, b = map(int, (bonus or split).groups())
        if min(a, b) <= 0 or (split and b >= a):
            raise ValueError(purpose)
        return ("bonus", Fraction(b, a + b)) if bonus else ("split", Fraction(b, a))
    if re.search(r"bonus|split|sub.?division|consolidation", purpose, re.I):
        raise ValueError(f"Review wording: {purpose}")
    return None


def audit(folder):
    config = json.loads((CONFIG / "identity_mappings_2021_2025.json").read_text())
    blocked = {q["universe_ticker"] for q in config["quarantine"]}
    spans = config["mappings"] + [m for q in config["quarantine"] for m in q["mappings"]]
    names = {s["universe_ticker"]: s["universe_ticker"] for s in config["selected"]}
    for m in spans:
        if names.setdefault(m["historical_symbol"], m["universe_ticker"]) != m["universe_ticker"]:
            raise ValueError("Ambiguous symbol")
    sessions = set(TradingCalendar.from_json().expected_trading_sessions(
        date(2021, 1, 1), date(2025, 12, 31)))
    events, summary, keys = [], [], set()
    for year in range(2021, 2026):
        path = folder / f"CA_{year}.csv"
        with path.open(encoding="utf-8-sig", newline="") as f:
            header, *rows = csv.reader(f, strict=True)
        if header != HEADER:
            raise ValueError(path)
        dates, seen = set(), set()
        for line, row in enumerate(rows, 2):
            if len(row) != len(HEADER):
                raise ValueError((path, line))
            day = datetime.strptime(row[5].strip(), "%d-%b-%Y").date()
            if day.year != year:
                raise ValueError((path, line, day))
            dates.add(day)
            if tuple(row) in seen:
                continue
            seen.add(tuple(row))
            symbol, _, series, purpose = (" ".join(x.split()) for x in row[:4])
            if symbol not in names:
                continue
            action = factor(purpose)
            if not action:
                continue
            ticker = names[symbol]
            kind, price = action
            key = (ticker, day)
            if key in keys or series != "EQ" or day not in sessions:
                raise ValueError(f"Conflicting or unexpected event: {key}")
            keys.add(key)
            valid = any(m["historical_symbol"] == symbol and
                        m["valid_from"] <= day.isoformat() <= m["valid_to"] for m in spans)
            status = "identity_hold" if ticker in blocked else "candidate" if valid else "alias_hold"
            events.append([ticker, symbol, day, kind, price, 1 / price, status, path.name, line])
        if len({d.month for d in dates}) != 12:
            raise ValueError(f"Missing months: {path}")
        summary.append([year, len(rows), len(rows)-len(seen), min(dates), max(dates),
                        sha256(path.read_bytes()).hexdigest()])
    return summary, events


def write(folder, out):
    summary, events = audit(folder)
    out.mkdir(parents=True, exist_ok=True)
    for name, header, records in [
        ("week1_sources", "year rows extra_duplicates first_ex_date last_ex_date sha256", summary),
        ("week1_factors", "ticker symbol ex_date action price_factor volume_factor status file csv_row", events)
    ]:
        with (out / (name + ".csv")).open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow(header.split())
            writer.writerows(records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    write(args.folder, args.out)
