"""Synthetic unit and look-ahead invariance tests for strategy/main.py."""

from pathlib import Path
import random

import pandas as pd
import pytest

from strategy.main import MAX_TOTAL_WEIGHT, MAX_WEIGHT_PER_STOCK, compute_weights, main


def _assert_weight_invariants(weights: pd.DataFrame, valid_pairs: set[tuple[str, str]]) -> None:
    assert list(weights.columns) == ["date", "ticker", "weight"]
    for _, row in weights.iterrows():
        assert (row["date"], row["ticker"]) in valid_pairs
        assert 0.0 <= row["weight"] <= MAX_WEIGHT_PER_STOCK + 1e-12
    for _, grp in weights.groupby("date"):
        assert grp["weight"].sum() <= MAX_TOTAL_WEIGHT + 1e-12


def test_varying_ticker_counts_and_caps():
    rows = []
    # Day 1: 1 stock -> 0.20 (capped)
    rows.append(("2025-01-01", "AAA", 100.0))
    # Day 2: 3 stocks -> 0.20 each (total 0.60)
    for t in ("AAA", "BBB", "CCC"):
        rows.append(("2025-01-02", t, 50.0))
    # Day 3: 5 stocks -> 0.20 each (total 1.00)
    for t in ("AAA", "BBB", "CCC", "DDD", "EEE"):
        rows.append(("2025-01-03", t, 20.0))
    # Day 4: 7 stocks -> floor(1/7, 1e-10) each (total <= 1.00)
    for t in ("S1", "S2", "S3", "S4", "S5", "S6", "S7"):
        rows.append(("2025-01-04", t, 10.0))
    df = pd.DataFrame(rows, columns=["date", "ticker", "close"])
    w = compute_weights(df)
    _assert_weight_invariants(w, {(d, t) for d, t, _ in rows})
    assert w[w["date"] == "2025-01-01"]["weight"].tolist() == [0.2]
    assert pytest.approx(w[w["date"] == "2025-01-02"]["weight"].sum()) == 0.6
    assert pytest.approx(w[w["date"] == "2025-01-03"]["weight"].sum()) == 1.0
    assert w[w["date"] == "2025-01-04"]["weight"].sum() <= 1.0


def test_missing_invalid_observations_and_duplicates():
    df = pd.DataFrame([
        ("2025-01-01", "SYNTH_A", 100.0),
        ("2025-01-01", "SYNTH_A", 100.0),  # duplicate
        ("2025-01-01", "SYNTH_B", float("nan")),
        ("2025-01-01", "SYNTH_C", 0.0),
        ("2025-01-01", "SYNTH_D", -5.0),
        ("2025-01-01", "SYNTH_E", float("inf")),
        ("2025-01-01", "", 10.0),
    ], columns=["date", "ticker", "close"])
    w = compute_weights(df)
    assert len(w) == 1
    assert w.iloc[0]["ticker"] == "SYNTH_A"
    assert w.iloc[0]["weight"] == 0.2


def test_shuffled_order_determinism_and_no_lookahead(tmp_path: Path):
    base_rows = [
        ("2025-02-01", "ZETA", 10.0),
        ("2025-02-01", "ALFA", 20.0),
        ("2025-02-01", "BETA", 30.0),
        ("2025-02-02", "ALFA", 21.0),
        ("2025-02-02", "GAMA", 40.0),
        ("2025-02-03", "ZETA", 12.0),
        ("2025-02-03", "DELTA", 15.0),
        ("2025-02-03", "EPSI", 16.0),
        ("2025-02-03", "OMGA", 17.0),
        ("2025-02-03", "THET", 18.0),
        ("2025-02-03", "SIGM", 19.0),
    ]
    shuffled = base_rows[:]
    random.Random(42).shuffle(shuffled)

    full_csv = tmp_path / "full.csv"
    shuf_csv = tmp_path / "shuf.csv"
    trunc_csv = tmp_path / "trunc.csv"
    pd.DataFrame(base_rows, columns=["date", "ticker", "close"]).to_csv(full_csv, index=False)
    pd.DataFrame(shuffled, columns=["date", "ticker", "close"]).to_csv(shuf_csv, index=False)
    pd.DataFrame([r for r in base_rows if r[0] <= "2025-02-02"], columns=["date", "ticker", "close"]).to_csv(trunc_csv, index=False)

    w_full = tmp_path / "w_full.csv"
    w_shuf = tmp_path / "w_shuf.csv"
    w_trunc = tmp_path / "w_trunc.csv"
    assert main(["--data", str(full_csv), "--out", str(w_full)]) == 0
    assert main(["--data", str(shuf_csv), "--out", str(w_shuf)]) == 0
    assert main(["--data", str(trunc_csv), "--out", str(w_trunc)]) == 0

    # Shuffled input produces byte-identical output
    assert w_full.read_bytes() == w_shuf.read_bytes()

    # Truncating future dates leaves all earlier weights strictly unchanged
    df_full = pd.read_csv(w_full)
    df_trunc = pd.read_csv(w_trunc)
    pd.testing.assert_frame_equal(
        df_full[df_full["date"] <= "2025-02-02"].reset_index(drop=True),
        df_trunc.reset_index(drop=True),
    )


def test_empty_input_writes_header_only(tmp_path: Path):
    inp = tmp_path / "empty.csv"
    out = tmp_path / "out.csv"
    inp.write_text("date,ticker,close\n", encoding="utf-8")
    assert main(["--data", str(inp), "--out", str(out)]) == 0
    assert out.read_text(encoding="utf-8") == "date,ticker,weight\n"


def test_cli_preserves_literal_na_and_leading_zero_tickers(tmp_path: Path):
    """CLI must preserve NA, NULL, N/A, numeric, leading-zero, and mixed tickers."""
    inp = tmp_path / "literal_tickers.csv"
    out = tmp_path / "weights.csv"
    inp.write_text(
        "date,ticker,close\n"
        "2025-01-01,NA,100.0\n"
        "2025-01-01,NULL,101.0\n"
        "2025-01-01,N/A,102.0\n"
        "2025-01-01,001,103.0\n"
        "2025-01-01,1,104.0\n"
        "2025-01-01,12345,105.0\n"
        "2025-01-01,A01B,106.0\n"
        "2025-01-01,,107.0\n"
        "2025-01-01,MISS_EMPTY,\n"
        "2025-01-01,MISS_ALPHA,abc\n"
        "2025-01-01,MISS_INF,inf\n"
        "2025-01-01,MISS_ZERO,0\n"
        "2025-01-01,MISS_NEG,-5.0\n",
        encoding="utf-8",
    )
    assert main(["--data", str(inp), "--out", str(out)]) == 0

    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "date,ticker,weight"

    # 7 valid distinct tickers -> floor(1/7, 1e-10) = 0.1428571428 each, sorted A-Z
    expected_tickers = ["001", "1", "12345", "A01B", "N/A", "NA", "NULL"]
    expected_w = "0.1428571428"
    expected_lines = ["date,ticker,weight"] + [
        f"2025-01-01,{t},{expected_w}" for t in expected_tickers
    ]
    assert lines == expected_lines


def test_cli_preserves_numeric_only_leading_zero_tickers(tmp_path: Path):
    """All-numeric ticker columns must not lose leading zeros."""
    inp = tmp_path / "numeric_tickers.csv"
    out = tmp_path / "weights.csv"
    inp.write_text(
        "date,ticker,close\n"
        "2025-01-01,001,100.0\n"
        "2025-01-01,002,100.0\n",
        encoding="utf-8",
    )
    assert main(["--data", str(inp), "--out", str(out)]) == 0
    assert out.read_text(encoding="utf-8").splitlines() == [
        "date,ticker,weight",
        "2025-01-01,001,0.2",
        "2025-01-01,002,0.2",
    ]
