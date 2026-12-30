"""Offline builder, atomic publisher, and independent verifier for Phase 1C.6.1.

Run from repository root:
    python -B research/tests/build_raw_exports.py

Publishes an immutable dataset generation under research/data/processed/ via
publish_dataset_generation() containing:
  - raw/prices_retrospective_raw.parquet      (63,483 rows)
  - raw/prices_retrospective_raw.csv          (63,483 rows, Contract 1)
  - raw/prices_strict_pit_raw.parquet         (62,429 rows)
  - raw/prices_strict_pit_raw.csv             (62,429 rows, Contract 1)
  - audit/readiness_retrospective.parquet     (74,400 cells, 5 dimensions)
  - audit/readiness_strict_pit.parquet        (74,400 cells, 5 dimensions)
  - audit/quality_findings.parquet            (policy-scoped findings)

Then runs an independent stdlib zipfile+csv reconciliation across ALL 125,912
exported price rows (no reuse of storage/export/normalization helpers).
"""

from __future__ import annotations

from collections import Counter
import csv
from datetime import date
from decimal import Decimal
import hashlib
import io
import json
from pathlib import Path
import socket
import sys
from time import perf_counter
import tracemalloc
import zipfile

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from research.data_pipeline.bhavcopy import DEFAULT_RAW_DIR, ManifestStore
from research.data_pipeline.export import CONTRACT_1_HEADER, export_contract1_csv
from research.data_pipeline.identity import IdentityRegistry, ResolutionStatus
from research.data_pipeline.normalization import normalize_date_from_manifest
from research.data_pipeline.quality import (
    CausalAnomalyTracker,
    ObservationInput,
    QUARANTINED_TICKERS,
    QualityThresholds,
    classify_cell_readiness,
    validate_ohlcv_record,
)
from research.data_pipeline.storage import (
    QualityFindingStorageRow,
    RawPriceStorageRow,
    ReadinessStorageRow,
    publish_dataset_generation,
    verify_published_generation,
    write_quality_findings_parquet,
    write_raw_prices_parquet,
    write_readiness_parquet,
)
from research.data_pipeline.trading_calendar import TradingCalendar


ID_CONFIG = ROOT / "research" / "config" / "identity_mappings_2021_2025.json"
CAL_CONFIG = ROOT / "research" / "config" / "nse_calendar_2021_2025.json"
UNIVERSE_CSV = ROOT / "research" / "config" / "universe.csv"
CA_MANIFEST = ROOT / "research" / "data" / "raw" / "corporate_actions" / "manifest.json"
OUT_DIR = ROOT / "research" / "data" / "processed"
GENERATION_ID = "v1-2021-2025-raw"
START_DATE = date(2021, 1, 1)
END_DATE = date(2025, 12, 31)


def _block_network(*a, **k):
    raise RuntimeError("Network forbidden during raw export build")


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _finding_id(policy: str, code: str, d: date, sec_id: str | None, field: str, prov: str) -> str:
    payload = f"{policy}|{code}|{d.isoformat()}|{sec_id or ''}|{field}|{prov}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:24]


def _independent_read_raw_csv_row(archive_rel: str, row_num: int) -> dict[str, str]:
    """Independent stdlib zipfile+csv reader keyed by 1-based data row number."""
    # Cache is held by caller across rows sharing an archive.
    raise NotImplementedError


def _load_archive_rows_independent(archive_path: Path) -> list[dict[str, str]]:
    with zipfile.ZipFile(archive_path, "r") as zf:
        csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        assert len(csv_names) == 1, f"expected 1 csv in {archive_path}, got {csv_names}"
        with zf.open(csv_names[0], "r") as fh:
            text = io.TextIOWrapper(fh, encoding="utf-8-sig", newline="")
            reader = csv.DictReader(text)
            return [{k.strip(): (v.strip() if v is not None else "") for k, v in row.items() if k is not None} for row in reader]


def _extract_ohlcv_independent(raw_row: dict[str, str]) -> tuple[str, str, str, Decimal, Decimal, Decimal, Decimal, int]:
    """Parse legacy or UDiFF raw CSV row without importing normalization.py."""
    if "TckrSymb" in raw_row:  # UDiFF
        return (
            raw_row["TckrSymb"],
            raw_row["ISIN"],
            raw_row["SctySrs"],
            Decimal(raw_row["OpnPric"]),
            Decimal(raw_row["HghPric"]),
            Decimal(raw_row["LwPric"]),
            Decimal(raw_row["ClsPric"]),
            int(raw_row["TtlTradgVol"]),
        )
    return (  # Legacy
        raw_row["SYMBOL"],
        raw_row["ISIN"],
        raw_row["SERIES"],
        Decimal(raw_row["OPEN"]),
        Decimal(raw_row["HIGH"]),
        Decimal(raw_row["LOW"]),
        Decimal(raw_row["CLOSE"]),
        int(raw_row["TOTTRDQTY"]),
    )


def _independent_reconcile_policy(
    policy: str,
    pq_path: Path,
    csv_path: Path,
    expected_count: int,
    archive_cache: dict[str, list[dict[str, str]]],
) -> None:
    table = pq.read_table(pq_path)
    assert table.num_rows == expected_count, f"{policy} parquet rows {table.num_rows} != {expected_count}"

    raw_csv = csv_path.read_bytes()
    assert b"\r\n" not in raw_csv, f"CRLF in {csv_path}"
    text = raw_csv.decode("utf-8")
    lines = text.splitlines()
    assert lines[0] == CONTRACT_1_HEADER
    assert "e-" not in text.lower() and "e+" not in text.lower()
    csv_rows = list(csv.DictReader(io.StringIO(text)))
    assert len(csv_rows) == expected_count

    pq_rows = table.to_pylist()
    for r_pq, r_csv in zip(pq_rows, csv_rows):
        tkr = r_pq["universe_ticker"]
        assert tkr not in QUARANTINED_TICKERS
        if policy == "strict_pit" and tkr == "ATGL":
            assert r_pq["historical_symbol"] == "ADANIGAS" and r_pq["trading_date"] <= date(2021, 1, 12), (
                f"ATGL post-rename session must be excluded under strict_pit: {r_pq['trading_date']} {r_pq['historical_symbol']}"
            )

        # Parquet <-> CSV exact check
        assert r_pq["trading_date"].isoformat() == r_csv["date"]
        assert tkr == r_csv["ticker"]
        assert r_pq["open"] == Decimal(r_csv["open"])
        assert r_pq["high"] == Decimal(r_csv["high"])
        assert r_pq["low"] == Decimal(r_csv["low"])
        assert r_pq["close"] == Decimal(r_csv["close"])
        assert r_pq["volume"] == int(r_csv["volume"])

        # Independent raw ZIP -> Parquet exact check
        arch_rel = r_pq["source_archive"]
        if arch_rel not in archive_cache:
            # Resolve relative path against raw BhavCopy root
            cand = DEFAULT_RAW_DIR / arch_rel
            if not cand.is_file():
                cand = ROOT / arch_rel
            archive_cache[arch_rel] = _load_archive_rows_independent(cand)
        raw_rows = archive_cache[arch_rel]
        # source_row_number is 1-based data row index (or 1-based CSV line incl header)
        idx_1 = r_pq["source_row_number"] - 2
        idx_2 = r_pq["source_row_number"] - 1
        matched = None
        for idx in (idx_2, idx_1):
            if 0 <= idx < len(raw_rows):
                sym, isin, srs, o, h, l, c, v = _extract_ohlcv_independent(raw_rows[idx])
                if sym == r_pq["historical_symbol"] and isin == r_pq["historical_isin"] and srs == r_pq["series"]:
                    matched = (sym, isin, srs, o, h, l, c, v)
                    break
        assert matched is not None, f"raw row match failed for {r_pq['trading_date']} {tkr} {arch_rel}#{r_pq['source_row_number']}"
        _, _, _, o, h, l, c, v = matched
        assert r_pq["open"] == o, f"open mismatch {tkr} {r_pq['trading_date']}: {r_pq['open']} != {o}"
        assert r_pq["high"] == h
        assert r_pq["low"] == l
        assert r_pq["close"] == c
        assert r_pq["volume"] == v
        assert r_pq["corporate_action_coverage"] == "unknown"
        assert r_pq["research_readiness"] == "not_ready"


def _build_all():
    cal = TradingCalendar.from_json()
    store = ManifestStore(DEFAULT_RAW_DIR / "manifest.json")
    store.load()
    raw_id_cfg = json.loads(ID_CONFIG.read_text(encoding="utf-8"))
    reg = IdentityRegistry.from_json_dict(raw_id_cfg)
    sessions = cal.expected_trading_sessions(START_DATE, END_DATE)
    assert len(sessions) == 1_240

    isin_to_sec: dict[str, tuple[str, str]] = {}
    for m in reg.mappings:
        isin_to_sec[m.historical_isin] = (m.security_id, m.universe_ticker)
    quarantine_by_ticker = {q["universe_ticker"]: q["security_id"] for q in raw_id_cfg["quarantine"]}

    retro_prices: list[RawPriceStorageRow] = []
    pit_prices: list[RawPriceStorageRow] = []
    retro_readiness: list[ReadinessStorageRow] = []
    pit_readiness: list[ReadinessStorageRow] = []
    findings_rows: list[QualityFindingStorageRow] = []

    tracker_retro = CausalAnomalyTracker(QualityThresholds())
    tracker_pit = CausalAnomalyTracker(QualityThresholds())

    for d in sessions:
        res = normalize_date_from_manifest(d, raw_dir=DEFAULT_RAW_DIR, manifest=store, calendar=cal)
        assert res.ok
        by_isin = {r.isin: r for r in res.records}

        for q_tkr in sorted(QUARANTINED_TICKERS):
            q_sec = quarantine_by_ticker[q_tkr]
            for policy, target in (("retrospective", retro_readiness), ("strict_pit", pit_readiness)):
                cr = classify_cell_readiness(d, q_sec, q_tkr, True, "quarantined", "EQ", 0)
                target.append(
                    ReadinessStorageRow(
                        trading_date=d,
                        security_id=q_sec,
                        universe_ticker=q_tkr,
                        identity_policy=policy,
                        cell_state="quarantined",
                        raw_valid=True,
                        identity_status="quarantined",
                        corporate_action_coverage=cr.corporate_action_coverage.value,
                        adjustment_eligibility=cr.adjustment_eligibility.value,
                        research_readiness=cr.research_readiness.value,
                        historical_symbol=None,
                        historical_isin=None,
                        source_archive=None,
                        source_row_number=None,
                    )
                )

        seen_secs: set[str] = set()
        for isin, (sec_id, tkr) in sorted(isin_to_sec.items(), key=lambda kv: kv[1][0]):
            if sec_id in seen_secs:
                continue
            seen_secs.add(sec_id)
            rec = by_isin.get(isin)
            if rec is None:
                for policy, target in (("retrospective", retro_readiness), ("strict_pit", pit_readiness)):
                    target.append(
                        ReadinessStorageRow(
                            trading_date=d,
                            security_id=sec_id,
                            universe_ticker=tkr,
                            identity_policy=policy,
                            cell_state="no_eq_observation",
                            raw_valid=False,
                            identity_status="no_eq_observation",
                            corporate_action_coverage="unknown",
                            adjustment_eligibility="ineligible_no_observation",
                            research_readiness="not_ready",
                            historical_symbol=None,
                            historical_isin=None,
                            source_archive=None,
                            source_row_number=None,
                        )
                    )
                continue

            obs = ObservationInput(
                trading_date=rec.date,
                security_id=sec_id,
                historical_symbol=rec.historical_symbol,
                historical_isin=rec.isin,
                trading_series=rec.series,
                open=rec.open,
                high=rec.high,
                low=rec.low,
                close=rec.close,
                volume=rec.volume,
                provenance=f"{rec.source_archive}#{rec.source_row_number}",
            )
            ok, f_val = validate_ohlcv_record(obs)
            assert ok, f"unexpected invalid raw OHLCV: {d} {tkr}"

            # Retrospective
            r_retro = reg.resolve(d, "NSE", rec.historical_symbol, rec.isin, rec.series)
            cr_retro = classify_cell_readiness(d, sec_id, tkr, ok, r_retro.status.value, rec.series, 0)
            retro_readiness.append(
                ReadinessStorageRow(
                    trading_date=d,
                    security_id=sec_id,
                    universe_ticker=tkr,
                    identity_policy="retrospective",
                    cell_state="resolved_raw_valid" if r_retro.status is ResolutionStatus.RESOLVED else r_retro.status.value,
                    raw_valid=ok,
                    identity_status=r_retro.status.value,
                    corporate_action_coverage=cr_retro.corporate_action_coverage.value,
                    adjustment_eligibility=cr_retro.adjustment_eligibility.value,
                    research_readiness=cr_retro.research_readiness.value,
                    historical_symbol=rec.historical_symbol,
                    historical_isin=rec.isin,
                    source_archive=rec.source_archive,
                    source_row_number=rec.source_row_number,
                )
            )
            if r_retro.status is ResolutionStatus.RESOLVED and r_retro.security_id is not None:
                retro_prices.append(
                    RawPriceStorageRow(
                        trading_date=rec.date,
                        security_id=r_retro.security_id,
                        universe_ticker=tkr,
                        historical_symbol=rec.historical_symbol,
                        historical_isin=rec.isin,
                        series=rec.series,
                        open=rec.open,
                        high=rec.high,
                        low=rec.low,
                        close=rec.close,
                        volume=rec.volume,
                        previous_close=rec.previous_close,
                        source_archive=rec.source_archive,
                        source_archive_sha256=rec.source_archive_sha256,
                        source_row_number=rec.source_row_number,
                        identity_policy="retrospective",
                        identity_status=r_retro.status.value,
                        quality_status="raw_valid",
                        corporate_action_coverage="unknown",
                        adjustment_eligibility=cr_retro.adjustment_eligibility.value,
                        research_readiness="not_ready",
                    )
                )
                for f in list(f_val) + list(tracker_retro.observe(r_retro.security_id, obs, contiguous_session=True)):
                    findings_rows.append(
                        QualityFindingStorageRow(
                            finding_id=_finding_id("retrospective", f.code, f.trading_date, f.security_id, f.field, f.provenance),
                            identity_policy="retrospective",
                            code=f.code,
                            severity=f.severity.value,
                            disposition=f.disposition.value,
                            security_id=f.security_id,
                            universe_ticker=tkr,
                            historical_symbol=f.historical_symbol,
                            historical_isin=f.historical_isin,
                            trading_date=f.trading_date,
                            field=f.field,
                            observed_value=f.observed_value,
                            expected_constraint=f.expected_constraint,
                            provenance=f.provenance,
                            explanation=f.explanation,
                        )
                    )

            # Strict PIT (evaluated independently, never copied from retrospective)
            r_pit = reg.resolve(d, "NSE", rec.historical_symbol, rec.isin, rec.series, as_of=d)
            cr_pit = classify_cell_readiness(d, sec_id, tkr, ok, r_pit.status.value, rec.series, 0)
            pit_readiness.append(
                ReadinessStorageRow(
                    trading_date=d,
                    security_id=sec_id,
                    universe_ticker=tkr,
                    identity_policy="strict_pit",
                    cell_state="resolved_raw_valid" if r_pit.status is ResolutionStatus.RESOLVED else "pit_unavailable",
                    raw_valid=ok,
                    identity_status=r_pit.status.value,
                    corporate_action_coverage=cr_pit.corporate_action_coverage.value,
                    adjustment_eligibility=cr_pit.adjustment_eligibility.value,
                    research_readiness=cr_pit.research_readiness.value,
                    historical_symbol=rec.historical_symbol,
                    historical_isin=rec.isin,
                    source_archive=rec.source_archive,
                    source_row_number=rec.source_row_number,
                )
            )
            if r_pit.status is ResolutionStatus.RESOLVED and r_pit.security_id is not None:
                pit_prices.append(
                    RawPriceStorageRow(
                        trading_date=rec.date,
                        security_id=r_pit.security_id,
                        universe_ticker=tkr,
                        historical_symbol=rec.historical_symbol,
                        historical_isin=rec.isin,
                        series=rec.series,
                        open=rec.open,
                        high=rec.high,
                        low=rec.low,
                        close=rec.close,
                        volume=rec.volume,
                        previous_close=rec.previous_close,
                        source_archive=rec.source_archive,
                        source_archive_sha256=rec.source_archive_sha256,
                        source_row_number=rec.source_row_number,
                        identity_policy="strict_pit",
                        identity_status=r_pit.status.value,
                        quality_status="raw_valid",
                        corporate_action_coverage="unknown",
                        adjustment_eligibility=cr_pit.adjustment_eligibility.value,
                        research_readiness="not_ready",
                    )
                )
                for f in list(f_val) + list(tracker_pit.observe(r_pit.security_id, obs, contiguous_session=True)):
                    findings_rows.append(
                        QualityFindingStorageRow(
                            finding_id=_finding_id("strict_pit", f.code, f.trading_date, f.security_id, f.field, f.provenance),
                            identity_policy="strict_pit",
                            code=f.code,
                            severity=f.severity.value,
                            disposition=f.disposition.value,
                            security_id=f.security_id,
                            universe_ticker=tkr,
                            historical_symbol=f.historical_symbol,
                            historical_isin=f.historical_isin,
                            trading_date=f.trading_date,
                            field=f.field,
                            observed_value=f.observed_value,
                            expected_constraint=f.expected_constraint,
                            provenance=f.provenance,
                            explanation=f.explanation,
                        )
                    )
        del res

    return retro_prices, pit_prices, retro_readiness, pit_readiness, findings_rows


def main() -> int:
    socket.create_connection = _block_network
    t0 = perf_counter()
    tracemalloc.start()

    retro_prices, pit_prices, retro_readiness, pit_readiness, findings_rows = _build_all()
    assert len(retro_prices) == 63_483
    assert len(pit_prices) == 62_429
    assert len(retro_readiness) == 74_400
    assert len(pit_readiness) == 74_400

    retro_findings = [f for f in findings_rows if f.identity_policy == "retrospective"]
    pit_findings = [f for f in findings_rows if f.identity_policy == "strict_pit"]
    retro_unique = len({(f.trading_date, f.security_id) for f in retro_findings})
    pit_unique = len({(f.trading_date, f.security_id) for f in pit_findings})

    meta = {
        "dataset_kind": "raw_unadjusted_only",
        "corporate_action_coverage": "unknown",
        "certified_adjusted_rows": 0,
        "research_readiness": "not_ready",
        "window": {"start": START_DATE.isoformat(), "end": END_DATE.isoformat()},
        "quarantined_tickers": sorted(QUARANTINED_TICKERS),
        "inputs_sha256": {
            "universe_csv": _sha256_file(UNIVERSE_CSV),
            "calendar_json": _sha256_file(CAL_CONFIG),
            "identity_config_json": _sha256_file(ID_CONFIG),
            "bhavcopy_manifest_json": _sha256_file(DEFAULT_RAW_DIR / "manifest.json"),
            "corporate_actions_manifest_json": _sha256_file(CA_MANIFEST),
        },
        "counts": {
            "retrospective_raw_rows": len(retro_prices),
            "strict_pit_raw_rows": len(pit_prices),
            "retrospective_readiness_cells": len(retro_readiness),
            "strict_pit_readiness_cells": len(pit_readiness),
            "retrospective_findings": len(retro_findings),
            "retrospective_unique_affected_observations": retro_unique,
            "strict_pit_findings": len(pit_findings),
            "strict_pit_unique_affected_observations": pit_unique,
            "total_findings": len(findings_rows),
        },
    }

    writers = {
        "raw/prices_retrospective_raw.parquet": lambda p: write_raw_prices_parquet(retro_prices, p),
        "raw/prices_retrospective_raw.csv": lambda p: export_contract1_csv(retro_prices, p),
        "raw/prices_strict_pit_raw.parquet": lambda p: write_raw_prices_parquet(pit_prices, p),
        "raw/prices_strict_pit_raw.csv": lambda p: export_contract1_csv(pit_prices, p),
        "audit/readiness_retrospective.parquet": lambda p: write_readiness_parquet(retro_readiness, p),
        "audit/readiness_strict_pit.parquet": lambda p: write_readiness_parquet(pit_readiness, p),
        "audit/quality_findings.parquet": lambda p: write_quality_findings_parquet(findings_rows, p),
    }

    pointer = publish_dataset_generation(OUT_DIR, GENERATION_ID, writers, meta)
    manifest = verify_published_generation(OUT_DIR)

    # Idempotent republication check
    pointer2 = publish_dataset_generation(OUT_DIR, GENERATION_ID, writers, meta)
    assert pointer2 == pointer, "non-idempotent generation republication"

    # Independent full-row source-to-export reconciliation (125,912 rows)
    gen_dir = OUT_DIR / "generations" / GENERATION_ID
    cache: dict[str, list[dict[str, str]]] = {}
    _independent_reconcile_policy(
        "retrospective",
        gen_dir / "raw/prices_retrospective_raw.parquet",
        gen_dir / "raw/prices_retrospective_raw.csv",
        63_483,
        cache,
    )
    _independent_reconcile_policy(
        "strict_pit",
        gen_dir / "raw/prices_strict_pit_raw.parquet",
        gen_dir / "raw/prices_strict_pit_raw.csv",
        62_429,
        cache,
    )

    elapsed = perf_counter() - t0
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    print("POINTER:", json.dumps(pointer))
    print("COUNTS:", json.dumps(meta["counts"]))
    print("RETRO_READINESS_STATES:", dict(sorted(Counter(r.cell_state for r in retro_readiness).items())))
    print("PIT_READINESS_STATES:", dict(sorted(Counter(r.cell_state for r in pit_readiness).items())))
    for name, info in sorted(manifest["artifacts"].items()):
        print(f"ARTIFACT: {name} bytes={info['bytes']} sha256={info['sha256']}")
    print(f"RECONCILED: 125912/125912 rows across {len(cache)} raw ZIP archives (0 discrepancies)")
    print(f"PERF: elapsed={elapsed:.2f}s peak_mib={peak/1024/1024:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
