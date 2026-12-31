"""Build a retrospective Week 1 research copy from the frozen team exports."""
import argparse
import csv
from collections import defaultdict
from datetime import date
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from math import prod
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from research.week1_actions import audit
from research.data_pipeline.trading_calendar import TradingCalendar

FIELDS = ("open", "high", "low", "close")
HEADER = ["date", "ticker", *FIELDS, "volume"]
DOCS = Path(__file__).parent / "docs"
EXPECTED = {
    "csv": "0e10d44f7cfa9eb4c67add6c1dc6aa269964d52d25c920bdf1a69521770740eb",
    "parquet": "b1135165b8efd1cc515751da99beb9f0c2b70659d942d43e529a26150858e4a9",
}


def check(condition, context):
    if not condition:
        raise ValueError(context)


def adjust(day, prices, volume, actions):
    multiplier = prod((f for ex, f in actions if day < ex), start=Fraction(1))
    # Round once, ties to even. Preserve the rational factor in the event log.
    values = [Decimal(round(Fraction(x) * multiplier * 10**6)).scaleb(-6) for x in prices]
    return values, round(volume / multiplier), multiplier


def build(folder, out):
    summary, events = audit(folder)
    with (DOCS / "week1_sources.csv").open() as f:
        check([r["sha256"] for r in csv.DictReader(f)] == [r[-1] for r in summary], "Source change")
    files = {k: folder / ("prices_retrospective_raw." + k) for k in EXPECTED}
    for k, path in files.items():
        check(sha256(path.read_bytes()).hexdigest() == EXPECTED[k], path)
    calendar = TradingCalendar.from_json()
    sessions = set(calendar.expected_trading_sessions(date(2021, 1, 1), date(2025, 12, 31)))
    raw = {}
    for r in pq.read_table(files["parquet"]).to_pylist():
        d, t = r["trading_date"], r["universe_ticker"]
        check((d, t) not in raw and d in sessions and r["series"] == "EQ" and
              r["quality_status"] == "raw_valid" and r["identity_policy"] == "retrospective", (d, t))
        o, h, l, c = (r[k] for k in FIELDS)
        check(0 < l <= min(o, c) <= max(o, c) <= h and r["volume"] >= 0, (d, t))
        raw[d, t] = r
    keys = sorted(raw)
    tickers = {t for d, t in keys}
    check({d for d, t in keys} == sessions and len(tickers) == 57, "Coverage")
    with files["csv"].open(newline="") as f:
        reader = csv.reader(f)
        check(next(reader) == HEADER, "CSV schema")
        for (d, t), row in zip(keys, reader, strict=True):
            r = raw[d, t]
            check(row[:2] == [str(d), t] and list(map(Decimal, row[2:])) ==
                  [r[k] for k in (*FIELDS, "volume")], (d, t, "CSV mismatch"))

    actions = defaultdict(list)
    report = [["ticker", "ex_date", "type", "price_factor", "decision", "prior_close",
               "prior_close_on_ex_basis", "ex_close", "raw_return_pct", "adjusted_return_pct"]]
    for t, _, ex, kind, factor, _, status, *_ in events:
        prefix = [t, ex, kind, str(factor)]
        if status == "identity_hold":
            check(t not in tickers, t)
            report.append(prefix + ["excluded_no_rows"] + [""] * 5)
            continue
        prev = raw[calendar.previous_trading_session(ex), t]
        current = raw[ex, t]
        check(prev["historical_isin"] == current["historical_isin"], t)
        if status == "alias_hold":
            check(t == "UNOMINDA" and ex == date(2022, 7, 7) and
                  current["historical_symbol"] == "MINDAIND" and
                  raw[date(2022, 8, 5), t]["historical_symbol"] == t and
                  current["historical_isin"] == raw[date(2022, 8, 5), t]["historical_isin"]
                  == "INE405E01023", t)
        else:
            check(status == "candidate" and current["historical_symbol"] == t, t)
        actions[t].append((ex, factor))
        old, new = prev["close"], current["close"]
        basis = old * factor.numerator / factor.denominator
        report.append(prefix + ["same_isin_alias" if status == "alias_hold" else "applied",
                                old, round(basis, 6), new, round((new/old-1)*100, 4),
                                round((new/basis-1)*100, 4)])
    rows = []
    changed = 0
    for d, t in keys:
        r = raw[d, t]
        values, volume, scale = adjust(d, [r[k] for k in FIELDS], r["volume"], actions.get(t, []))
        changed += scale != 1
        rows.append([d, t, *values, volume])
    out.mkdir(parents=True, exist_ok=True)
    for name, data in [("event_review.csv", report), ("prices_week1.csv", [HEADER, *rows])]:
        with (out / name).open("w", newline="", encoding="utf-8") as f:
            csv.writer(f, lineterminator="\n").writerows(data)
    schema = pa.schema(list(zip(HEADER, [pa.date32(), pa.string(), *[pa.decimal128(20, 6)]*4,
                                          pa.int64()])), metadata={b"scope": b"retrospective Week 1 research, unaudited"})
    table = pa.Table.from_arrays([pa.array(col, type=field.type) for col, field in
                                  zip(zip(*rows), schema)], schema=schema)
    pq.write_table(table, out / "prices_week1.parquet")
    print(len(rows), "rows checked,", changed, "rescaled,", len(actions), "tickers adjusted")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    build(args.folder, args.out)
