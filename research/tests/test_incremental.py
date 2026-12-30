"""Comprehensive tests for research/data_pipeline/incremental.py (Phase 1C.7).

Covers all 20 end-to-end scenarios using isolated synthetic UDiFF ZIPs in
tmp_path (zero network calls, zero writes to production data directories):
- Single-session & multi-session appends
- Idempotent duplicate replay & out-of-order arrivals
- Unknown future calendar dates (fail-closed) & special trading sessions
- Invalid/corrupt/checksum-mismatched deliveries
- Conflicting historical observations (rejected without overwrite)
- Unknown identities, non-EQ exclusion, quarantined securities, PIT-unavailable
- Trailing-window continuity & extreme-return warnings
- Equivalence between incremental updates and fresh full rebuild (exact digest)
- Real subprocess crash & OS-managed lock recovery + concurrent contention
- Abandoned staging recovery and CLI status/verify/resume
- Hypothesis order-independence property test
"""

from __future__ import annotations

import csv
from datetime import date
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import zipfile

from hypothesis import HealthCheck, given, settings, strategies as st
import pytest

from research.data_pipeline.bhavcopy import ArchiveFormat
from research.data_pipeline.identity import (
    EventType,
    EvidenceRef,
    EvidenceStatus,
    IdentityMapping,
    IdentityRegistry,
    ResolutionStatus,
)
from research.data_pipeline.incremental import (
    CalendarExtension,
    CalendarExtensionEntry,
    ExtensionSessionType,
    LocalDelivery,
    UpdateRequest,
    UpdateStatus,
    main as cli_main,
    plan_update,
    recover_staging_directories,
    run_incremental_update,
)
from research.data_pipeline.storage import (
    _publication_lock,
    read_quality_findings_parquet,
    read_raw_prices_parquet,
    verify_published_generation,
)


def _udiff_zip(
    dest: Path,
    d: date,
    rows: list[tuple[str, str, str, str, str, str, str, int]],
) -> tuple[Path, str]:
    """Build a valid synthetic UDiFF BhavCopy ZIP and return (path, sha256)."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow([
        "TradDt", "BizDt", "Sgmt", "Src", "FinInstrmTp", "FinInstrmId", "ISIN",
        "TckrSymb", "SctySrs", "OpnPric", "HghPric", "LwPric", "ClsPric",
        "LastPric", "PrvsClsgPric", "TtlTradgVol", "TtlTrfVal", "TtlNbOfTrdsExctd",
    ])
    ds = d.isoformat()
    for idx, (sym, isin, srs, o, h, l, c, vol) in enumerate(rows, start=1):
        w.writerow([ds, ds, "CM", "NSE", "STK", str(idx), isin, sym, srs, o, h, l, c, c, o, str(vol), "100000", "10"])
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"BhavCopy_NSE_CM_0_0_0_{d.strftime('%Y%m%d')}_F_0000.csv", buf.getvalue().encode("utf-8"))
    data = zbuf.getvalue()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return dest, hashlib.sha256(data).hexdigest()


def _registry() -> IdentityRegistry:
    ev_early = EvidenceRef(
        source_id="EV_EARLY",
        description="Synthetic early evidence",
        source_type="synthetic",
    )
    ev_late = EvidenceRef(
        source_id="EV_LATE",
        description="Synthetic late evidence",
        source_type="synthetic",
    )
    mappings = (
        IdentityMapping(
            security_id="SEC_0001",
            universe_ticker="INFY",
            exchange="NSE",
            historical_symbol="INFY",
            historical_isin="INE009A01021",
            valid_from=date(2026, 1, 1),
            valid_to=None,
            trading_series="EQ",
            event_type=EventType.INITIAL_OBSERVATION,
            evidence_status=EvidenceStatus.VERIFIED,
            evidence_refs=(ev_early,),
            effective_date=date(2026, 1, 1),
            availability_date=date(2026, 1, 1),
        ),
        IdentityMapping(
            security_id="SEC_0002",
            universe_ticker="LATE",
            exchange="NSE",
            historical_symbol="LATE",
            historical_isin="INE002A01018",
            valid_from=date(2026, 1, 1),
            valid_to=None,
            trading_series="EQ",
            event_type=EventType.INITIAL_OBSERVATION,
            evidence_status=EvidenceStatus.VERIFIED,
            evidence_refs=(ev_late,),
            effective_date=date(2026, 1, 1),
            availability_date=date(2026, 1, 10),
        ),
        IdentityMapping(
            security_id="SEC_0020",
            universe_ticker="VBL",
            exchange="NSE",
            historical_symbol="VBL",
            historical_isin="INE200M01039",
            valid_from=date(2026, 1, 1),
            valid_to=None,
            trading_series="EQ",
            event_type=EventType.INITIAL_OBSERVATION,
            evidence_status=EvidenceStatus.VERIFIED,
            evidence_refs=(ev_early,),
            effective_date=date(2026, 1, 1),
            availability_date=date(2026, 1, 1),
        ),
    )
    return IdentityRegistry(mappings)


def _cal_ext(*items: tuple[date, ExtensionSessionType]) -> CalendarExtension:
    entries = tuple(
        CalendarExtensionEntry(trading_date=d, session_type=st_val, evidence="SYNTH_CAL")
        for d, st_val in items
    )
    return CalendarExtension(version="synth-v1", entries=entries)


def _delivery(tmp_path: Path, d: date, rows, name: str | None = None) -> LocalDelivery:
    fname = name or f"BhavCopy_NSE_CM_0_0_0_{d.strftime('%Y%m%d')}_F_0000.csv.zip"
    p, sha = _udiff_zip(tmp_path / "intake" / fname, d, rows)
    return LocalDelivery(
        trading_date=d,
        archive_path=p,
        source_format=ArchiveFormat.UDIFF,
        expected_sha256=sha,
        delivery_provenance="authorized_local_test",
        authorization_ref="TEST-AUTH-001",
        source_filename=fname,
    )


def test_single_multi_duplicate_out_of_order_and_full_rebuild_equivalence(tmp_path: Path):
    ds_inc = tmp_path / "ds_inc"
    ds_full = tmp_path / "ds_full"
    reg = _registry()
    d1, d2, d3 = date(2026, 1, 2), date(2026, 1, 5), date(2026, 1, 6)
    cal = _cal_ext(
        (d1, ExtensionSessionType.VERIFIED_TRADING),
        (d2, ExtensionSessionType.VERIFIED_TRADING),
        (d3, ExtensionSessionType.SPECIAL_SESSION),
    )

    # d1: INFY + LATE (PIT unavailable before Jan 10) + VBL (quarantined) + non-EQ BE + unknown ISIN
    del1 = _delivery(tmp_path, d1, [
        ("INFY", "INE009A01021", "EQ", "100.00", "105.00", "99.00", "100.00", 1000),
        ("LATE", "INE002A01018", "EQ", "200.00", "205.00", "198.00", "201.00", 500),
        ("VBL", "INE200M01039", "EQ", "500.00", "510.00", "495.00", "505.00", 900),
        ("INFY", "INE009A01021", "BE", "100.00", "105.00", "99.00", "100.00", 50),
        ("UNKN", "INE999Z01099", "EQ", "10.00", "11.00", "9.00", "10.50", 100),
    ])
    # d3 arrives BEFORE d2 (out-of-order) with extreme return (>20%) vs d1/d2
    del3 = _delivery(tmp_path, d3, [
        ("INFY", "INE009A01021", "EQ", "130.00", "135.00", "128.00", "132.00", 2500),
    ])
    del2 = _delivery(tmp_path, d2, [
        ("INFY", "INE009A01021", "EQ", "101.00", "103.00", "100.00", "102.00", 1100),
    ])

    # Dry-run writes nothing
    p_dry = plan_update(UpdateRequest(ds_inc, (del1,), reg, cal))
    assert p_dry.target_generation.startswith("inc-")
    r_dry = run_incremental_update(UpdateRequest(ds_inc, (del1,), reg, cal, dry_run=True))
    assert r_dry.status is UpdateStatus.VALIDATED and not (ds_inc / "current.json").exists()

    # Incremental: d1 -> d3 -> d2
    r1 = run_incremental_update(UpdateRequest(ds_inc, (del1,), reg, cal))
    assert r1.status is UpdateStatus.APPLIED and r1.added_retro_rows == 2 and r1.added_pit_rows == 1
    assert r1.corporate_action_coverage == "unknown" and r1.research_readiness == "not_ready"

    # Idempotent replay of d1
    r1_dup = run_incremental_update(UpdateRequest(ds_inc, (del1,), reg, cal))
    assert r1_dup.status is UpdateStatus.NO_OP_DUPLICATE and r1_dup.resulting_generation == r1.resulting_generation

    # Apply d3 then d2
    r3 = run_incremental_update(UpdateRequest(ds_inc, (del3,), reg, cal))
    assert r3.status is UpdateStatus.APPLIED
    r2 = run_incremental_update(UpdateRequest(ds_inc, (del2,), reg, cal))
    assert r2.status is UpdateStatus.APPLIED and r2.raw_archives_read == 1  # zero historical archive reads!

    # Compare against equivalent single-shot full rebuild
    r_full = run_incremental_update(UpdateRequest(ds_full, (del1, del2, del3), reg, cal))
    assert r_full.status is UpdateStatus.APPLIED
    assert r2.content_digest == r_full.content_digest

    # Verify extreme return warning fired on d3 (102 -> 132 = +29.4%)
    m = verify_published_generation(ds_inc)
    findings = read_quality_findings_parquet(ds_inc / "generations" / m["generation_id"] / "audit/quality_findings.parquet")
    assert any(f.code == "extreme_close_return" and f.trading_date == d3 for f in findings)

    # Verify VBL quarantined and never in prices
    retro = read_raw_prices_parquet(ds_inc / "generations" / m["generation_id"] / "raw/prices_retrospective_raw.parquet")
    assert all(r.universe_ticker != "VBL" for r in retro)
    assert len(retro) == 4  # INFY x3 + LATE x1

    # CLI status / verify / resume
    assert cli_main(["status", "--dataset-dir", str(ds_inc)]) == 0
    assert cli_main(["verify", "--dataset-dir", str(ds_inc)]) == 0
    stale = ds_inc / "generations" / ".staging-abandoned-123"
    stale.mkdir(parents=True)
    assert recover_staging_directories(ds_inc) == 1
    assert cli_main(["resume", "--dataset-dir", str(ds_inc)]) == 0


def test_rejections_calendar_conflict_corruption_and_missing_auth(tmp_path: Path):
    ds = tmp_path / "ds"
    reg = _registry()
    d_ok = date(2026, 1, 2)
    d_unk = date(2026, 1, 15)
    cal = _cal_ext((d_ok, ExtensionSessionType.VERIFIED_TRADING))

    del_ok = _delivery(tmp_path, d_ok, [("INFY", "INE009A01021", "EQ", "100.00", "102.00", "99.00", "101.00", 1000)])
    del_unk = _delivery(tmp_path, d_unk, [("INFY", "INE009A01021", "EQ", "100.00", "102.00", "99.00", "101.00", 1000)])

    # Unknown future date fails closed
    r_cal = run_incremental_update(UpdateRequest(ds, (del_unk,), reg, cal))
    assert r_cal.status is UpdateStatus.REJECTED_CALENDAR

    # Calendar extension entry with blank evidence fails closed
    cal_no_ev = CalendarExtension(
        version="bad-ev",
        entries=(CalendarExtensionEntry(d_ok, ExtensionSessionType.VERIFIED_TRADING, evidence="   "),),
    )
    assert run_incremental_update(UpdateRequest(ds, (del_ok,), reg, cal_no_ev)).status is UpdateStatus.REJECTED_CALENDAR

    # Missing authorization metadata rejected
    del_no_auth = LocalDelivery(
        trading_date=d_ok,
        archive_path=del_ok.archive_path,
        source_format=ArchiveFormat.UDIFF,
        expected_sha256=del_ok.expected_sha256,
        delivery_provenance="local",
        authorization_ref="   ",
    )
    assert run_incremental_update(UpdateRequest(ds, (del_no_auth,), reg, cal)).status is UpdateStatus.REJECTED_DELIVERY

    # Checksum mismatch rejected
    del_bad_sha = LocalDelivery(
        trading_date=d_ok,
        archive_path=del_ok.archive_path,
        source_format=ArchiveFormat.UDIFF,
        expected_sha256="0" * 64,
        delivery_provenance="local",
        authorization_ref="AUTH",
    )
    assert run_incremental_update(UpdateRequest(ds, (del_bad_sha,), reg, cal)).status is UpdateStatus.REJECTED_DELIVERY

    # Corrupt ZIP rejected
    bad_zip = tmp_path / "intake" / "bad.zip"
    bad_zip.write_bytes(b"NOT_A_ZIP")
    del_corrupt = LocalDelivery(
        trading_date=d_ok,
        archive_path=bad_zip,
        source_format=ArchiveFormat.UDIFF,
        expected_sha256=hashlib.sha256(b"NOT_A_ZIP").hexdigest(),
        delivery_provenance="local",
        authorization_ref="AUTH",
    )
    assert run_incremental_update(UpdateRequest(ds, (del_corrupt,), reg, cal)).status is UpdateStatus.REJECTED_DELIVERY

    # Apply valid d_ok, then reject conflicting historical observation
    r_ok = run_incremental_update(UpdateRequest(ds, (del_ok,), reg, cal))
    assert r_ok.status is UpdateStatus.APPLIED
    del_conflict = _delivery(
        tmp_path,
        d_ok,
        [("INFY", "INE009A01021", "EQ", "100.00", "102.00", "99.00", "100.50", 1000)],
        name="conflict.zip",
    )
    r_conf = run_incremental_update(UpdateRequest(ds, (del_conflict,), reg, cal))
    assert r_conf.status is UpdateStatus.REJECTED_CONFLICT and r_conf.conflict_count == 2
    assert any("retrospective" in e for e in r_conf.errors)
    assert verify_published_generation(ds)["generation_id"] == r_ok.resulting_generation

    # Volume-only conflict also rejected
    del_vconf = _delivery(
        tmp_path,
        d_ok,
        [("INFY", "INE009A01021", "EQ", "100.00", "102.00", "99.00", "101.00", 5555)],
        name="vconflict.zip",
    )
    r_vconf = run_incremental_update(UpdateRequest(ds, (del_vconf,), reg, cal))
    assert r_vconf.status is UpdateStatus.REJECTED_CONFLICT and r_vconf.conflict_count == 2


def test_subprocess_lock_contention_and_crash_recovery(tmp_path: Path):
    lock_path = tmp_path / ".publish.lock"
    holder_code = (
        "import sys, time; from pathlib import Path; "
        f"sys.path.insert(0, {str(Path(__file__).resolve().parents[2])!r}); "
        "from research.data_pipeline.storage import _publication_lock; "
        f"ctx = _publication_lock(Path({str(lock_path)!r})); ctx.__enter__(); "
        "print('LOCKED', flush=True); time.sleep(30)"
    )
    proc = subprocess.Popen(
        [sys.executable, "-B", "-c", holder_code],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        line = proc.stdout.readline().strip()
        assert line == "LOCKED"
        # Concurrent lock attempt MUST fail while child holds OS lock
        with pytest.raises(RuntimeError, match="concurrent publication lock"):
            with _publication_lock(lock_path):
                pass
        # Forcefully terminate child (simulating hard crash / SIGKILL)
        proc.kill()
        proc.wait(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)

    # OS kernel must auto-release the lock without deleting the lock file!
    import time

    released = False
    for _ in range(40):
        try:
            with _publication_lock(lock_path):
                released = True
                break
        except RuntimeError:
            time.sleep(0.05)
    assert released, "OS lock was not released after child process termination"


_HYP = settings(max_examples=30, derandomize=True, deadline=None, suppress_health_check=[HealthCheck.too_slow])


@_HYP
@given(order=st.permutations([0, 1, 2]))
def test_hyp_delivery_order_independence(tmp_path_factory, order: list[int]):
    tp = tmp_path_factory.mktemp("ord")
    reg = _registry()
    dates = [date(2026, 1, 2), date(2026, 1, 5), date(2026, 1, 6)]
    cal = _cal_ext(*[(d, ExtensionSessionType.VERIFIED_TRADING) for d in dates])
    dlvs = [
        _delivery(tp, dates[0], [("INFY", "INE009A01021", "EQ", "100.00", "102.00", "99.00", "101.00", 1000)]),
        _delivery(tp, dates[1], [("INFY", "INE009A01021", "EQ", "101.00", "104.00", "100.00", "103.00", 1200)]),
        _delivery(tp, dates[2], [("INFY", "INE009A01021", "EQ", "103.00", "106.00", "102.00", "105.00", 1400)]),
    ]
    r_ref = run_incremental_update(UpdateRequest(tp / "ref", tuple(dlvs), reg, cal))
    r_perm = run_incremental_update(UpdateRequest(tp / "perm", tuple(dlvs[i] for i in order), reg, cal))
    assert r_ref.status is UpdateStatus.APPLIED and r_perm.status is UpdateStatus.APPLIED
    assert r_ref.content_digest == r_perm.content_digest


def test_full_cli_workflow_and_stale_parent_protection(tmp_path: Path):
    from research.data_pipeline.storage import publish_dataset_generation, write_raw_prices_parquet

    ds = tmp_path / "cli_ds"
    d1 = date(2026, 1, 2)
    dlv = _delivery(tmp_path, d1, [("INFY", "INE009A01021", "EQ", "100.00", "102.00", "99.00", "101.00", 1000)])
    id_cfg_path = tmp_path / "id.json"
    id_cfg_path.write_text(json.dumps({
        "schema_version": 1,
        "mappings": [{
            "security_id": "SEC_0001",
            "universe_ticker": "INFY",
            "exchange": "NSE",
            "historical_symbol": "INFY",
            "historical_isin": "INE009A01021",
            "valid_from": "2026-01-01",
            "valid_to": None,
            "trading_series": "EQ",
            "event_type": "initial_observation",
            "evidence_status": "verified",
            "evidence_refs": [{"source_id": "EV1", "description": "synth", "source_type": "synthetic"}],
            "effective_date": "2026-01-01",
            "availability_date": "2026-01-01",
        }],
        "transitions": [],
    }), encoding="utf-8")
    req_path = tmp_path / "request.json"
    req_path.write_text(json.dumps({
        "dataset_dir": str(ds),
        "identity_config": str(id_cfg_path),
        "calendar_extension": {
            "version": "cli-test-v1",
            "entries": [{
                "trading_date": "2026-01-02",
                "session_type": "verified_trading",
                "evidence": "SYNTH_CIRC_1",
            }],
        },
        "deliveries": [{
            "trading_date": "2026-01-02",
            "archive_path": str(dlv.archive_path),
            "source_format": "udiff",
            "expected_sha256": dlv.expected_sha256,
            "delivery_provenance": "cli_test",
            "authorization_ref": "AUTH-CLI-1",
            "source_filename": dlv.resolved_filename(),
        }],
    }), encoding="utf-8")

    # plan / validate / dry-run must not create current.json
    assert cli_main(["plan", "--request", str(req_path)]) == 0
    assert cli_main(["validate", "--request", str(req_path)]) == 0
    assert cli_main(["dry-run", "--request", str(req_path)]) == 0
    assert not (ds / "current.json").exists()

    # apply publishes; status & verify succeed
    assert cli_main(["apply", "--request", str(req_path)]) == 0
    assert cli_main(["status", "--dataset-dir", str(ds)]) == 0
    assert cli_main(["verify", "--dataset-dir", str(ds)]) == 0
    active_gen = verify_published_generation(ds)["generation_id"]

    # Stale parent generation rejected inside publication lock
    with pytest.raises(RuntimeError, match="stale parent generation"):
        publish_dataset_generation(
            ds,
            "stale-gen-attempt",
            {"raw/note.txt": lambda p: p.write_text("should-not-publish", encoding="utf-8")},
            {},
            expected_parent_generation="outdated-parent",
        )
    assert verify_published_generation(ds)["generation_id"] == active_gen
    assert not (ds / "generations" / "stale-gen-attempt").exists()
