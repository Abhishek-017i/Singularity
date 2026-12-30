"""Unit, determinism, LF, and quarantine tests for research/data_pipeline/export.py."""

import csv
from datetime import date
from decimal import Decimal
import io
from pathlib import Path

import pytest

from research.data_pipeline.export import CONTRACT_1_HEADER, export_contract1_csv
from research.data_pipeline.storage import RawPriceStorageRow


def _row(d: date, tkr: str, close: str = "1610.75", vol: int = 1000) -> RawPriceStorageRow:
    return RawPriceStorageRow(
        trading_date=d,
        security_id="SEC_0001",
        universe_ticker=tkr,
        historical_symbol=tkr,
        historical_isin="INE009A01021",
        series="EQ",
        open=Decimal("1600.25"),
        high=Decimal("1620.50"),
        low=Decimal("1595.00"),
        close=Decimal(close),
        volume=vol,
        previous_close=None,
        source_archive="udiff/2024/07/x.zip",
        source_archive_sha256="a" * 64,
        source_row_number=2,
        identity_policy="strict_pit",
        identity_status="resolved",
        quality_status="raw_valid",
        corporate_action_coverage="unknown",
        adjustment_eligibility="ineligible_unknown_coverage",
        research_readiness="not_ready",
    )


def test_contract1_csv_exact_format_lf_and_determinism(tmp_path: Path):
    r1 = _row(date(2024, 7, 8), "INFY", close="0.0001", vol=8_453_266_674)
    r2 = _row(date(2024, 7, 5), "TCS")
    p1 = tmp_path / "a.csv"
    p2 = tmp_path / "b.csv"
    h1, _, n1 = export_contract1_csv([r1, r2], p1)
    h2, _, n2 = export_contract1_csv([r2, r1], p2)
    assert h1 == h2 and n1 == n2 == 2
    raw = p1.read_bytes()
    assert b"\r\n" not in raw
    text = raw.decode("utf-8")
    lines = text.splitlines()
    assert lines[0] == "date,ticker,open,high,low,close,volume"
    assert "e-" not in text.lower() and "e+" not in text.lower()
    parsed = list(csv.DictReader(io.StringIO(text)))
    assert [r["date"] for r in parsed] == ["2024-07-05", "2024-07-08"]
    assert parsed[1]["close"] == "0.0001" and parsed[1]["volume"] == "8453266674"

    # Direct test proving scientific-notation Decimals serialize in plain decimal form
    from research.data_pipeline.export import _format_plain_decimal

    assert _format_plain_decimal(Decimal("1E-7")) == "0.0000001"
    assert _format_plain_decimal(Decimal("1.5E+4")) == "15000"


def test_contract1_csv_rejects_duplicates_and_quarantine(tmp_path: Path):
    r = _row(date(2024, 7, 8), "INFY")
    with pytest.raises(ValueError, match="duplicate"):
        export_contract1_csv([r, r], tmp_path / "d.csv")
    with pytest.raises(ValueError, match="quarantined"):
        export_contract1_csv([_row(date(2024, 7, 8), "AFFLE")], tmp_path / "q.csv")
    emp = tmp_path / "e.csv"
    _, _, n = export_contract1_csv([], emp)
    assert n == 0 and emp.read_text(encoding="utf-8") == CONTRACT_1_HEADER + "\n"

    from research.data_pipeline.export import _format_plain_decimal

    with pytest.raises(ValueError, match="invalid Decimal"):
        _format_plain_decimal(Decimal("Infinity"))
