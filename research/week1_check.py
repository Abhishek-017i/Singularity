"""Compare one normalized NSE session with 20 local Yahoo daily chart responses."""
import argparse
import csv
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path
import sys

from research.data_pipeline.bhavcopy import resolve_source
from research.data_pipeline.normalization import normalize_archive_bytes

DAY = date(2025, 12, 30)
IST = timezone(timedelta(hours=5, minutes=30))
SYMBOLS = """ADANIPORTS ASIANPAINT BERGEPAINT BHARTIARTL DLF EICHERMOT ETERNAL
GAIL GODREJIND GRASIM HDFCAMC HINDALCO INFY ITC LT MAXHEALTH POLYCAB POWERGRID
SOLARINDS TITAN""".split()
FIELDS = ("open", "high", "low", "close", "volume")


def yahoo_bar(path, ticker, day):
    payload = json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal)
    result, = payload["chart"]["result"]
    meta = result["meta"]
    if meta["symbol"] != ticker + ".NS" or meta["currency"] != "INR" or meta["dataGranularity"] != "1d":
        raise ValueError(f"Unexpected symbol, currency or interval in {path}")
    idx, = [i for i, ts in enumerate(result["timestamp"])
            if datetime.fromtimestamp(ts, IST).date() == day]
    quote, = result["indicators"]["quote"]
    return [Decimal(quote[key][idx]) for key in FIELDS]


def check(folder):
    spec = resolve_source(DAY)
    archive = normalize_archive_bytes((folder / "bhav.zip").read_bytes(), DAY,
                                      spec.source_format, spec.filename)
    if not archive.ok or archive.rejected_rows:
        raise ValueError(f"Bad archive: {archive.fatal_error or archive.issue_counts}")
    with Path(__file__).with_name("config").joinpath("universe.csv").open(encoding="utf-8-sig") as f:
        universe = {r["ticker"]: r["isin"] for r in csv.DictReader(f)}
    for ticker in SYMBOLS:
        row, = [r for r in archive.records if r.historical_symbol == ticker
                and r.series == "EQ" and r.date == DAY and r.isin == universe[ticker]]
        other = yahoo_bar(folder / f"{ticker}.json", ticker, DAY)
        if not (0 < row.low <= min(row.open, row.close) <= max(row.open, row.close)
                <= row.high and row.volume >= 0):
            raise ValueError(f"Invalid bar for {ticker}")
        differences = [abs(getattr(row, k) - v) for k, v in zip(FIELDS, other)]
        yield [DAY, ticker, *differences, "PASS" if max(differences[:4]) < Decimal("0.005")
               and differences[4] == 0 else "FAIL"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    rows = list(check(parser.parse_args().folder))
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["date", "ticker", *["abs_delta_" + k for k in FIELDS], "status"])
    writer.writerows(rows)
    sys.exit(int(any(row[-1] != "PASS" for row in rows)))
