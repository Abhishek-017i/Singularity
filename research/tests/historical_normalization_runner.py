"""Deterministic offline full five-year NSE historical normalization audit runner.

Run from repository root:
    python -B research/tests/historical_normalization_runner.py --repeat

Kept separate from fast pytest discovery. Makes ZERO network requests (blocks
``socket.create_connection``), never modifies raw archives or ``manifest.json``,
and streams one archive at a time with bounded memory.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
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

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from research.data_pipeline.bhavcopy import DEFAULT_RAW_DIR, ManifestStore
from research.data_pipeline.normalization import (
    CANONICAL_SCHEMA_VERSION,
    normalize_date_from_manifest,
)
from research.data_pipeline.trading_calendar import TradingCalendar


AUDIT_SCHEMA_VERSION = 1
DEFAULT_AUDIT_PATH = DEFAULT_RAW_DIR.parent / "audit" / "historical_normalization_audit_2021_2025.json"
START_DATE = date(2021, 1, 1)
END_DATE = date(2025, 12, 31)


def _block_network(*args, **kwargs):
    raise RuntimeError("Network access is forbidden during offline historical normalization")


def _record_digest(records) -> str:
    h = hashlib.sha256()
    for r in records:
        line = (
            f"{r.date.isoformat()}|{r.historical_symbol}|{r.series}|{r.isin}|"
            f"{r.open}|{r.high}|{r.low}|{r.close}|{r.volume}|{r.previous_close}|"
            f"{r.source_format}|{r.source_row_number}\n"
        )
        h.update(line.encode("utf-8"))
    return h.hexdigest()


def _decimal_scale(val: Decimal) -> int:
    sign, digits, exp = val.as_tuple()
    assert isinstance(exp, int)
    return max(0, -exp)


def _independent_spot_check(raw_dir: Path, archive_path: str, source_format: str, rec) -> None:
    """Compare one normalized record directly against raw CSV fields without production helpers."""
    with zipfile.ZipFile(raw_dir / archive_path, "r") as zf:
        raw_text = zf.read(zf.namelist()[0]).decode("utf-8-sig")
    reader = csv.DictReader(raw_text.splitlines())
    target_row = None
    for row_num, row in enumerate(reader, start=2):
        if row_num == rec.source_row_number:
            target_row = row
            break
    assert target_row is not None, f"Row {rec.source_row_number} missing in {archive_path}"
    if source_format == "legacy":
        assert (target_row["SYMBOL"] or "").strip() == rec.historical_symbol
        assert (target_row["SERIES"] or "").strip() == rec.series
        assert (target_row["ISIN"] or "").strip() == rec.isin
        assert Decimal((target_row["OPEN"] or "").strip()) == rec.open
        assert Decimal((target_row["HIGH"] or "").strip()) == rec.high
        assert Decimal((target_row["LOW"] or "").strip()) == rec.low
        assert Decimal((target_row["CLOSE"] or "").strip()) == rec.close
        assert int((target_row["TOTTRDQTY"] or "").strip()) == rec.volume
    else:
        assert (target_row["TckrSymb"] or "").strip() == rec.historical_symbol
        assert (target_row["SctySrs"] or "").strip() == rec.series
        assert (target_row["ISIN"] or "").strip() == rec.isin
        assert Decimal((target_row["OpnPric"] or "").strip()) == rec.open
        assert Decimal((target_row["HghPric"] or "").strip()) == rec.high
        assert Decimal((target_row["LwPric"] or "").strip()) == rec.low
        assert Decimal((target_row["ClsPric"] or "").strip()) == rec.close
        assert int((target_row["TtlTradgVol"] or "").strip()) == rec.volume


def run_pass(run_spot_checks: bool = True, track_memory: bool = True) -> tuple[dict, str, dict]:
    cal = TradingCalendar.from_json()
    store = ManifestStore(DEFAULT_RAW_DIR / "manifest.json")
    store.load()
    targets = cal.expected_trading_sessions(START_DATE, END_DATE)

    annual: dict[str, dict[str, int]] = defaultdict(
        lambda: {"archives": 0, "legacy": 0, "udiff": 0, "source_rows": 0, "accepted": 0, "rejected": 0, "excluded": 0}
    )
    format_counts: Counter[str] = Counter()
    issue_totals: Counter[str] = Counter()
    series_totals: Counter[str] = Counter()
    inst_types: Counter[str] = Counter()
    precision_dist: Counter[int] = Counter()

    sym_to_isins: dict[str, set[str]] = defaultdict(set)
    isin_to_syms: dict[str, set[str]] = defaultdict(set)
    sym_isin_pairs: set[tuple[str, str]] = set()
    first_obs: str | None = None
    last_obs: str | None = None

    min_price: Decimal | None = None
    max_price: Decimal | None = None
    min_vol: int | None = None
    max_vol: int | None = None
    zero_vol_accepted = 0
    zero_price_accepted = 0
    largest_src = (0, "")
    largest_acc = (0, "")

    anomalies: list[dict] = []
    per_archive: list[dict] = []
    mem_checkpoints: list[dict] = []
    spot_checks = 0
    spot_discrepancies = 0

    if track_memory:
        tracemalloc.start()
    t0 = perf_counter()

    for idx, d in enumerate(targets, start=1):
        res = normalize_date_from_manifest(d, raw_dir=DEFAULT_RAW_DIR, manifest=store, calendar=cal)
        digest = _record_digest(res.records)
        yr = str(d.year)
        a = annual[yr]
        a["archives"] += 1
        a[res.source_format] += 1
        a["source_rows"] += res.source_rows
        a["accepted"] += res.accepted_rows
        a["rejected"] += res.rejected_rows
        a["excluded"] += res.excluded_rows
        format_counts[res.source_format] += 1

        for k, v in res.issue_counts.items():
            issue_totals[k] += v
        for k, v in res.series_distribution.items():
            series_totals[k] += v

        if res.source_rows > largest_src[0]:
            largest_src = (res.source_rows, d.isoformat())
        if res.accepted_rows > largest_acc[0]:
            largest_acc = (res.accepted_rows, d.isoformat())

        if not res.ok or res.rejected_rows > 0:
            for iss in res.issues:
                if iss.category.value in ("fatal_archive", "row_error"):
                    anomalies.append({
                        "date": d.isoformat(),
                        "format": res.source_format,
                        "archive": iss.source_archive,
                        "row": iss.source_row_number,
                        "code": iss.code,
                        "symbol": iss.historical_symbol,
                        "series": iss.series,
                        "isin": iss.isin,
                        "message": iss.message,
                    })

        for r in res.records:
            ds = r.date.isoformat()
            if first_obs is None or ds < first_obs:
                first_obs = ds
            if last_obs is None or ds > last_obs:
                last_obs = ds
            sym_to_isins[r.historical_symbol].add(r.isin)
            isin_to_syms[r.isin].add(r.historical_symbol)
            sym_isin_pairs.add((r.historical_symbol, r.isin))
            if r.instrument_type is not None:
                inst_types[r.instrument_type] += 1
            for px in (r.open, r.high, r.low, r.close):
                if min_price is None or px < min_price:
                    min_price = px
                if max_price is None or px > max_price:
                    max_price = px
                precision_dist[_decimal_scale(px)] += 1
            if min_vol is None or r.volume < min_vol:
                min_vol = r.volume
            if max_vol is None or r.volume > max_vol:
                max_vol = r.volume
            if r.volume == 0:
                zero_vol_accepted += 1
            if r.open == 0 or r.high == 0 or r.low == 0 or r.close == 0:
                zero_price_accepted += 1

        if run_spot_checks and res.records:
            pick = res.records[(idx * 37) % len(res.records)]
            try:
                _independent_spot_check(DEFAULT_RAW_DIR, res.source_archive, res.source_format, pick)
            except AssertionError:
                spot_discrepancies += 1
                raise
            spot_checks += 1

        per_archive.append({
            "date": d.isoformat(),
            "format": res.source_format,
            "sha256": res.source_archive_sha256,
            "ok": res.ok,
            "source_rows": res.source_rows,
            "accepted": res.accepted_rows,
            "rejected": res.rejected_rows,
            "excluded": res.excluded_rows,
            "issue_counts": res.issue_counts,
            "record_digest": digest,
        })
        del res

        if track_memory and (idx == 1 or idx % 200 == 0 or idx == len(targets)):
            curr, peak = tracemalloc.get_traced_memory()
            mem_checkpoints.append({
                "archive_index": idx,
                "date": d.isoformat(),
                "retained_mib": round(curr / 1024 / 1024, 2),
                "peak_mib": round(peak / 1024 / 1024, 2),
            })

    elapsed = perf_counter() - t0
    peak_mib = 0.0
    if track_memory:
        _, peak = tracemalloc.get_traced_memory()
        peak_mib = round(peak / 1024 / 1024, 2)
        tracemalloc.stop()

    totals = {
        "archives": len(per_archive),
        "legacy": format_counts["legacy"],
        "udiff": format_counts["udiff"],
        "source_rows": sum(x["source_rows"] for x in per_archive),
        "accepted": sum(x["accepted"] for x in per_archive),
        "rejected": sum(x["rejected"] for x in per_archive),
        "excluded": sum(x["excluded"] for x in per_archive),
        "all_ok": all(x["ok"] for x in per_archive),
    }

    deterministic = {
        "audit_schema_version": AUDIT_SCHEMA_VERSION,
        "canonical_schema_version": CANONICAL_SCHEMA_VERSION,
        "window": {"start": START_DATE.isoformat(), "end": END_DATE.isoformat()},
        "totals": totals,
        "annual": {yr: annual[yr] for yr in sorted(annual)},
        "issue_totals": dict(sorted(issue_totals.items())),
        "series_count": len(series_totals),
        "top_series": dict(series_totals.most_common(15)),
        "identity_observations": {
            "distinct_symbols": len(sym_to_isins),
            "distinct_isins": len(isin_to_syms),
            "distinct_symbol_isin_pairs": len(sym_isin_pairs),
            "symbols_with_multiple_isins": sum(1 for v in sym_to_isins.values() if len(v) > 1),
            "isins_with_multiple_symbols": sum(1 for v in isin_to_syms.values() if len(v) > 1),
            "first_observed_date": first_obs,
            "last_observed_date": last_obs,
            "udiff_instrument_types": dict(sorted(inst_types.items())),
        },
        "financial_summary": {
            "min_price": str(min_price),
            "max_price": str(max_price),
            "min_volume": min_vol,
            "max_volume": max_vol,
            "zero_volume_accepted": zero_vol_accepted,
            "zero_price_accepted": zero_price_accepted,
            "decimal_precision_dist": {str(k): v for k, v in sorted(precision_dist.items())},
            "largest_source_archive": {"rows": largest_src[0], "date": largest_src[1]},
            "largest_accepted_archive": {"rows": largest_acc[0], "date": largest_acc[1]},
        },
        "anomalies_count": len(anomalies),
        "anomalies": anomalies[:200],
        "per_archive": per_archive,
    }
    canon_bytes = json.dumps(deterministic, sort_keys=True, separators=(",", ":")).encode("utf-8")
    content_digest = hashlib.sha256(canon_bytes).hexdigest()

    perf = {
        "elapsed_seconds": round(elapsed, 2),
        "rows_per_second": round(totals["source_rows"] / elapsed, 1) if elapsed > 0 else 0.0,
        "peak_traced_mib": peak_mib,
        "memory_checkpoints": mem_checkpoints,
        "spot_checks": spot_checks,
        "spot_discrepancies": spot_discrepancies,
    }
    return deterministic, content_digest, perf


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_AUDIT_PATH)
    parser.add_argument("--repeat", action="store_true", help="Run a second full pass to verify determinism")
    args = parser.parse_args()

    socket.create_connection = _block_network

    det1, digest1, perf1 = run_pass(run_spot_checks=True, track_memory=True)
    print("PASS1_DIGEST:", digest1, flush=True)
    print("PASS1_TOTALS:", json.dumps(det1["totals"]), flush=True)
    print("PASS1_ANNUAL:", json.dumps(det1["annual"]), flush=True)
    print("PASS1_ISSUES:", json.dumps(det1["issue_totals"]), flush=True)
    print("PASS1_IDENTITY:", json.dumps(det1["identity_observations"]), flush=True)
    print("PASS1_FINANCIAL:", json.dumps(det1["financial_summary"]), flush=True)
    print("PASS1_PERF:", json.dumps(perf1), flush=True)
    print("PASS1_ANOMALIES_COUNT:", det1["anomalies_count"], flush=True)

    repeat_match = None
    digest2 = None
    perf2 = None
    if args.repeat:
        det2, digest2, perf2 = run_pass(run_spot_checks=False, track_memory=False)
        repeat_match = (digest1 == digest2)
        print("PASS2_DIGEST:", digest2, "MATCH:", repeat_match, flush=True)
        print("PASS2_PERF:", json.dumps(perf2), flush=True)
        if not repeat_match:
            print("ERROR: Deterministic repeatability FAILED!", file=sys.stderr)
            return 1

    norm_sha = hashlib.sha256((ROOT / "research/data_pipeline/normalization.py").read_bytes()).hexdigest()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    envelope = {
        "deterministic_content_digest": digest1,
        "normalization_sha256": norm_sha,
        "repeat_digest": digest2,
        "repeat_match": repeat_match,
        "performance": perf1,
        "repeat_performance": perf2,
        "audit": det1,
    }
    args.output.write_text(json.dumps(envelope, indent=2), encoding="utf-8")
    print("WROTE_AUDIT:", str(args.output), "BYTES:", args.output.stat().st_size, flush=True)
    return 0 if det1["totals"]["all_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
