"""Offline deterministic tests for research/data_pipeline/normalization.py."""

from datetime import date
from decimal import Decimal
import hashlib
import io
import zipfile

import pytest

from research.data_pipeline.bhavcopy import ArchiveFormat, LEGACY_REQUIRED_COLUMNS, UDIFF_REQUIRED_COLUMNS
from research.data_pipeline.normalization import (
    IssueCategory,
    normalize_archive_bytes,
    normalize_date_from_manifest,
)


def _zip_csv(name: str, text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(name, text.encode("utf-8"))
    return buf.getvalue()


def _legacy(rows: list[str], header: str | None = None) -> bytes:
    hdr = header or (",".join(LEGACY_REQUIRED_COLUMNS) + ",PREVCLOSE,TOTTRDVAL,TOTALTRADES,\n")
    return _zip_csv("cm05JUL2024bhav.csv", hdr + "".join(rows))


def _udiff(rows: list[str], header: str | None = None) -> bytes:
    hdr = header or (",".join(UDIFF_REQUIRED_COLUMNS) + ",PrvsClsgPric,FinInstrmId,FinInstrmTp,TtlTrfVal,TtlNbOfTxsExctd\n")
    return _zip_csv("BhavCopy.csv", hdr + "".join(rows))


def test_equivalent_legacy_and_udiff_records():
    leg = _legacy(["INFY,EQ,1600.25,1620.50,1595.00,1610.75,100000,05-JUL-2024,INE009A01021,1598.10,161000000.00,5000,\n"])
    udf = _udiff(["2024-07-05,INFY,EQ,1600.25,1620.50,1595.00,1610.75,100000,INE009A01021,1598.10,1594,STK,161000000.00,5000\n"])
    r_leg = normalize_archive_bytes(leg, date(2024, 7, 5), ArchiveFormat.LEGACY, "leg.zip")
    r_udf = normalize_archive_bytes(udf, date(2024, 7, 5), ArchiveFormat.UDIFF, "udf.zip")
    assert r_leg.ok and r_udf.ok
    assert r_leg.accepted_rows == r_udf.accepted_rows == 1
    a, b = r_leg.records[0], r_udf.records[0]
    assert (a.date, a.historical_symbol, a.series, a.isin) == (b.date, b.historical_symbol, b.series, b.isin)
    assert (a.open, a.high, a.low, a.close, a.volume, a.previous_close) == (
        b.open, b.high, b.low, b.close, b.volume, b.previous_close
    )
    assert a.open == Decimal("1600.25")  # Exact decimal preserved
    assert b.instrument_id == "1594" and b.instrument_type == "STK"


def test_non_eq_series_and_non_stk_excluded_and_accounted():
    udf = _udiff([
        "2024-07-08,INFY,EQ,100,105,99,102,1000,INE009A01021,100,1,STK,100000,10\n",
        "2024-07-08,TECHNOE,BE,100,105,99,102,500,INE285K01026,100,2,STK,50000,5\n",
        "2024-07-08,BONDX,EQ,100,101,99,100,50,INE000A01011,100,3,BND,5000,1\n",
    ])
    res = normalize_archive_bytes(udf, date(2024, 7, 8), ArchiveFormat.UDIFF, "u.zip")
    assert res.ok
    assert (res.source_rows, res.accepted_rows, res.rejected_rows, res.excluded_rows) == (3, 1, 0, 2)
    codes = [i.code for i in res.issues]
    assert "non_eq_series" in codes and "non_equity_instrument_type" in codes


def test_row_validation_rejects_bad_numeric_ohlc_isin_and_volume():
    udf = _udiff([
        "2024-07-08,BAD1,EQ,NaN,105,99,102,1000,INE009A01021,100,1,STK,1,1\n",
        "2024-07-08,BAD2,EQ,-1,105,99,102,1000,INE009A01021,100,1,STK,1,1\n",
        "2024-07-08,BAD3,EQ,100,90,99,102,1000,INE009A01021,100,1,STK,1,1\n",
        "2024-07-08,BAD4,EQ,100,105,99,102,10.5,INE009A01021,100,1,STK,1,1\n",
        "2024-07-08,BAD5,EQ,100,105,99,102,1000,BADISIN,100,1,STK,1,1\n",
        "2024-07-08,,EQ,100,105,99,102,1000,INE009A01021,100,1,STK,1,1\n",
        "2024-07-08,ZVOL,EQ,100,100,100,100,0,INE009A01021,100,1,STK,0,0\n",
    ])
    res = normalize_archive_bytes(udf, date(2024, 7, 8), ArchiveFormat.UDIFF, "u.zip")
    assert res.ok
    assert (res.source_rows, res.accepted_rows, res.rejected_rows, res.excluded_rows) == (7, 1, 6, 0)
    assert res.records[0].historical_symbol == "ZVOL" and res.records[0].volume == 0
    assert any(i.category is IssueCategory.UNUSUAL_VALID and i.code == "zero_volume" for i in res.issues)


def test_duplicate_and_conflicting_duplicate_records():
    udf = _udiff([
        "2024-07-08,INFY,EQ,100,105,99,102,1000,INE009A01021,100,1,STK,1,1\n",
        "2024-07-08,INFY,EQ,100,105,99,102,1000,INE009A01021,100,1,STK,1,1\n",
        "2024-07-08,INFY,EQ,100,105,99,103,1000,INE009A01021,100,1,STK,1,1\n",
    ])
    res = normalize_archive_bytes(udf, date(2024, 7, 8), ArchiveFormat.UDIFF, "u.zip")
    assert res.ok
    assert (res.source_rows, res.accepted_rows, res.rejected_rows, res.excluded_rows) == (3, 0, 3, 0)
    assert res.issue_counts == {"conflicting_duplicate": 2, "duplicate_record": 1}
    assert res.records == ()


def test_checksum_mismatch_and_invalid_archive_fatal():
    udf = _udiff(["2024-07-08,INFY,EQ,100,105,99,102,1000,INE009A01021,100,1,STK,1,1\n"])
    bad_sha = normalize_archive_bytes(udf, date(2024, 7, 8), ArchiveFormat.UDIFF, "u.zip", expected_sha256="0" * 64)
    assert not bad_sha.ok and bad_sha.fatal_error is not None and "checksum_mismatch" in bad_sha.issue_counts

    bad_zip = normalize_archive_bytes(b"not-a-zip", date(2024, 7, 8), ArchiveFormat.UDIFF, "bad.zip")
    assert not bad_zip.ok and bad_zip.fatal_error is not None


def test_historical_symbol_preserved_and_deterministic_ordering():
    leg = _legacy([
        "ZOMATO,EQ,200,210,195,205,5000,05-JUL-2024,INE758T01015,198,1000000,100,\n",
        "ADANIGAS,EQ,800,820,790,810,2000,05-JUL-2024,INE399L01023,795,1600000,50,\n",
    ])
    res = normalize_archive_bytes(leg, date(2024, 7, 5), ArchiveFormat.LEGACY, "leg.zip")
    assert res.ok
    assert [r.historical_symbol for r in res.records] == ["ADANIGAS", "ZOMATO"]
    assert hashlib.sha256(leg).hexdigest() == res.source_archive_sha256


def test_missing_manifest_entry_returns_fatal(tmp_path):
    (tmp_path / "manifest.json").write_text('{"schema_version": 1, "records": {}}', encoding="utf-8")
    res = normalize_date_from_manifest(date(2024, 7, 8), raw_dir=tmp_path)
    assert not res.ok and "missing_manifest_entry" in res.issue_counts
