"""Read-only historical security identity investigation runner (2021-2025).

Run from repository root:
    python -B research/tests/historical_identity_investigation_runner.py

Never modifies raw archives, manifest.json, universe.csv, or production code.
Streams archives sequentially with bounded memory and blocks network access.
"""

from __future__ import annotations

from collections import Counter, defaultdict
import csv
from datetime import date
import io
import json
from pathlib import Path
import socket
import sys
from time import perf_counter
import zipfile

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from research.data_pipeline.bhavcopy import DEFAULT_RAW_DIR, ManifestStore
from research.data_pipeline.normalization import normalize_date_from_manifest
from research.data_pipeline.trading_calendar import TradingCalendar


UNIVERSE_CSV = ROOT / "research" / "config" / "universe.csv"
DEFAULT_OUT = DEFAULT_RAW_DIR.parent / "audit" / "historical_identity_investigation_2021_2025.json"
START_DATE = date(2021, 1, 1)
END_DATE = date(2025, 12, 31)

CASE_SYMBOLS = frozenset({"ZOMATO", "ETERNAL", "ADANIGAS", "ATGL", "MINDAIND", "UNOMINDA", "LTI", "LTIM", "LTM", "TECHNOE"})


def _block_network(*args, **kwargs):
    raise RuntimeError("Network access forbidden during identity investigation")


def _load_universe() -> list[dict[str, str]]:
    with UNIVERSE_CSV.open("r", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _scan_non_eq_for_targets(
    raw_dir: Path,
    archive_path: str,
    source_format: str,
    target_syms: set[str],
    target_isins: set[str],
) -> list[tuple[str, str, str]]:
    """Read-only scan of non-EQ rows matching target symbols or ISINs."""
    hits: list[tuple[str, str, str]] = []
    with zipfile.ZipFile(raw_dir / archive_path, "r") as zf:
        raw_text = zf.read(zf.namelist()[0]).decode("utf-8-sig")
    reader = csv.DictReader(raw_text.splitlines())
    if source_format == "legacy":
        for row in reader:
            srs = (row.get("SERIES") or "").strip()
            if srs == "EQ":
                continue
            sym = (row.get("SYMBOL") or "").strip()
            isin = (row.get("ISIN") or "").strip()
            if sym in target_syms or isin in target_isins:
                hits.append((sym, isin, srs))
    else:
        for row in reader:
            srs = (row.get("SctySrs") or "").strip()
            if srs == "EQ":
                continue
            sym = (row.get("TckrSymb") or "").strip()
            isin = (row.get("ISIN") or "").strip()
            if sym in target_syms or isin in target_isins:
                hits.append((sym, isin, srs))
    return hits


def main() -> int:
    socket.create_connection = _block_network
    t0 = perf_counter()

    universe = _load_universe()
    u_isins = {u["isin"] for u in universe}
    u_tickers = {u["ticker"] for u in universe}
    target_syms = u_tickers | CASE_SYMBOLS

    cal = TradingCalendar.from_json()
    store = ManifestStore(DEFAULT_RAW_DIR / "manifest.json")
    store.load()
    targets = cal.expected_trading_sessions(START_DATE, END_DATE)
    total_sessions = len(targets)

    # Global accepted-record relationship stats
    sym_to_isins: dict[str, set[str]] = defaultdict(set)
    isin_to_syms: dict[str, set[str]] = defaultdict(set)
    pair_first_last: dict[tuple[str, str], list[str]] = {}
    pair_counts: Counter[tuple[str, str]] = Counter()

    # Track per-ISIN and per-symbol EQ observations for universe + case studies
    isin_eq_dates: dict[str, list[str]] = defaultdict(list)
    isin_eq_syms: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    sym_eq_isins: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))

    # Non-EQ observations for universe + case studies
    non_eq_by_isin: dict[str, Counter[str]] = defaultdict(Counter)
    non_eq_by_sym: dict[str, Counter[str]] = defaultdict(Counter)
    non_eq_dates_by_sym: dict[str, list[tuple[str, str, str]]] = defaultdict(list)

    for d in targets:
        ds = d.isoformat()
        res = normalize_date_from_manifest(d, raw_dir=DEFAULT_RAW_DIR, manifest=store, calendar=cal)
        assert res.ok
        for r in res.records:
            sym_to_isins[r.historical_symbol].add(r.isin)
            isin_to_syms[r.isin].add(r.historical_symbol)
            pair = (r.historical_symbol, r.isin)
            pair_counts[pair] += 1
            if pair not in pair_first_last:
                pair_first_last[pair] = [ds, ds]
            else:
                pair_first_last[pair][1] = ds
            if r.isin in u_isins:
                isin_eq_dates[r.isin].append(ds)
                isin_eq_syms[r.isin][r.historical_symbol].append(ds)
            if r.historical_symbol in target_syms:
                sym_eq_isins[r.historical_symbol][r.isin].append(ds)
        # Inspect excluded non-EQ rows only when archive actually had excluded rows
        if res.excluded_rows > 0:
            for sym, isin, srs in _scan_non_eq_for_targets(
                DEFAULT_RAW_DIR, res.source_archive, res.source_format, target_syms, u_isins
            ):
                if isin in u_isins:
                    non_eq_by_isin[isin][srs] += 1
                if sym in target_syms:
                    non_eq_by_sym[sym][srs] += 1
                    if sym in CASE_SYMBOLS:
                        non_eq_dates_by_sym[sym].append((ds, isin, srs))
        del res

    # Global relationship distribution
    one_to_one = sum(
        1 for sym, isins in sym_to_isins.items()
        if len(isins) == 1 and len(isin_to_syms[next(iter(isins))]) == 1
    )
    global_stats = {
        "total_expected_sessions": total_sessions,
        "distinct_symbols": len(sym_to_isins),
        "distinct_isins": len(isin_to_syms),
        "distinct_symbol_isin_pairs": len(pair_counts),
        "symbols_with_multiple_isins": sum(1 for v in sym_to_isins.values() if len(v) > 1),
        "isins_with_multiple_symbols": sum(1 for v in isin_to_syms.values() if len(v) > 1),
        "strict_one_to_one_symbols": one_to_one,
    }

    # Build 60-stock coverage report
    session_idx = {d.isoformat(): i for i, d in enumerate(targets)}
    stock_reports: list[dict] = []
    for u in universe:
        tkr = u["ticker"]
        isin = u["isin"]
        eq_dates = sorted(set(isin_eq_dates.get(isin, [])))
        syms_for_isin = {
            s: {"first": min(ds), "last": max(ds), "sessions": len(set(ds))}
            for s, ds in sorted(isin_eq_syms.get(isin, {}).items())
        }
        alt_isins_for_tkr = {
            i: {"first": min(ds), "last": max(ds), "sessions": len(set(ds))}
            for i, ds in sorted(sym_eq_isins.get(tkr, {}).items())
            if i != isin
        }
        first_eq = eq_dates[0] if eq_dates else None
        last_eq = eq_dates[-1] if eq_dates else None
        missing_full = total_sessions - len(eq_dates)
        missing_internal = 0
        if first_eq and last_eq:
            span = session_idx[last_eq] - session_idx[first_eq] + 1
            missing_internal = span - len(eq_dates)
        stock_reports.append({
            "ticker": tkr,
            "cap_group": u["market_cap_group"],
            "isin": isin,
            "eq_sessions_by_isin": len(eq_dates),
            "first_eq_date": first_eq,
            "last_eq_date": last_eq,
            "missing_full_window": missing_full,
            "missing_internal": missing_internal,
            "symbols_sharing_isin": syms_for_isin,
            "other_isins_sharing_ticker": alt_isins_for_tkr,
            "non_eq_by_isin": dict(sorted(non_eq_by_isin.get(isin, {}).items())),
            "non_eq_by_ticker": dict(sorted(non_eq_by_sym.get(tkr, {}).items())),
        })

    # Case studies
    case_reports = {}
    for sym in sorted(CASE_SYMBOLS):
        eq_map = {
            i: {"first": min(ds), "last": max(ds), "sessions": len(set(ds))}
            for i, ds in sorted(sym_eq_isins.get(sym, {}).items())
        }
        neq_series = dict(sorted(non_eq_by_sym.get(sym, {}).items()))
        neq_samples = non_eq_dates_by_sym.get(sym, [])
        case_reports[sym] = {
            "eq_isins": eq_map,
            "non_eq_series_counts": neq_series,
            "non_eq_first": neq_samples[0] if neq_samples else None,
            "non_eq_last": neq_samples[-1] if neq_samples else None,
        }

    out = {
        "global_stats": global_stats,
        "elapsed_seconds": round(perf_counter() - t0, 2),
        "stock_reports": stock_reports,
        "case_studies": case_reports,
    }
    DEFAULT_OUT.parent.mkdir(parents=True, exist_ok=True)
    DEFAULT_OUT.write_text(json.dumps(out, indent=2), encoding="utf-8")

    print("GLOBAL_STATS:", json.dumps(global_stats), flush=True)
    print("ELAPSED:", out["elapsed_seconds"], "s", flush=True)
    print("FULL_COVERAGE_STOCKS:", sum(1 for s in stock_reports if s["missing_full_window"] == 0), "/ 60", flush=True)
    print("MULTI_SYMBOL_ISIN_STOCKS:", [s["ticker"] for s in stock_reports if len(s["symbols_sharing_isin"]) > 1], flush=True)
    print("ALT_ISIN_TICKER_STOCKS:", [s["ticker"] for s in stock_reports if s["other_isins_sharing_ticker"]], flush=True)
    print("NON_EQ_ISIN_STOCKS:", [s["ticker"] for s in stock_reports if s["non_eq_by_isin"]], flush=True)
    print("WROTE:", str(DEFAULT_OUT), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
