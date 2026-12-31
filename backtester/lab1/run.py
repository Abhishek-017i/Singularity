import csv
import math
from pathlib import Path

DATA_FILE = Path(__file__).with_name("lab_prices.csv")

def run_backtest(csv_path: Path = DATA_FILE, *, fee_rate: float = 0.001) -> None:
    cash = 1000.0
    shares = 0
    if not math.isfinite(fee_rate) or fee_rate < 0:
        raise ValueError("Invalid fee rate")

    previous_close = None
    previous_date = None

    with csv_path.open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))

    if len(rows) != 5:
        raise ValueError(f"Expected exactly 5 trading days, got {len(rows)}")

    for day, row in enumerate(rows, start=1):
        date = row["date"]
        if previous_date is not None and date <= previous_date:
            raise ValueError(f"Dates must be distinct and sorted oldest-first (got {date} after {previous_date})")
        previous_date = date

        opening = float(row["open"])
        close = float(row["close"])

        if not (math.isfinite(opening) and opening > 0 and math.isfinite(close) and close > 0):
            raise ValueError(f"Bad price on {date}")

        # Fixed schedule decided before day 1
        trade = 0
        if day == 2:
            trade = 5
        elif day == 5:
            trade = -5

        fee = abs(trade) * opening * fee_rate
        cash -= trade * opening + fee
        if cash < 0:
            raise ValueError(f"Insufficient cash on {date}: {cash:.2f}")
        shares += trade
        equity = cash + shares * close

        returns = "NA NA"
        if previous_close is not None:
            ratio = close / previous_close
            simple_pct = 100.0 * (ratio - 1.0)
            log_pct = 100.0 * math.log(ratio)
            returns = f"{simple_pct:.2f} {log_pct:.2f}"

        print(f"{date} {trade} {shares} {fee:.2f} {cash:.2f} {equity:.2f} {returns}")
        previous_close = close


if __name__ == "__main__":
    run_backtest()
