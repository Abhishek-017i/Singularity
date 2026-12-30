"""Offline deterministic tests for research/data_pipeline/bhavcopy.py."""

from datetime import date, datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import zipfile

import pytest
import requests

from research.data_pipeline.bhavcopy import (
    AcquisitionStatus,
    ArchiveFormat,
    BhavCopyAcquirer,
    LEGACY_REQUIRED_COLUMNS,
    UDIFF_REQUIRED_COLUMNS,
    main as bhavcopy_main,
    resolve_source,
    validate_archive,
)
from research.data_pipeline.trading_calendar import CalendarEntry, SessionType, TradingCalendar


def _make_zip(member_name: str, csv_text: str, encrypted: bool = False) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(member_name, csv_text.encode("utf-8"))
    data = buf.getvalue()
    if encrypted:
        ba = bytearray(data)
        ba[6] |= 0x01
        cd = ba.find(b"PK\x01\x02")
        if cd != -1:
            ba[cd + 8] |= 0x01
        data = bytes(ba)
    return data


def _legacy_csv(dt: str = "05-JUL-2024") -> str:
    header = ",".join(LEGACY_REQUIRED_COLUMNS) + ",\n"
    row = f"INFY,EQ,1600,1620,1595,1610,100000,{dt},INE009A01021,\n"
    return header + row


def _udiff_csv(dt: str = "2024-07-08") -> str:
    header = ",".join(UDIFF_REQUIRED_COLUMNS) + "\n"
    row = f"{dt},INFY,EQ,1600,1620,1595,1610,100000,INE009A01021\n"
    return header + row


class _FakeResp:
    def __init__(self, status_code: int, body: bytes = b"", headers: dict[str, str] | None = None):
        self.status_code = status_code
        self._body = body
        self.headers = headers or {}
        self.closed = False

    def iter_content(self, chunk_size: int = 65536):
        for i in range(0, len(self._body), chunk_size):
            yield self._body[i : i + chunk_size]

    def close(self) -> None:
        self.closed = True


class _FakeSession:
    def __init__(self, queue):
        self._queue = list(queue)
        self.calls: list[str] = []

    def get(self, url, **kwargs):
        self.calls.append(url)
        item = self._queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _make_cal() -> TradingCalendar:
    return TradingCalendar(
        date(2024, 7, 1),
        date(2024, 7, 15),
        [CalendarEntry(date(2024, 7, 10), SessionType.EXCHANGE_HOLIDAY, "Test holiday")],
    )


def _make_acquirer(tmp_path: Path, queue, **kwargs):
    sleeps: list[float] = []
    now = [100.0]

    def clock() -> float:
        now[0] += 0.1
        return now[0]

    acq = BhavCopyAcquirer(
        calendar=_make_cal(),
        raw_dir=tmp_path / "raw",
        session=_FakeSession(queue),
        min_interval=kwargs.pop("min_interval", 2.0),
        clock=clock,
        sleep=sleeps.append,
        jitter=lambda: 0.0,
        now_utc=lambda: datetime(2026, 12, 26, 9, 0, 0, tzinfo=timezone.utc),
        **kwargs,
    )
    return acq, sleeps


def test_source_routing_transition_boundary():
    leg = resolve_source(date(2024, 7, 5))
    assert leg.source_format is ArchiveFormat.LEGACY
    assert leg.url == "https://nsearchives.nseindia.com/content/historical/EQUITIES/2024/JUL/cm05JUL2024bhav.csv.zip"
    udiff = resolve_source(date(2024, 7, 8))
    assert udiff.source_format is ArchiveFormat.UDIFF
    assert udiff.url == "https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_20240708_F_0000.csv.zip"
    with pytest.raises(ValueError):
        resolve_source("2024-07-08")  # type: ignore[arg-type]


def test_archive_validation_legacy_and_udiff_and_errors():
    assert validate_archive(_make_zip("cm05JUL2024bhav.csv", _legacy_csv()), date(2024, 7, 5), ArchiveFormat.LEGACY).ok
    assert validate_archive(_make_zip("BhavCopy.csv", _udiff_csv()), date(2024, 7, 8), ArchiveFormat.UDIFF).ok
    assert validate_archive(b"", date(2024, 7, 8), ArchiveFormat.UDIFF).error_classification == "empty_archive"
    assert validate_archive(b"<html>error</html>", date(2024, 7, 8), ArchiveFormat.UDIFF).error_classification == "invalid_body"
    assert validate_archive(b"NOTZIP", date(2024, 7, 8), ArchiveFormat.UDIFF).error_classification == "invalid_zip"
    assert validate_archive(_make_zip("../evil.csv", _udiff_csv()), date(2024, 7, 8), ArchiveFormat.UDIFF).error_classification == "unsafe_member"
    assert validate_archive(_make_zip("a.csv", _udiff_csv(), encrypted=True), date(2024, 7, 8), ArchiveFormat.UDIFF).error_classification == "encrypted_archive"
    assert validate_archive(_make_zip("a.csv", _udiff_csv("2024-07-09")), date(2024, 7, 8), ArchiveFormat.UDIFF).error_classification == "date_mismatch"
    assert validate_archive(_make_zip("a.csv", "COL1,COL2\n1,2\n"), date(2024, 7, 8), ArchiveFormat.UDIFF).error_classification == "schema_error"
    assert validate_archive(_make_zip("a.csv", ",".join(UDIFF_REQUIRED_COLUMNS) + "\n"), date(2024, 7, 8), ArchiveFormat.UDIFF).error_classification == "empty_csv"


def test_download_cache_hit_and_manifest_recovery(tmp_path: Path):
    payload = _make_zip("BhavCopy_NSE_CM_0_0_0_20240708_F_0000.csv", _udiff_csv())
    acq, _ = _make_acquirer(tmp_path, [_FakeResp(200, payload)])
    s1 = acq.acquire_dates([date(2024, 7, 8)])
    assert s1.ok and s1.counts == {"downloaded": 1}
    assert s1.records[0].sha256 == hashlib.sha256(payload).hexdigest()

    # Second run is a pure cache hit (no HTTP calls queued)
    acq2, _ = _make_acquirer(tmp_path, [])
    s2 = acq2.acquire_dates([date(2024, 7, 8)])
    assert s2.ok and s2.counts == {"cache_hit": 1}

    # Missing manifest entry recovers valid archive
    (tmp_path / "raw" / "manifest.json").unlink()
    acq3, _ = _make_acquirer(tmp_path, [])
    s3 = acq3.acquire_dates([date(2024, 7, 8)])
    assert s3.ok and s3.counts == {"recovered": 1}


def test_corrupt_cache_and_checksum_conflict_not_overwritten(tmp_path: Path):
    payload = _make_zip("BhavCopy_NSE_CM_0_0_0_20240708_F_0000.csv", _udiff_csv())
    acq, _ = _make_acquirer(tmp_path, [_FakeResp(200, payload)])
    acq.acquire_dates([date(2024, 7, 8)])
    dest = tmp_path / "raw" / resolve_source(date(2024, 7, 8)).relative_path
    dest.write_bytes(b"corrupt")
    acq2, _ = _make_acquirer(tmp_path, [])
    s = acq2.acquire_dates([date(2024, 7, 8)])
    assert not s.ok and s.counts == {"corrupt_cache": 1}
    assert dest.read_bytes() == b"corrupt"


def test_retries_retry_after_and_pacing(tmp_path: Path):
    payload = _make_zip("BhavCopy_NSE_CM_0_0_0_20240708_F_0000.csv", _udiff_csv())
    queue = [
        _FakeResp(429, headers={"Retry-After": "3"}),
        requests.exceptions.ReadTimeout("timeout"),
        _FakeResp(200, payload),
    ]
    acq, sleeps = _make_acquirer(tmp_path, queue)
    s = acq.acquire_dates([date(2024, 7, 8)])
    assert s.ok and s.records[0].attempts == 3
    assert 3.0 in sleeps


def test_access_denial_defers_remaining_dates(tmp_path: Path):
    queue = [_FakeResp(403), _FakeResp(403)]
    acq, _ = _make_acquirer(tmp_path, queue, max_access_denials=2)
    s = acq.acquire_dates([date(2024, 7, 3), date(2024, 7, 4), date(2024, 7, 5)])
    assert s.stopped_due_to_access_denial
    assert s.counts == {"failed": 2, "deferred": 1}


def test_404_not_treated_as_holiday_and_unexpected_archive_flagged(tmp_path: Path):
    payload = _make_zip("BhavCopy.csv", _udiff_csv("2024-07-10"))
    acq, _ = _make_acquirer(tmp_path, [_FakeResp(404), _FakeResp(200, payload)])
    s = acq.acquire_dates([date(2024, 7, 8), date(2024, 7, 10)])
    assert not s.ok
    assert s.records[0].error_classification == "http_404"
    assert s.records[0].retry_eligible is False
    assert s.records[1].status == AcquisitionStatus.DOWNLOADED.value
    assert s.reconciliation_findings == ("2024-07-10: unexpected_archive_on_non_trading_date",)


def test_unsafe_redirect_rejected(tmp_path: Path):
    acq, _ = _make_acquirer(tmp_path, [_FakeResp(302, headers={"Location": "https://evil.example/x.zip"})])
    s = acq.acquire_dates([date(2024, 7, 8)])
    assert not s.ok and s.records[0].error_classification == "invalid_redirect"


def test_dry_run_makes_no_requests_and_writes_no_files(tmp_path: Path):
    raw_dir = tmp_path / "raw"
    rc = bhavcopy_main(["--start", "2024-07-05", "--end", "2024-07-08", "--dry-run", "--raw-dir", str(raw_dir)])
    assert rc == 0
    assert not raw_dir.exists()


def test_cli_rejects_reversed_range_and_unsupported_date(tmp_path: Path):
    assert bhavcopy_main(["--start", "2024-07-10", "--end", "2024-07-05", "--dry-run", "--raw-dir", str(tmp_path / "r")]) == 2
    assert bhavcopy_main(["--date", "2020-01-01", "--dry-run", "--raw-dir", str(tmp_path / "r")]) == 2


def _make_stored_zip(member_name: str, csv_bytes: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr(member_name, csv_bytes)
    return buf.getvalue()


@pytest.mark.parametrize("fmt,dt,hdr,row_tmpl", [
    (
        ArchiveFormat.LEGACY,
        date(2024, 7, 5),
        ",".join(LEGACY_REQUIRED_COLUMNS) + ",\n",
        "{sym},EQ,1600,1620,1595,1610,100000,05-JUL-2024,INE009A01021,\n",
    ),
    (
        ArchiveFormat.UDIFF,
        date(2024, 7, 8),
        ",".join(UDIFF_REQUIRED_COLUMNS) + "\n",
        "2024-07-08,{sym},EQ,1600,1620,1595,1610,100000,INE009A01021\n",
    ),
])
def test_validate_archive_handles_malformed_csv_and_oversized_fields(fmt, dt, hdr, row_tmpl):
    # Oversized data field (> 131,072-byte default csv.field_size_limit)
    big_data = _make_stored_zip("data.csv", (hdr + row_tmpl.format(sym="A" * 140_000)).encode("utf-8"))
    v_big = validate_archive(big_data, dt, fmt)
    assert not v_big.ok and v_big.error_classification == "malformed_csv"

    # Oversized header field
    big_hdr = _make_stored_zip("hdr.csv", (("H" * 140_000) + "," + hdr + row_tmpl.format(sym="INFY")).encode("utf-8"))
    v_hdr = validate_archive(big_hdr, dt, fmt)
    assert not v_hdr.ok and v_hdr.error_classification == "malformed_csv"

    # Invalid UTF-8 encoding
    bad_enc = _make_stored_zip("enc.csv", b"\xff\xfe\x00\x01")
    v_enc = validate_archive(bad_enc, dt, fmt)
    assert not v_enc.ok and v_enc.error_classification == "encoding_error"


def test_acquirer_handles_oversized_csv_field_safely_and_resumes(tmp_path: Path):
    dt = date(2024, 7, 8)
    hdr = ",".join(UDIFF_REQUIRED_COLUMNS) + "\n"
    bad_csv = (hdr + f"2024-07-08,{'A' * 140_000},EQ,100,105,99,102,1000,INE009A01021\n").encode("utf-8")
    bad_payload = _make_stored_zip("bad.csv", bad_csv)
    good_payload = _make_zip("good.csv", _udiff_csv("2024-07-08"))

    # Acquire malformed archive: must NOT raise csv.Error, must record failure, no promotion, no .part leak.
    acq_bad, _ = _make_acquirer(
        tmp_path,
        [_FakeResp(200, bad_payload, {"Content-Length": str(len(bad_payload))})],
        max_retries=0,
    )
    summary_bad = acq_bad.acquire_dates([dt])
    assert not summary_bad.ok
    rec = summary_bad.records[0]
    assert rec.status == AcquisitionStatus.FAILED.value
    assert rec.error_classification == "malformed_csv"
    assert rec.retry_eligible is False
    raw_dir = tmp_path / "raw"
    assert list(raw_dir.rglob("*.part")) == []
    assert not (raw_dir / rec.archive_path).exists()

    # Subsequent run with valid archive succeeds (proves writer lock was released cleanly).
    acq_good, _ = _make_acquirer(
        tmp_path,
        [_FakeResp(200, good_payload, {"Content-Length": str(len(good_payload))})],
        max_retries=0,
    )
    summary_good = acq_good.acquire_dates([dt])
    assert summary_good.ok
    assert summary_good.records[0].status == AcquisitionStatus.DOWNLOADED.value
    assert (raw_dir / summary_good.records[0].archive_path).is_file()

    # Offline cache verification reports healthy archive.
    verify_sum = acq_good.acquire_dates([dt], verify_cache_only=True)
    assert verify_sum.ok and verify_sum.counts.get("cache_hit") == 1
