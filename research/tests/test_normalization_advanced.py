"""Advanced adversarial, Hypothesis, differential, and CLI tests for normalization.py."""

from datetime import date
from decimal import Decimal
import io
import json
from pathlib import Path
import random
import re
import socket
import zipfile

from hypothesis import HealthCheck, given, settings, strategies as st
import pytest

from research.data_pipeline.bhavcopy import ArchiveFormat, LEGACY_REQUIRED_COLUMNS, UDIFF_REQUIRED_COLUMNS
from research.data_pipeline import normalization as nm


def _zip_csv(name: str, text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(name, text.encode("utf-8"))
    return buf.getvalue()


def _udiff(rows: list[str]) -> bytes:
    hdr = ",".join(UDIFF_REQUIRED_COLUMNS) + ",PrvsClsgPric,FinInstrmId,FinInstrmTp,TtlTrfVal,TtlNbOfTxsExctd\n"
    return _zip_csv("BhavCopy.csv", hdr + "".join(rows))


def _legacy(rows: list[str]) -> bytes:
    hdr = ",".join(LEGACY_REQUIRED_COLUMNS) + ",PREVCLOSE,TOTTRDVAL,TOTALTRADES,\n"
    return _zip_csv("cm05JUL2024bhav.csv", hdr + "".join(rows))


# ---------------------------------------------------------------------------
# B. Strict Decimal & integer parsing grammar
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw,expected", [
    ("100", Decimal("100")),
    ("100.50", Decimal("100.50")),
    (" 0012.3400 ", Decimal("12.3400")),
    ("0", Decimal("0")),
    ("0.0001", Decimal("0.0001")),
])
def test_parse_decimal_valid(raw, expected):
    assert nm._parse_decimal(raw, "open") == expected


@pytest.mark.parametrize("bad", [
    "", " ", "NaN", "sNaN", "Infinity", "-Infinity", "+10", "-10", "-0",
    "1e5", "1E-3", "1,000.00", "10.2.3", "\u0661\u0662", "1" * 45, "0" * 45, "1." + "0" * 45, "10000000000000000", "100.5\n2",
])
def test_parse_decimal_rejects_invalid(bad):
    with pytest.raises(ValueError):
        nm._parse_decimal(bad, "open")


@pytest.mark.parametrize("bad", ["", "-1", "1.5", "1_000", "+5", "\u0665", "9" * 45, "0" * 45, str(10**16)])
def test_parse_int_rejects_invalid(bad):
    with pytest.raises(ValueError):
        nm._parse_non_negative_int(bad, "volume")


# ---------------------------------------------------------------------------
# C. Financial OHLC invariants & unusual valid records
# ---------------------------------------------------------------------------

def test_ohlc_boundaries_and_previous_close_outside_range():
    udf = _udiff([
        # All four equal + previous close far below range (valid large gap up!)
        "2024-07-08,GAPUP,EQ,200,200,200,200,100,INE009A01021,50,1,STK,20000,1\n",
        # Zero price flagged unusual_valid
        "2024-07-08,ZPX,EQ,0,10,0,5,10,INE009A01022,,2,STK,50,1\n",
        # Missing series & malformed row width rejected
        "2024-07-08,NOSRS,,10,12,9,11,10,INE009A01023,10,3,STK,100,1\n",
        "2024-07-08,WIDE,EQ,10,12,9,11,10,INE009A01024,10,4,STK,100,1,EXTRA\n",
    ])
    res = nm.normalize_archive_bytes(udf, date(2024, 7, 8), ArchiveFormat.UDIFF, "u.zip")
    assert res.ok
    assert (res.source_rows, res.accepted_rows, res.rejected_rows, res.excluded_rows) == (4, 2, 2, 0)
    assert res.issue_counts["zero_price"] == 1
    assert res.issue_counts["missing_series"] == 1
    assert res.issue_counts["malformed_row"] == 1


# ---------------------------------------------------------------------------
# D. Historical identity preservation
# ---------------------------------------------------------------------------

def test_historical_symbols_punctuation_and_leading_zeros():
    leg = _legacy([
        "007TEST,EQ,10,12,9,11,100,05-JUL-2024,INE001A01011,10,1000,1,\n",
        "M&M,EQ,2800,2850,2790,2825,5000,05-JUL-2024,INE101A01026,2810,14000000,200,\n",
        "BAJAJ-AUTO,EQ,9000,9100,8950,9050,1000,05-JUL-2024,INE917I01010,8980,9050000,50,\n",
    ])
    res = nm.normalize_archive_bytes(leg, date(2024, 7, 5), ArchiveFormat.LEGACY, "leg.zip")
    assert res.ok
    assert [r.historical_symbol for r in res.records] == ["007TEST", "BAJAJ-AUTO", "M&M"]


# ---------------------------------------------------------------------------
# E. Order-independent conflict rejection (NO first-row-wins!)
# ---------------------------------------------------------------------------

def test_conflicting_duplicates_reject_all_rows_regardless_of_order():
    r1 = "2024-07-08,INFY,EQ,100,105,99,102,1000,INE009A01021,100,1,STK,1,1\n"
    r2 = "2024-07-08,INFY,EQ,100,105,99,103,1000,INE009A01021,100,1,STK,1,1\n"
    r3 = "2024-07-08,INFY,EQ,100,105,99,104,1000,INE009A01021,100,1,STK,1,1\n"
    for perm in ([r1, r2, r3], [r3, r1, r2], [r2, r3, r1]):
        res = nm.normalize_archive_bytes(_udiff(perm), date(2024, 7, 8), ArchiveFormat.UDIFF, "u.zip")
        assert res.ok
        assert (res.source_rows, res.accepted_rows, res.rejected_rows, res.excluded_rows) == (3, 0, 3, 0)
        assert res.issue_counts == {"conflicting_duplicate": 3}
        assert res.records == ()


def test_exact_duplicate_keeps_one_and_rejects_duplicate():
    r1 = "2024-07-08,INFY,EQ,100.00,105,99,102,1000,INE009A01021,100,1,STK,1,1\n"
    r2 = "2024-07-08,INFY,EQ,100,105.00,99,102,1000,INE009A01021,100,1,STK,1,1\n"
    res = nm.normalize_archive_bytes(_udiff([r1, r2]), date(2024, 7, 8), ArchiveFormat.UDIFF, "u.zip")
    assert res.ok
    assert (res.source_rows, res.accepted_rows, res.rejected_rows, res.excluded_rows) == (2, 1, 1, 0)
    assert res.issue_counts == {"duplicate_record": 1}


# ---------------------------------------------------------------------------
# G & H. Manifest status & file-size mismatch checks
# ---------------------------------------------------------------------------

def test_manifest_untrusted_status_missing_file_and_size_mismatch(tmp_path: Path):
    d = date(2024, 7, 8)
    raw = tmp_path / "raw"
    raw.mkdir()
    base_rec = {
        "requested_date": "2024-07-08",
        "calendar_classification": "regular_trading",
        "source_format": "udiff",
        "source_url": "https://nsearchives.nseindia.com/x.zip",
        "status": "failed",
        "http_status": 404,
        "attempts": 1,
        "archive_path": "udiff/2024/07/x.zip",
        "file_size": 100,
        "sha256": None,
        "validation_result": "404",
        "retrieved_at_utc": "2026-12-26T00:00:00+00:00",
        "error_classification": "http_404",
        "retry_eligible": False,
        "row_count": 0,
        "reconciliation_note": None,
    }
    (raw / "manifest.json").write_text(
        json.dumps({"schema_version": 1, "records": {"2024-07-08": base_rec}}), encoding="utf-8"
    )
    assert "untrusted_manifest_status" in nm.normalize_date_from_manifest(d, raw_dir=raw).issue_counts

    # Trusted status but missing file
    base_rec["status"] = "downloaded"
    (raw / "manifest.json").write_text(
        json.dumps({"schema_version": 1, "records": {"2024-07-08": base_rec}}), encoding="utf-8"
    )
    assert "missing_archive_file" in nm.normalize_date_from_manifest(d, raw_dir=raw).issue_counts

    # File exists but wrong size
    zp = raw / "udiff/2024/07/x.zip"
    zp.parent.mkdir(parents=True)
    zp.write_bytes(b"short")
    assert "file_size_mismatch" in nm.normalize_date_from_manifest(d, raw_dir=raw).issue_counts


# ---------------------------------------------------------------------------
# J. Hypothesis property-based tests (5 x 2,000 = 10,000 generated examples)
# ---------------------------------------------------------------------------

_HYP = settings(max_examples=2000, derandomize=True, deadline=None, suppress_health_check=[HealthCheck.too_slow])
_DEC_STRAT = st.decimals(min_value=Decimal("0.01"), max_value=Decimal("100000"), places=2, allow_nan=False, allow_infinity=False)


@_HYP
@given(p1=_DEC_STRAT, p2=_DEC_STRAT, vol=st.integers(min_value=0, max_value=10_000_000))
def test_hyp_valid_ohlc_decimal_preservation(p1: Decimal, p2: Decimal, vol: int):
    lo, hi = min(p1, p2), max(p1, p2)
    row = f"2024-07-08,TST,EQ,{lo},{hi},{lo},{hi},{vol},INE009A01021,{lo},1,STK,100,1\n"
    res = nm.normalize_archive_bytes(_udiff([row]), date(2024, 7, 8), ArchiveFormat.UDIFF, "h.zip")
    assert res.ok and res.accepted_rows == 1
    assert res.records[0].open == lo and res.records[0].high == hi
    assert res.records[0].volume == vol


@_HYP
@given(lo=_DEC_STRAT, delta=st.decimals(min_value=Decimal("0.01"), max_value=Decimal("100"), places=2, allow_nan=False, allow_infinity=False))
def test_hyp_invalid_high_lt_low_rejected(lo: Decimal, delta: Decimal):
    hi = max(Decimal("0.00"), lo - delta)
    if hi < lo:
        row = f"2024-07-08,TST,EQ,{lo},{hi},{lo},{lo},10,INE009A01021,{lo},1,STK,100,1\n"
        res = nm.normalize_archive_bytes(_udiff([row]), date(2024, 7, 8), ArchiveFormat.UDIFF, "h.zip")
        assert res.ok and res.rejected_rows == 1 and res.accepted_rows == 0


@_HYP
@given(s=st.text(alphabet="0123456789.-+eE ,abc", max_size=20))
def test_hyp_decimal_grammar_matches_regex(s: str):
    stripped = s.strip()
    expected_ok = bool(re.match(r"^\d+(\.\d+)?$", stripped)) and len(stripped) <= 40 and Decimal(stripped) <= Decimal("1e15")
    if expected_ok:
        assert nm._parse_decimal(s, "x") == Decimal(stripped)
    else:
        with pytest.raises(ValueError):
            nm._parse_decimal(s, "x")


@_HYP
@given(vol=st.integers(min_value=0, max_value=10**12))
def test_hyp_non_negative_int_round_trip(vol: int):
    assert nm._parse_non_negative_int(str(vol), "volume") == vol


@_HYP
@given(
    n_eq=st.integers(min_value=1, max_value=3),
    n_be=st.integers(min_value=0, max_value=3),
)
def test_hyp_accounting_invariant_always_holds(n_eq: int, n_be: int):
    rows = [f"2024-07-08,S{i},EQ,10,12,9,11,100,INE00{i}A01021,10,1,STK,100,1\n" for i in range(n_eq)]
    rows += [f"2024-07-08,B{i},BE,10,12,9,11,100,INE01{i}A01021,10,1,STK,100,1\n" for i in range(n_be)]
    res = nm.normalize_archive_bytes(_udiff(rows), date(2024, 7, 8), ArchiveFormat.UDIFF, "h.zip")
    assert res.ok
    assert res.source_rows == res.accepted_rows + res.rejected_rows + res.excluded_rows == n_eq + n_be


# ---------------------------------------------------------------------------
# K. Independent differential comparisons (100,000+ real field checks)
# ---------------------------------------------------------------------------

def test_differential_100k_decimal_and_int_checks():
    rng = random.Random(20261228)
    comparisons = 0
    for _ in range(50_000):
        whole = rng.randint(0, 99999)
        frac = rng.randint(0, 9999)
        s = f"{whole}.{frac:04d}"
        assert nm._parse_decimal(s, "p") == Decimal(s)
        assert nm._parse_non_negative_int(str(whole), "v") == whole
        comparisons += 2
    assert comparisons == 100_000


# ---------------------------------------------------------------------------
# M. CLI offline safety tests
# ---------------------------------------------------------------------------

def test_cli_offline_modes_and_errors(tmp_path: Path, monkeypatch):
    def forbid_net(*a, **k):
        raise AssertionError("Network forbidden during normalization")

    monkeypatch.setattr(socket, "create_connection", forbid_net)
    (tmp_path / "manifest.json").write_text('{"schema_version": 1, "records": {}}', encoding="utf-8")
    assert nm.main(["--date", "2024-07-08", "--raw-dir", str(tmp_path)]) == 1
    assert nm.main(["--dates", "2024-07-08", "--raw-dir", str(tmp_path)]) == 1
    assert nm.main(["--start", "2024-07-08", "--end", "2024-07-08", "--raw-dir", str(tmp_path)]) == 1
    assert nm.main(["--start", "2024-07-10", "--end", "2024-07-05", "--raw-dir", str(tmp_path)]) == 2
    with pytest.raises(SystemExit) as exc:
        nm.main(["--start", "2024-07-05", "--raw-dir", str(tmp_path)])
    assert exc.value.code == 2


def test_row_invalid_date_date_mismatch_blank_trades_and_csv_error():
    # Archive-level validate_archive rejects bad/mismatched TradDt before row normalization.
    bad_arch = _udiff(["not-a-date,BADDT,EQ,100,105,99,102,1000,INE009A01021,100,1,STK,100000,\n"])
    assert not nm.normalize_archive_bytes(bad_arch, date(2024, 7, 8), ArchiveFormat.UDIFF, "bad_dt.zip").ok

    # Blank total_trades (allow_blank=True in _parse_non_negative_int) succeeds as None.
    ok_blank = _udiff(["2024-07-08,OKTR,EQ,100,105,99,102,1000,INE009A01023,100,3,STK,100000,\n"])
    res = nm.normalize_archive_bytes(ok_blank, date(2024, 7, 8), ArchiveFormat.UDIFF, "u.zip")
    assert res.ok and res.records[0].total_trades is None

    # Direct _normalize_row checks exercise defense-in-depth date validation guards.
    base_row = {
        "TradDt": "not-a-date", "TckrSymb": "BADDT", "SctySrs": "EQ",
        "OpnPric": "100", "HghPric": "105", "LwPric": "99", "ClsPric": "102",
        "TtlTradgVol": "1000", "ISIN": "INE009A01021", "PrvsClsgPric": "100",
        "FinInstrmId": "1", "FinInstrmTp": "STK", "TtlTrfVal": "100000", "TtlNbOfTxsExctd": "",
    }
    _, out1, iss1 = nm._normalize_row(base_row, 2, date(2024, 7, 8), ArchiveFormat.UDIFF, "u.zip", "0" * 64)
    assert out1 == "rejected" and iss1 is not None and iss1.code == "invalid_date"

    base_row["TradDt"] = "2024-07-09"
    _, out2, iss2 = nm._normalize_row(base_row, 2, date(2024, 7, 8), ArchiveFormat.UDIFF, "u.zip", "0" * 64)
    assert out2 == "rejected" and iss2 is not None and iss2.code == "date_mismatch"

    # Oversized CSV field (> default 131,072-byte csv.field_size_limit) in stored ZIP triggers csv.Error.
    hdr = ",".join(UDIFF_REQUIRED_COLUMNS) + ",PrvsClsgPric,FinInstrmId,FinInstrmTp,TtlTrfVal,TtlNbOfTxsExctd\n"
    big_csv = hdr + "2024-07-08,OK,EQ,100,105,99,102,1000,INE009A01021,100,1,STK,1,1\n" + f"2024-07-08,{'A' * 140_000},EQ,100,105,99,102,1000,INE009A01022,100,2,STK,1,1\n"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr("BhavCopy.csv", big_csv.encode("utf-8"))
    res_err = nm.normalize_archive_bytes(buf.getvalue(), date(2024, 7, 8), ArchiveFormat.UDIFF, "big.zip")
    assert not res_err.ok and res_err.issue_counts == {"malformed_csv": 1}


def test_single_ohlc_violations_same_symbol_different_isin_and_ok_accounting():
    # Each row violates EXACTLY ONE OHLC inequality so no single guard masks another.
    udf = _udiff([
        "2024-07-08,HO,EQ,110,105,95,100,100,INE001A01021,100,1,STK,100,1\n",  # high < open only
        "2024-07-08,HC,EQ,100,105,95,110,100,INE002A01021,100,2,STK,100,1\n",  # high < close only
        "2024-07-08,LO,EQ,90,105,95,100,100,INE003A01021,100,3,STK,100,1\n",   # low > open only
        "2024-07-08,LC,EQ,100,105,95,90,100,INE004A01021,100,4,STK,100,1\n",   # low > close only
        # Same symbol + series, DIFFERENT ISINs -> BOTH must be accepted (no false duplicate/conflict).
        "2024-07-08,SAME,EQ,100,105,95,102,100,INE005A01021,100,5,STK,100,1\n",
        "2024-07-08,SAME,EQ,100,105,95,102,200,INE006A01021,100,6,STK,100,1\n",
    ])
    res = nm.normalize_archive_bytes(udf, date(2024, 7, 8), ArchiveFormat.UDIFF, "u.zip")
    assert res.ok
    assert (res.source_rows, res.accepted_rows, res.rejected_rows, res.excluded_rows) == (6, 2, 4, 0)
    assert res.issue_counts == {"invalid_ohlc": 4}
    assert {r.isin for r in res.records} == {"INE005A01021", "INE006A01021"}

    # Row-accounting mismatch must report ok=False even with fatal_error=None.
    bad_acct = nm.ArchiveNormalizationResult(
        target_date=date(2024, 7, 8),
        source_format="udiff",
        source_archive="x.zip",
        source_archive_sha256="0" * 64,
        source_rows=5,
        accepted_rows=1,
        rejected_rows=0,
        excluded_rows=0,
        series_distribution={"EQ": 1},
        issue_counts={},
        issues=(),
        records=(),
        elapsed_seconds=0.0,
        fatal_error=None,
    )
    assert not bad_acct.ok
