"""Advanced offline adversarial, property, and differential tests for bhavcopy.py."""

from datetime import date, datetime, timedelta, timezone
import hashlib
import io
import json
import math
from pathlib import Path
import random
import zipfile

from hypothesis import HealthCheck, given, settings, strategies as st
import pytest
import requests

from research.data_pipeline import bhavcopy as bc
from research.data_pipeline.trading_calendar import CalendarEntry, SessionType, TradingCalendar


def _make_zip(member: str, content: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(member, content)
    return buf.getvalue()


def _legacy_csv(dt: str = "05-JUL-2024", extra_row: str = "") -> bytes:
    hdr = ",".join(bc.LEGACY_REQUIRED_COLUMNS) + ",\n"
    row = f"INFY,EQ,1600,1620,1595,1610,100000,{dt},INE009A01021,\n"
    return (hdr + row + extra_row).encode("utf-8")


def _udiff_csv(dt: str = "2024-07-08", extra_row: str = "") -> bytes:
    hdr = ",".join(bc.UDIFF_REQUIRED_COLUMNS) + "\n"
    row = f"{dt},INFY,EQ,1600,1620,1595,1610,100000,INE009A01021\n"
    return (hdr + row + extra_row).encode("utf-8")


class _Resp:
    def __init__(self, status: int, body: bytes = b"", headers: dict[str, str] | None = None):
        self.status_code = status
        self._body = body
        self.headers = headers or {}
        self.closed = False

    def iter_content(self, chunk_size: int = 65536):
        for i in range(0, len(self._body), chunk_size):
            yield self._body[i : i + chunk_size]

    def close(self) -> None:
        self.closed = True


class _Session:
    def __init__(self, items):
        self._items = list(items)
        self.calls: list[str] = []

    def get(self, url, **kwargs):
        self.calls.append(url)
        item = self._items.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _cal(start=date(2024, 7, 1), end=date(2024, 7, 15)) -> TradingCalendar:
    return TradingCalendar(start, end, [CalendarEntry(date(2024, 7, 10), SessionType.EXCHANGE_HOLIDAY, "Hol")])


def _acq(tmp_path: Path, items, **kwargs):
    sleeps: list[float] = []
    t = [0.0]

    def clock():
        t[0] += 0.25
        return t[0]

    session = _Session(items)
    acq = bc.BhavCopyAcquirer(
        calendar=kwargs.pop("calendar", _cal()),
        raw_dir=tmp_path / "raw",
        session=session,
        clock=clock,
        sleep=sleeps.append,
        jitter=lambda: 0.0,
        now_utc=lambda: datetime(2026, 12, 26, 12, 0, 0, tzinfo=timezone.utc),
        **kwargs,
    )
    return acq, session, sleeps


# ---------------------------------------------------------------------------
# B. Exhaustive 1,826-date source routing against independent generator
# ---------------------------------------------------------------------------

def _ref_route(d: date) -> tuple[str, str]:
    months = ["", "JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
    if d.toordinal() < date(2024, 7, 8).toordinal():
        m = months[d.month]
        fn = f"cm{d.day:02d}{m}{d.year:04d}bhav.csv.zip"
        return "legacy", f"https://nsearchives.nseindia.com/content/historical/EQUITIES/{d.year:04d}/{m}/{fn}"
    fn = f"BhavCopy_NSE_CM_0_0_0_{d.year:04d}{d.month:02d}{d.day:02d}_F_0000.csv.zip"
    return "udiff", f"https://nsearchives.nseindia.com/content/cm/{fn}"


def test_exhaustive_1826_date_routing_and_strict_types():
    cur = date(2021, 1, 1)
    end = date(2025, 12, 31)
    count = 0
    while cur <= end:
        exp_fmt, exp_url = _ref_route(cur)
        spec = bc.resolve_source(cur)
        assert spec.source_format.value == exp_fmt
        assert spec.url == exp_url
        assert spec.relative_path.startswith(f"{exp_fmt}/{cur.year:04d}/{cur.month:02d}/")
        cur += timedelta(days=1)
        count += 1
    assert count == 1826
    for bad in (datetime(2024, 7, 8, 9, 15), None, True, 20240708, "2024-07-08"):
        with pytest.raises(ValueError):
            bc.resolve_source(bad)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# C. HTTP failure-injection matrix
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("status,expected_err,retryable", [
    (204, "http_204", False),
    (206, "http_206", False),
    (400, "http_400", False),
    (401, "http_401", False),
    (403, "http_403", True),
    (404, "http_404", False),
    (408, "http_408", False),
    (410, "http_410", False),
    (429, "http_429", True),
    (500, "http_500", True),
    (502, "http_502", True),
    (503, "http_503", True),
    (504, "http_504", True),
])
def test_http_status_matrix(tmp_path: Path, status: int, expected_err: str, retryable: bool):
    items = [_Resp(status)] * 4
    acq, _, _ = _acq(tmp_path, items, max_retries=2)
    s = acq.acquire_dates([date(2024, 7, 8)])
    rec = s.records[0]
    assert rec.status == "failed"
    assert rec.http_status == status
    assert rec.error_classification == expected_err
    assert rec.retry_eligible is retryable
    assert rec.attempts == (3 if status in bc.RETRYABLE_HTTP_STATUSES else 1)


@pytest.mark.parametrize("exc,expected_err,retryable", [
    (requests.exceptions.SSLError("bad cert"), "tls_error", False),
    (requests.exceptions.ReadTimeout("rt"), "read_timeout", True),
    (requests.exceptions.ConnectTimeout("ct"), "connect_timeout", True),
    (requests.exceptions.ChunkedEncodingError("cut"), "interrupted_download", True),
    (requests.exceptions.ConnectionError("getaddrinfo failed"), "dns_error", True),
    (requests.exceptions.ConnectionError("connection refused"), "connection_error", True),
    (requests.exceptions.RequestException("generic"), "network_error", True),
])
def test_network_exception_matrix(tmp_path: Path, exc: Exception, expected_err: str, retryable: bool):
    acq, _, _ = _acq(tmp_path, [exc, exc, exc], max_retries=1)
    rec = acq.acquire_dates([date(2024, 7, 8)]).records[0]
    assert rec.status == "failed"
    assert rec.error_classification == expected_err
    assert rec.retry_eligible is retryable


def test_content_length_mismatch_and_invalid_and_oversized_stream(tmp_path: Path):
    payload = _make_zip("a.csv", _udiff_csv())
    acq, _, _ = _acq(tmp_path, [_Resp(200, payload, {"Content-Length": str(len(payload) + 100)})], max_retries=0)
    assert acq.acquire_dates([date(2024, 7, 8)]).records[0].error_classification == "interrupted_download"

    acq2, _, _ = _acq(tmp_path, [_Resp(200, payload, {"Content-Length": "abc"})], max_retries=0)
    assert acq2.acquire_dates([date(2024, 7, 8)]).records[0].error_classification == "interrupted_download"

    # Empty chunk inside iter_content is ignored cleanly
    class _EmptyChunkResp(_Resp):
        def iter_content(self, chunk_size: int = 65536):
            yield b""
            yield payload

    acq3, _, _ = _acq(tmp_path, [_EmptyChunkResp(200, payload)], max_retries=0)
    assert acq3.acquire_dates([date(2024, 7, 8)]).ok

    # Oversized stream rejected before buffering full payload
    class _BigResp(_Resp):
        def iter_content(self, chunk_size: int = 65536):
            yield b"x" * (bc.MAX_COMPRESSED_BYTES + 1)

    acq4, _, _ = _acq(tmp_path / "big", [_BigResp(200)], max_retries=0)
    assert acq4.acquire_dates([date(2024, 7, 8)]).records[0].error_classification == "size_limit_exceeded"


# ---------------------------------------------------------------------------
# D. Retry-After, config validation, and pacing
# ---------------------------------------------------------------------------

def test_retry_after_formats_and_extreme_deferral(tmp_path: Path):
    ref = datetime(2026, 12, 26, 12, 0, 0, tzinfo=timezone.utc)
    assert bc._parse_retry_after(None, ref) is None
    assert bc._parse_retry_after("5", ref) == 5.0
    assert bc._parse_retry_after("-3", ref) is None
    assert bc._parse_retry_after("not-a-date", ref) is None
    assert bc._parse_retry_after("Sat, 26 Dec 2026 12:00:10 GMT", ref) == pytest.approx(10.0)
    assert bc._parse_retry_after("Sat, 26 Dec 2026 11:59:00 GMT", ref) == 0.0

    # Extreme Retry-After defers cleanly without sleeping forever
    acq, _, sleeps = _acq(tmp_path, [_Resp(429, headers={"Retry-After": "9999"})], max_retries=2)
    rec = acq.acquire_dates([date(2024, 7, 8)]).records[0]
    assert rec.status == "failed"
    assert rec.error_classification == "retry_after_deferred_429"
    assert rec.retry_eligible is True
    assert sleeps == []


@pytest.mark.parametrize("kwargs", [
    {"min_interval": -1.0},
    {"min_interval": float("nan")},
    {"min_interval": float("inf")},
    {"connect_timeout": 0.0},
    {"read_timeout": -5.0},
    {"max_retries": -1},
    {"max_retries": True},
    {"max_access_denials": 0},
])
def test_invalid_acquirer_config_rejected(tmp_path: Path, kwargs):
    with pytest.raises(ValueError):
        bc.BhavCopyAcquirer(calendar=_cal(), raw_dir=tmp_path, **kwargs)


# ---------------------------------------------------------------------------
# E. Redirect & URL security
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad_url", [
    "http://nsearchives.nseindia.com/x.zip",
    "https://evil.example/x.zip",
    "https://nsearchives.nseindia.com.evil.example/x.zip",
    "https://user:pass@nsearchives.nseindia.com/x.zip",
    "https://nsearchives.nseindia.com:8443/x.zip",
    "https://nsearchives.nseindia.com:badport/x.zip",
    "https://127.0.0.1/x.zip",
    "file:///etc/passwd",
])
def test_redirect_security_rejects_unsafe_targets(tmp_path: Path, bad_url: str):
    acq, sess, _ = _acq(tmp_path, [_Resp(302, headers={"Location": bad_url})], max_retries=0)
    rec = acq.acquire_dates([date(2024, 7, 8)]).records[0]
    assert rec.status == "failed"
    assert rec.error_classification == "invalid_redirect"
    assert len(sess.calls) == 1  # Never connected to bad target


def test_redirect_missing_location_and_loop(tmp_path: Path):
    acq, _, _ = _acq(tmp_path, [_Resp(302)], max_retries=0)
    assert acq.acquire_dates([date(2024, 7, 8)]).records[0].error_classification == "invalid_redirect"

    loop = [_Resp(301, headers={"Location": bc.resolve_source(date(2024, 7, 8)).url})] * (bc.MAX_REDIRECTS + 2)
    acq2, _, _ = _acq(tmp_path, loop, max_retries=0)
    assert acq2.acquire_dates([date(2024, 7, 8)]).records[0].error_classification == "invalid_redirect"


# ---------------------------------------------------------------------------
# F & G. Adversarial ZIP & CSV validation
# ---------------------------------------------------------------------------

def test_adversarial_zip_and_csv_cases():
    udiff_ok = _udiff_csv()
    # Empty ZIP
    ebuf = io.BytesIO()
    with zipfile.ZipFile(ebuf, "w"):
        pass
    assert bc.validate_archive(ebuf.getvalue(), date(2024, 7, 8), bc.ArchiveFormat.UDIFF).error_classification in ("empty_archive", "invalid_zip")
    # Multiple members
    mbuf = io.BytesIO()
    with zipfile.ZipFile(mbuf, "w") as zf:
        zf.writestr("a.csv", udiff_ok)
        zf.writestr("b.csv", udiff_ok)
    assert bc.validate_archive(mbuf.getvalue(), date(2024, 7, 8), bc.ArchiveFormat.UDIFF).error_classification == "unexpected_members"
    # Unsafe member names
    for bad_name in ("/abs.csv", "C:\\win.csv", "dir/sub.csv", "a\\b.csv", "bad.txt"):
        assert bc.validate_archive(_make_zip(bad_name, udiff_ok), date(2024, 7, 8), bc.ArchiveFormat.UDIFF).error_classification == "unsafe_member"
    # Empty CSV member
    assert bc.validate_archive(_make_zip("a.csv", b""), date(2024, 7, 8), bc.ArchiveFormat.UDIFF).error_classification == "empty_archive"
    # Size & ratio limits
    z = _make_zip("a.csv", udiff_ok * 50)
    assert bc.validate_archive(z, date(2024, 7, 8), bc.ArchiveFormat.UDIFF, max_compressed_bytes=10).error_classification == "size_limit_exceeded"
    assert bc.validate_archive(z, date(2024, 7, 8), bc.ArchiveFormat.UDIFF, max_uncompressed_bytes=10).error_classification == "size_limit_exceeded"
    assert bc.validate_archive(z, date(2024, 7, 8), bc.ArchiveFormat.UDIFF, max_compression_ratio=1.1).error_classification == "compression_ratio_exceeded"
    # Truncated / bad CRC ZIP (flip byte 40 inside deflated member payload)
    bad_crc = bytearray(_make_zip("a.csv", udiff_ok))
    bad_crc[40] ^= 0xFF
    assert bc.validate_archive(bytes(bad_crc), date(2024, 7, 8), bc.ArchiveFormat.UDIFF).error_classification == "corrupt_zip"
    # Invalid UTF-8
    assert bc.validate_archive(_make_zip("a.csv", b"\xff\xfe\x00"), date(2024, 7, 8), bc.ArchiveFormat.UDIFF).error_classification == "encoding_error"
    # Duplicate CSV column names
    dup_col = b"TradDt,TradDt,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,TtlTradgVol,ISIN\n"
    assert bc.validate_archive(_make_zip("a.csv", dup_col), date(2024, 7, 8), bc.ArchiveFormat.UDIFF).error_classification == "schema_error"
    # Invalid legacy date & unknown month & blank date
    assert bc.validate_archive(_make_zip("a.csv", _legacy_csv("BAD-DATE")), date(2024, 7, 5), bc.ArchiveFormat.LEGACY).error_classification == "date_mismatch"
    assert bc.validate_archive(_make_zip("a.csv", _legacy_csv("05-FOO-2024")), date(2024, 7, 5), bc.ArchiveFormat.LEGACY).error_classification == "date_mismatch"
    assert bc.validate_archive(_make_zip("a.csv", _legacy_csv("")), date(2024, 7, 5), bc.ArchiveFormat.LEGACY).error_classification == "date_mismatch"
    # Valid non-EQ rows are preserved during acquisition
    non_eq = _make_zip("a.csv", _udiff_csv(extra_row="2024-07-08,TECHNOE,BE,100,105,99,102,5000,INE285K01026\n"))
    v = bc.validate_archive(non_eq, date(2024, 7, 8), bc.ArchiveFormat.UDIFF)
    assert v.ok and v.row_count == 2


# ---------------------------------------------------------------------------
# H & I. Atomic write failures, manifest validation & conflict recovery
# ---------------------------------------------------------------------------

def test_atomic_write_cleans_temp_file_on_replace_failure(tmp_path: Path, monkeypatch):
    dest = tmp_path / "out" / "file.zip"

    def fail_replace(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(bc.os, "replace", fail_replace)
    with pytest.raises(OSError, match="disk full"):
        bc._atomic_write_bytes(dest, b"payload")
    assert not dest.exists()
    assert list((tmp_path / "out").glob("*.part")) == []


def test_manifest_validation_and_conflict_and_missing_archive(tmp_path: Path):
    raw = tmp_path / "raw"
    raw.mkdir()
    mpath = raw / "manifest.json"
    # Duplicate JSON key
    mpath.write_text('{"schema_version": 1, "schema_version": 1, "records": {}}', encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate JSON key"):
        bc.ManifestStore(mpath).load()
    # Unsupported version
    mpath.write_text('{"schema_version": 99, "records": {}}', encoding="utf-8")
    with pytest.raises(ValueError, match="Unsupported"):
        bc.ManifestStore(mpath).load()
    # Records not dict
    mpath.write_text('{"schema_version": 1, "records": []}', encoding="utf-8")
    with pytest.raises(ValueError, match="object"):
        bc.ManifestStore(mpath).load()
    # Unsafe archive_path
    mpath.write_text(json.dumps({
        "schema_version": 1,
        "records": {"2024-07-08": {
            "requested_date": "2024-07-08", "calendar_classification": "regular_trading",
            "source_format": "udiff", "source_url": "https://nsearchives.nseindia.com/x.zip",
            "status": "downloaded", "http_status": 200, "attempts": 1,
            "archive_path": "../escape.zip", "file_size": 1, "sha256": "a" * 64,
            "validation_result": "ok", "retrieved_at_utc": "2026-12-26T00:00:00+00:00",
            "error_classification": None, "retry_eligible": False,
        }},
    }), encoding="utf-8")
    with pytest.raises(ValueError, match="Unsafe archive_path"):
        bc.ManifestStore(mpath).load()

    # Checksum conflict & missing archive
    payload = _make_zip("a.csv", _udiff_csv())
    acq, _, _ = _acq(tmp_path / "c2", [_Resp(200, payload)])
    acq.acquire_dates([date(2024, 7, 8)])
    acq.manifest.records["2024-07-08"] = bc.ManifestRecord(**{**acq.manifest.records["2024-07-08"].__dict__, "sha256": "0" * 64})
    acq.manifest.save()
    acq2, _, _ = _acq(tmp_path / "c2", [])
    assert acq2.acquire_dates([date(2024, 7, 8)]).counts == {"conflict": 1}

    dest = tmp_path / "c2" / "raw" / bc.resolve_source(date(2024, 7, 8)).relative_path
    dest.unlink()
    acq3, _, _ = _acq(tmp_path / "c2", [], max_retries=0)
    assert acq3.acquire_dates([date(2024, 7, 8)], verify_cache_only=True).counts == {"missing_archive": 1}


def test_cli_missing_end_error(tmp_path: Path):
    with pytest.raises(SystemExit) as exc:
        bc.main(["--start", "2024-07-05", "--raw-dir", str(tmp_path)])
    assert exc.value.code == 2
    # CLI returns exit code 1 when cache verification finds missing archive
    rc = bc.main(["--date", "2024-07-08", "--verify-cache", "--raw-dir", str(tmp_path / "empty")])
    assert rc == 1


def test_valid_multi_hop_redirect_succeeds(tmp_path: Path):
    u1 = "https://nsearchives.nseindia.com/content/cm/hop1.zip"
    u2 = bc.resolve_source(date(2024, 7, 8)).url
    payload = _make_zip("a.csv", _udiff_csv())
    acq, sess, _ = _acq(
        tmp_path,
        [_Resp(302, headers={"Location": u1}), _Resp(307, headers={"Location": u2}), _Resp(200, payload)],
        max_retries=0,
    )
    s = acq.acquire_dates([date(2024, 7, 8)])
    assert s.ok and s.counts == {"downloaded": 1}
    assert len(sess.calls) == 3


def test_uncompressed_limit_enforced_before_read(monkeypatch):
    z = _make_zip("a.csv", _udiff_csv() * 50)
    real_read = zipfile.ZipFile.read

    def forbid_read(self, name, pwd=None):
        raise AssertionError("ZipFile.read must not be called when declared size exceeds limit")

    monkeypatch.setattr(zipfile.ZipFile, "read", forbid_read)
    res = bc.validate_archive(z, date(2024, 7, 8), bc.ArchiveFormat.UDIFF, max_uncompressed_bytes=10)
    assert res.error_classification == "size_limit_exceeded"
    monkeypatch.setattr(zipfile.ZipFile, "read", real_read)


# ---------------------------------------------------------------------------
# M. Hypothesis property-based tests (5 x 2,000 = 10,000 generated examples)
# ---------------------------------------------------------------------------

_HYP = settings(max_examples=2000, derandomize=True, deadline=None, suppress_health_check=[HealthCheck.too_slow])


@_HYP
@given(d=st.dates(min_value=date(2021, 1, 1), max_value=date(2025, 12, 31)))
def test_hyp_source_routing_matches_oracle(d: date):
    exp_fmt, exp_url = _ref_route(d)
    spec = bc.resolve_source(d)
    assert spec.source_format.value == exp_fmt
    assert spec.url == exp_url
    assert bc._is_safe_relative_archive_path(spec.relative_path)


@_HYP
@given(s=st.text(max_size=40))
def test_hyp_safe_member_name_never_allows_traversal_or_backslash(s: str):
    if bc._is_safe_member_name(s):
        assert "\\" not in s and "\x00" not in s and not s.startswith("/")
        assert ".." not in s and s.lower().endswith(".csv")


@_HYP
@given(s=st.text(max_size=40))
def test_hyp_safe_relative_path_rejects_escape(s: str):
    if bc._is_safe_relative_archive_path(s):
        assert "\\" not in s and "\x00" not in s and not s.startswith("/")
        assert ".." not in s.split("/")


@_HYP
@given(n=st.integers(min_value=-1000, max_value=10000))
def test_hyp_parse_retry_after_integers(n: int):
    val = bc._parse_retry_after(str(n))
    if n < 0:
        assert val is None
    else:
        assert val == float(n)


@_HYP
@given(data=st.binary(max_size=128))
def test_hyp_validate_archive_rejects_arbitrary_bytes_safely(data: bytes):
    res = bc.validate_archive(data, date(2024, 7, 8), bc.ArchiveFormat.UDIFF)
    assert res.ok is False and res.error_classification is not None


# ---------------------------------------------------------------------------
# N. Independent differential verification (100,000+ comparisons)
# ---------------------------------------------------------------------------

def test_differential_100k_routing_and_path_checks():
    rng = random.Random(20261226)
    comparisons = 0
    lo = date(2020, 1, 1).toordinal()
    hi = date(2027, 12, 31).toordinal()
    for _ in range(35_000):
        d = date.fromordinal(rng.randint(lo, hi))
        exp_fmt, exp_url = _ref_route(d)
        spec = bc.resolve_source(d)
        assert spec.source_format.value == exp_fmt
        assert spec.url == exp_url
        assert bc._is_safe_relative_archive_path(spec.relative_path)
        comparisons += 3
    assert comparisons >= 100_000
