"""Offline historical data quality audit runner for all 74,400 selected stock-session cells.

Run from repository root:
    python -B research/tests/historical_quality_runner.py

Makes ZERO network requests, never modifies raw archives, and saves the full
JSON audit artifact under gitignored research/data/raw/audit/.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
import json
from pathlib import Path
import socket
import sys
from time import perf_counter
import tracemalloc

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from research.data_pipeline.bhavcopy import DEFAULT_RAW_DIR, ManifestStore
from research.data_pipeline.identity import IdentityRegistry, ResolutionStatus
from research.data_pipeline.normalization import normalize_date_from_manifest
from research.data_pipeline.quality import (
    CausalAnomalyTracker,
    ObservationInput,
    QUALITY_SCHEMA_VERSION,
    QUARANTINED_TICKERS,
    QualityThresholds,
    classify_cell_readiness,
    digest_quality_summary,
    validate_ohlcv_record,
)
from research.data_pipeline.trading_calendar import TradingCalendar


ID_CONFIG = ROOT / "research" / "config" / "identity_mappings_2021_2025.json"
OUT_JSON = DEFAULT_RAW_DIR.parent / "audit" / "historical_quality_audit_2021_2025.json"
START_DATE = date(2021, 1, 1)
END_DATE = date(2025, 12, 31)


def _block_network(*a, **k):
    raise RuntimeError("Network forbidden during historical quality audit")


def main() -> int:
    socket.create_connection = _block_network
    t0 = perf_counter()
    tracemalloc.start()

    cal = TradingCalendar.from_json()
    store = ManifestStore(DEFAULT_RAW_DIR / "manifest.json")
    store.load()
    raw_id_cfg = json.loads(ID_CONFIG.read_text(encoding="utf-8"))
    selected = raw_id_cfg["selected"]
    assert len(selected) == 60
    reg = IdentityRegistry.from_json_dict(raw_id_cfg)

    sessions = cal.expected_trading_sessions(START_DATE, END_DATE)
    assert len(sessions) == 1_240
    # Build (isin -> security_id, ticker) lookup for fast cell mapping
    # Note: non-quarantined selected stocks all have unique single ISINs.
    isin_to_sec: dict[str, tuple[str, str]] = {}
    for m in reg.mappings:
        isin_to_sec[m.historical_isin] = (m.security_id, m.universe_ticker)
    quarantine_by_ticker = {q["universe_ticker"]: q["security_id"] for q in raw_id_cfg["quarantine"]}

    # Track per-mode cell counts
    retro_counts: Counter[str] = Counter()
    pit_counts: Counter[str] = Counter()
    finding_codes: Counter[str] = Counter()
    finding_sev: Counter[str] = Counter()
    raw_valid_count = 0
    raw_invalid_count = 0
    adj_elig_counts: Counter[str] = Counter()
    tracker = CausalAnomalyTracker(QualityThresholds())

    for d_idx, d in enumerate(sessions):
        res = normalize_date_from_manifest(d, raw_dir=DEFAULT_RAW_DIR, manifest=store, calendar=cal)
        assert res.ok
        by_isin = {r.isin: r for r in res.records}

        for q_tkr in sorted(QUARANTINED_TICKERS):
            retro_counts["quarantined"] += 1
            pit_counts["quarantined"] += 1
            cr = classify_cell_readiness(d, quarantine_by_ticker[q_tkr], q_tkr, True, "quarantined", "EQ", 0)
            adj_elig_counts[cr.adjustment_eligibility.value] += 1

        seen_secs: set[str] = set()
        for isin, (sec_id, tkr) in sorted(isin_to_sec.items(), key=lambda kv: kv[1][0]):
            if sec_id in seen_secs:
                continue
            seen_secs.add(sec_id)
            rec = by_isin.get(isin)
            if rec is None:
                retro_counts["no_eq_observation"] += 1
                pit_counts["no_eq_observation"] += 1
                continue
            r_retro = reg.resolve(d, "NSE", rec.historical_symbol, rec.isin, rec.series)
            r_pit = reg.resolve(d, "NSE", rec.historical_symbol, rec.isin, rec.series, as_of=d)
            retro_counts[r_retro.status.value] += 1
            pit_counts[r_pit.status.value] += 1

            obs = ObservationInput(
                trading_date=rec.date,
                security_id=r_retro.security_id,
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
            if ok:
                raw_valid_count += 1
            else:
                raw_invalid_count += 1
            for f in f_val:
                finding_codes[f.code] += 1
                finding_sev[f.severity.value] += 1
            if ok and r_retro.status is ResolutionStatus.RESOLVED and r_retro.security_id is not None:
                for f in tracker.observe(r_retro.security_id, obs, contiguous_session=True):
                    finding_codes[f.code] += 1
                    finding_sev[f.severity.value] += 1
            cr = classify_cell_readiness(d, sec_id, tkr, ok, r_retro.status.value, rec.series, 0)
            adj_elig_counts[cr.adjustment_eligibility.value] += 1
        del res

    elapsed = perf_counter() - t0
    curr, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    summary = {
        "schema_version": QUALITY_SCHEMA_VERSION,
        "window": {"start": START_DATE.isoformat(), "end": END_DATE.isoformat()},
        "theoretical_cells": 60 * 1_240,
        "retrospective_cells": dict(sorted(retro_counts.items())),
        "strict_pit_cells": dict(sorted(pit_counts.items())),
        "raw_valid": raw_valid_count,
        "raw_invalid": raw_invalid_count,
        "adjustment_eligibility": dict(sorted(adj_elig_counts.items())),
        "finding_counts_by_code": dict(sorted(finding_codes.items())),
        "finding_counts_by_severity": dict(sorted(finding_sev.items())),
    }
    digest = digest_quality_summary(summary)
    out = {
        "deterministic_digest": digest,
        "elapsed_seconds": round(elapsed, 2),
        "retained_mib": round(curr / 1024 / 1024, 2),
        "peak_mib": round(peak / 1024 / 1024, 2),
        "summary": summary,
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print("DIGEST:", digest, flush=True)
    print("SUMMARY:", json.dumps(summary), flush=True)
    print(f"PERF: elapsed={elapsed:.2f}s peak_mib={peak/1024/1024:.2f}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
