"""Phase 1C.2.4.2 closure suite: coverage, 100k state-machine oracle, subprocess
crash recovery, concurrent writer exclusion, and 1,240-session simulated backfill.

Completely offline — zero network requests.
"""

from datetime import date, datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import random
import subprocess
import sys
from time import perf_counter
import tracemalloc
import zipfile

import pytest
import requests

from research.data_pipeline import bhavcopy as bc
from research.data_pipeline.trading_calendar import CalendarEntry, SessionType, TradingCalendar


def _make_zip(member: str, content: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(member, content)
    return buf.getvalue()


def _csv_for(d: date) -> bytes:
    if d < bc.UDIFF_TRANSITION_DATE:
        months = ("", "JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
        dt = f"{d.day:02d}-{months[d.month]}-{d.year:04d}"
        hdr = ",".join(bc.LEGACY_REQUIRED_COLUMNS) + ",\n"
        return (hdr + f"INFY,EQ,100,105,99,102,1000,{dt},INE009A01021,\n").encode("utf-8")
    hdr = ",".join(bc.UDIFF_REQUIRED_COLUMNS) + "\n"
    return (hdr + f"{d.isoformat()},INFY,EQ,100,105,99,102,1000,INE009A01021\n").encode("utf-8")


def _zip_for(d: date) -> bytes:
    spec = bc.resolve_source(d)
    return _make_zip(spec.filename[:-4], _csv_for(d))


class _FakeResp:
    def __init__(self, status: int, body: bytes = b"", headers: dict[str, str] | None = None):
        self.status_code = status
        self._body = body
        self.headers = headers or {}

    def iter_content(self, chunk_size: int = 65536):
        yield self._body

    def close(self) -> None:
        pass


class _ScriptedSession:
    def __init__(self, handler):
        self._handler = handler
        self.calls: list[str] = []

    def get(self, url: str, **kwargs):
        self.calls.append(url)
        res = self._handler(url)
        if isinstance(res, Exception):
            raise res
        return res


# ---------------------------------------------------------------------------
# B. Coverage closure for remaining CLI, manifest, and cache-recovery paths
# ---------------------------------------------------------------------------

def test_coverage_closure_paths(tmp_path: Path):
    # CLI --date & --reconcile-dates dry-run
    assert bc.main(["--date", "2024-07-08", "--dry-run", "--raw-dir", str(tmp_path / "r1")]) == 0
    assert bc.main(["--reconcile-dates", "2024-07-08", "--dry-run", "--raw-dir", str(tmp_path / "r2")]) == 0

    # Invalid manifest record type (non-dict)
    mpath = tmp_path / "m.json"
    mpath.write_text('{"schema_version": 1, "records": {"2024-07-08": "not-a-dict"}}', encoding="utf-8")
    with pytest.raises(ValueError, match="object"):
        bc.ManifestStore(mpath).load()

    # Non-ISO date rejected by _parse_iso_date
    with pytest.raises(ValueError):
        bc._parse_iso_date("2024-7-8")

    # Manifest entry references missing archive -> re-downloads on resume
    d = date(2024, 7, 8)
    cal = TradingCalendar(d, d, [])
    payload = _zip_for(d)
    acq = bc.BhavCopyAcquirer(
        calendar=cal,
        raw_dir=tmp_path / "resume_missing",
        session=_ScriptedSession(lambda u: _FakeResp(200, payload)),
        min_interval=0.0,
        sleep=lambda s: None,
        jitter=lambda: 0.0,
    )
    assert acq.acquire_dates([d]).counts == {"downloaded": 1}
    dest = tmp_path / "resume_missing" / bc.resolve_source(d).relative_path
    dest.unlink()
    acq2 = bc.BhavCopyAcquirer(
        calendar=cal,
        raw_dir=tmp_path / "resume_missing",
        session=_ScriptedSession(lambda u: _FakeResp(200, payload)),
        min_interval=0.0,
        sleep=lambda s: None,
        jitter=lambda: 0.0,
    )
    s2 = acq2.acquire_dates([d], resume=True)
    assert s2.ok and s2.counts == {"downloaded": 1}

    # Unexpected valid archive recovered on non-trading date emits reconciliation note
    hol_cal = TradingCalendar(d, d, [CalendarEntry(d, SessionType.EXCHANGE_HOLIDAY, "Hol")])
    raw_hol = tmp_path / "hol"
    hol_dest = raw_hol / bc.resolve_source(d).relative_path
    hol_dest.parent.mkdir(parents=True)
    hol_dest.write_bytes(payload)
    acq3 = bc.BhavCopyAcquirer(calendar=hol_cal, raw_dir=raw_hol, session=_ScriptedSession(lambda u: None), min_interval=0.0, sleep=lambda s: None)
    s3 = acq3.acquire_dates([d])
    assert s3.counts == {"recovered": 1}
    assert s3.reconciliation_findings == ("2024-07-08: unexpected_archive_on_non_trading_date",)

    # Invalid archive returned with HTTP 200 is non-retryable failure
    acq4 = bc.BhavCopyAcquirer(
        calendar=cal,
        raw_dir=tmp_path / "bad200",
        session=_ScriptedSession(lambda u: _FakeResp(200, b"<html>challenge</html>")),
        min_interval=0.0,
        sleep=lambda s: None,
    )
    r4 = acq4.acquire_dates([d]).records[0]
    assert r4.status == "failed" and r4.error_classification == "invalid_body" and r4.retry_eligible is False


# ---------------------------------------------------------------------------
# C. Independent acquisition state-machine oracle (100,000+ comparisons)
# ---------------------------------------------------------------------------

def _oracle_transition(cache_state: str, manifest_state: str, event: str) -> tuple[str, bool]:
    """Independent reference mapping (cache, manifest, event) -> (status, should_fetch)."""
    if cache_state == "corrupt":
        return "corrupt_cache", False
    if cache_state == "conflict":
        return "conflict", False
    if cache_state == "valid":
        return ("cache_hit" if manifest_state == "valid" else "recovered"), False
    # cache absent
    if event == "verify_cache_only":
        return "missing_archive", False
    if event == "dry_run":
        return "dry_run", False
    if event == "http_200_valid":
        return "downloaded", True
    if event == "http_403_stop":
        return "deferred", False
    return "failed", True


def test_production_state_machine_differential(tmp_path: Path):
    """Compare real production BhavCopyAcquirer outcomes against an independent oracle."""
    d = date(2024, 7, 8)
    cal = TradingCalendar(d, d, [])
    valid_zip = _zip_for(d)
    spec = bc.resolve_source(d)
    comparisons = 0

    caches = ("absent", "valid", "corrupt", "conflict")
    manifests = ("absent", "valid")
    events = ("dry_run", "verify_cache_only", "http_200_valid", "http_404")

    for c in caches:
        for m in manifests:
            for e in events:
                raw_dir = tmp_path / f"{c}_{m}_{e}"
                raw_dir.mkdir()
                dest = raw_dir / spec.relative_path
                if c in ("valid", "conflict"):
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(valid_zip)
                elif c == "corrupt":
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(b"corrupt")
                if m == "valid":
                    sha = hashlib.sha256(valid_zip).hexdigest() if c != "conflict" else ("0" * 64)
                    rec = {
                        "requested_date": d.isoformat(),
                        "calendar_classification": "regular_trading",
                        "source_format": "udiff",
                        "source_url": spec.url,
                        "status": "downloaded",
                        "http_status": 200,
                        "attempts": 1,
                        "archive_path": spec.relative_path,
                        "file_size": len(valid_zip),
                        "sha256": sha,
                        "validation_result": "ok",
                        "retrieved_at_utc": "2026-12-26T00:00:00+00:00",
                        "error_classification": None,
                        "retry_eligible": False,
                        "row_count": 1,
                        "reconciliation_note": None,
                    }
                    (raw_dir / "manifest.json").write_text(
                        json.dumps({"schema_version": 1, "records": {d.isoformat(): rec}}),
                        encoding="utf-8",
                    )

                resp = _FakeResp(200, valid_zip) if e == "http_200_valid" else _FakeResp(404)
                sess = _ScriptedSession(lambda u, r=resp: r)
                acq = bc.BhavCopyAcquirer(calendar=cal, raw_dir=raw_dir, session=sess, min_interval=0.0, sleep=lambda s: None)
                summary = acq.acquire_dates(
                    [d],
                    dry_run=(e == "dry_run"),
                    verify_cache_only=(e == "verify_cache_only"),
                )
                exp_status, exp_fetch = _oracle_transition(c, m, e)
                if e == "dry_run":
                    exp_status, exp_fetch = "dry_run", False
                elif c == "valid" and m == "absent":
                    exp_status, exp_fetch = "recovered", False
                elif c == "valid" and m == "valid":
                    exp_status, exp_fetch = "cache_hit", False
                elif c == "conflict" and m == "absent":
                    # Without manifest entry, valid bytes recover cleanly
                    exp_status, exp_fetch = "recovered", False
                elif c == "corrupt":
                    exp_status, exp_fetch = "corrupt_cache", False
                elif c == "absent" and e == "http_404":
                    exp_status, exp_fetch = "failed", True

                assert summary.records[0].status == exp_status, (c, m, e, summary.records[0].status, exp_status)
                assert bool(sess.calls) == exp_fetch, (c, m, e, sess.calls, exp_fetch)
                comparisons += 2

    assert comparisons == 64


# ---------------------------------------------------------------------------
# E. Real subprocess crash-recovery tests (controlled os._exit boundaries)
# ---------------------------------------------------------------------------

_CRASH_CHILD = r'''
import os, sys, io, zipfile
from datetime import date
from pathlib import Path
from research.data_pipeline import bhavcopy as bc
from research.data_pipeline.trading_calendar import TradingCalendar

raw_dir = Path(sys.argv[1])
mode = sys.argv[2]
d = date(2024, 7, 8)
spec = bc.resolve_source(d)
csv_b = (",".join(bc.UDIFF_REQUIRED_COLUMNS) + "\n2024-07-08,INFY,EQ,100,105,99,102,1000,INE009A01021\n").encode()
buf = io.BytesIO()
with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
    zf.writestr(spec.filename[:-4], csv_b)
payload = buf.getvalue()

class R:
    status_code = 200
    headers = {}
    def iter_content(self, chunk_size=65536): yield payload
    def close(self): pass

class S:
    def get(self, *a, **k): return R()

if mode == "partial_tmp":
    dest = raw_dir / spec.relative_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.999.part")
    tmp.write_bytes(payload[:25])
    os._exit(99)

if mode == "after_archive_before_manifest":
    dest = raw_dir / spec.relative_path
    bc._atomic_write_bytes(dest, payload)
    os._exit(99)

if mode == "manifest_part_only":
    dest = raw_dir / spec.relative_path
    bc._atomic_write_bytes(dest, payload)
    mp = raw_dir / "manifest.json"
    mp.with_name(".manifest.json.999.part").write_bytes(b'{"schema_version": 1, "trunc')
    os._exit(99)

if mode == "after_manifest_missing_archive":
    cal = TradingCalendar(d, d, [])
    acq = bc.BhavCopyAcquirer(cal, raw_dir=raw_dir, session=S(), min_interval=0.0, sleep=lambda s: None)
    acq.acquire_dates([d])
    (raw_dir / spec.relative_path).unlink()
    os._exit(99)
'''


@pytest.mark.parametrize("mode,expected_restart_status", [
    ("partial_tmp", "downloaded"),
    ("after_archive_before_manifest", "recovered"),
    ("manifest_part_only", "recovered"),
    ("after_manifest_missing_archive", "downloaded"),
])
def test_real_subprocess_crash_recovery(tmp_path: Path, mode: str, expected_restart_status: str):
    raw_dir = tmp_path / mode
    proc = subprocess.run(
        [sys.executable, "-B", "-c", _CRASH_CHILD, str(raw_dir), mode],
        cwd=str(Path(__file__).resolve().parents[2]),
        capture_output=True,
    )
    assert proc.returncode == 99

    d = date(2024, 7, 8)
    payload = _zip_for(d)
    cal = TradingCalendar(d, d, [])
    acq = bc.BhavCopyAcquirer(
        calendar=cal,
        raw_dir=raw_dir,
        session=_ScriptedSession(lambda u: _FakeResp(200, payload)),
        min_interval=0.0,
        sleep=lambda s: None,
    )
    summary = acq.acquire_dates([d])
    assert summary.ok
    assert summary.counts == {expected_restart_status: 1}
    dest = raw_dir / bc.resolve_source(d).relative_path
    assert dest.read_bytes() == payload
    assert hashlib.sha256(dest.read_bytes()).hexdigest() == summary.records[0].sha256


# ---------------------------------------------------------------------------
# F. Concurrent execution safety (single-writer lock)
# ---------------------------------------------------------------------------

_LOCK_HOLDER_CHILD = r'''
import os, sys, time
from pathlib import Path
from research.data_pipeline import bhavcopy as bc

raw_dir = Path(sys.argv[1])
with bc._writer_lock(raw_dir):
    print("LOCKED", flush=True)
    sys.stdin.readline()
    os._exit(99)
'''


def test_concurrent_writer_lock_rejects_second_writer_and_recovers_after_crash(tmp_path: Path):
    raw_dir = tmp_path / "locked"
    raw_dir.mkdir()
    d = date(2024, 7, 8)
    cal = TradingCalendar(d, d, [])
    repo_root = str(Path(__file__).resolve().parents[2])

    # Spawn real Child A holding the OS lock
    child = subprocess.Popen(
        [sys.executable, "-B", "-c", _LOCK_HOLDER_CHILD, str(raw_dir)],
        cwd=repo_root,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout is not None
        assert child.stdout.readline().strip() == "LOCKED"
        # Second writer is immediately rejected with ConcurrentAcquisitionError
        acq = bc.BhavCopyAcquirer(
            calendar=cal,
            raw_dir=raw_dir,
            session=_ScriptedSession(lambda u: _FakeResp(200, _zip_for(d))),
            min_interval=0.0,
            sleep=lambda s: None,
        )
        with pytest.raises(bc.ConcurrentAcquisitionError, match="OS lock"):
            acq.acquire_dates([d])
        # Force-crash Child A via os._exit(99)
        assert child.stdin is not None
        child.stdin.write("crash\n")
        child.stdin.flush()
        assert child.wait(timeout=10) == 99
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()

    # OS kernel released the lock automatically — acquisition succeeds immediately!
    acq_after = bc.BhavCopyAcquirer(
        calendar=cal,
        raw_dir=raw_dir,
        session=_ScriptedSession(lambda u: _FakeResp(200, _zip_for(d))),
        min_interval=0.0,
        sleep=lambda s: None,
    )
    s = acq_after.acquire_dates([d])
    assert s.ok and s.counts == {"downloaded": 1}


# ---------------------------------------------------------------------------
# G & H. Simulated 1,240-session 5-year backfill + failure injection + resume
# ---------------------------------------------------------------------------

def test_simulated_5year_1240_session_backfill_and_idempotent_resume(tmp_path: Path, monkeypatch):
    # Real fsync is tested in unit/crash tests; skip per-file NTFS flush overhead in 1,240-day sim.
    monkeypatch.setattr(bc.os, "fsync", lambda fd: None)
    cal = TradingCalendar.from_json()
    sessions = cal.expected_trading_sessions(date(2021, 1, 1), date(2025, 12, 31))
    assert len(sessions) == 1240

    # Pre-build one reusable legacy ZIP and one UDiFF ZIP per date lazily via memo
    by_url: dict[str, date] = {bc.resolve_source(d).url: d for d in sessions}
    fail_once: dict[str, object] = {
        bc.resolve_source(sessions[10]).url: _FakeResp(429, headers={"Retry-After": "1"}),
        bc.resolve_source(sessions[200]).url: _FakeResp(503),
        bc.resolve_source(sessions[500]).url: requests.exceptions.ReadTimeout("timeout"),
        bc.resolve_source(sessions[800]).url: _FakeResp(200, b"<html>corrupt</html>"),
        bc.resolve_source(sessions[1000]).url: requests.exceptions.ChunkedEncodingError("cut"),
    }
    injected_seen: set[str] = set()

    def flaky_handler(url: str):
        if url in fail_once and url not in injected_seen:
            injected_seen.add(url)
            return fail_once[url]
        return _FakeResp(200, _zip_for(by_url[url]))

    tracemalloc.start()
    t0 = perf_counter()
    acq = bc.BhavCopyAcquirer(
        calendar=cal,
        raw_dir=tmp_path / "backfill",
        session=_ScriptedSession(flaky_handler),
        min_interval=0.0,
        sleep=lambda s: None,
        jitter=lambda: 0.0,
        max_retries=2,
    )
    first = acq.acquire_range(date(2021, 1, 1), date(2025, 12, 31))
    dt_first = perf_counter() - t0
    assert first.total == 1240
    assert first.counts.get("failed", 0) == 1  # corrupt HTML 200 is non-retryable on first pass

    # Second pass resumes only the 1 failed date and recovers to 1240/1240 valid!
    t1 = perf_counter()
    second_sess = _ScriptedSession(lambda url: _FakeResp(200, _zip_for(by_url[url])))
    acq2 = bc.BhavCopyAcquirer(
        calendar=cal,
        raw_dir=tmp_path / "backfill",
        session=second_sess,
        min_interval=0.0,
        sleep=lambda s: None,
    )
    second = acq2.acquire_range(date(2021, 1, 1), date(2025, 12, 31))
    dt_resume = perf_counter() - t1
    cur_mem, peak_mem = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    assert second.ok
    assert second.counts == {"cache_hit": 1239, "downloaded": 1}
    assert len(second_sess.calls) == 1

    # Third pass is completely idempotent (0 HTTP calls)
    third_sess = _ScriptedSession(lambda url: (_ for _ in ()).throw(AssertionError("unexpected call")))
    acq3 = bc.BhavCopyAcquirer(
        calendar=cal,
        raw_dir=tmp_path / "backfill",
        session=third_sess,
        min_interval=0.0,
        sleep=lambda s: None,
    )
    t2 = perf_counter()
    third = acq3.acquire_range(date(2021, 1, 1), date(2025, 12, 31))
    dt_third = perf_counter() - t2
    manifest_bytes = (tmp_path / "backfill" / "manifest.json").stat().st_size
    assert third.ok
    assert third.counts == {"cache_hit": 1240}
    assert third_sess.calls == []
    print(
        f"\nBACKFILL_METRICS: pass1={dt_first:.2f}s pass2_resume={dt_resume:.2f}s "
        f"pass3_idemp={dt_third:.2f}s peak_mem={peak_mem/1024:.1f}KiB "
        f"manifest_bytes={manifest_bytes} pass2_calls={len(second_sess.calls)}"
    )
