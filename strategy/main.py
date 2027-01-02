"""Causal equal-weight baseline strategy for Singularity automated evaluation.

Accepts exactly ``--data`` and ``--out`` and writes ``date,ticker,weight``.
Computes weights strictly per trading date using only rows observed on that
exact date, making look-ahead leakage impossible by construction.
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path

import pandas as pd


MAX_WEIGHT_PER_STOCK = 0.20
MAX_TOTAL_WEIGHT = 1.00
_SCALE = 10_000_000_000  # 1e10 floor rounding prevents sum > 1.0 from float drift


def compute_weights(prices: pd.DataFrame) -> pd.DataFrame:
    """Compute strictly causal, capped equal weights per date."""
    if not {"date", "ticker"}.issubset(prices.columns):
        raise ValueError("Input prices CSV must contain 'date' and 'ticker' columns")

    if prices.empty:
        return pd.DataFrame(columns=["date", "ticker", "weight"])

    df = prices.copy()
    df["date"] = df["date"].astype(str).str.strip()
    df["ticker"] = df["ticker"].astype(str).str.strip()

    # Keep only rows with non-empty date & ticker
    df = df[(df["date"] != "") & (df["ticker"] != "") & (df["ticker"].str.lower() != "nan")]

    # When close is supplied, require finite strictly positive price on that exact date
    if "close" in df.columns:
        close_num = pd.to_numeric(df["close"], errors="coerce")
        valid_close = close_num.notna() & close_num.map(math.isfinite) & (close_num > 0)
        df = df[valid_close]

    if df.empty:
        return pd.DataFrame(columns=["date", "ticker", "weight"])

    # Deterministic de-duplication per (date, ticker)
    df = df[["date", "ticker"]].drop_duplicates().sort_values(["date", "ticker"], kind="mergesort")

    out_rows: list[tuple[str, str, float]] = []
    for dt, grp in df.groupby("date", sort=True):
        tickers = grp["ticker"].tolist()
        n = len(tickers)
        if n == 0:
            continue
        raw_w = min(MAX_WEIGHT_PER_STOCK, MAX_TOTAL_WEIGHT / n)
        # Floor to 1e-10 so sum(weights) <= 1.00 strictly even for repeating fractions (e.g. 1/3, 1/7)
        w = math.floor(raw_w * _SCALE) / _SCALE
        for tkr in tickers:
            out_rows.append((dt, tkr, w))

    return pd.DataFrame(out_rows, columns=["date", "ticker", "weight"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compute causal baseline portfolio weights.")
    parser.add_argument("--data", required=True, help="Path to input prices CSV")
    parser.add_argument("--out", required=True, help="Path to output weights CSV")
    args = parser.parse_args(argv)

    prices = pd.read_csv(
        args.data,
        dtype={"date": str, "ticker": str},
        keep_default_na=False,
    )
    weights = compute_weights(prices)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    weights.to_csv(out_path, index=False, lineterminator="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
