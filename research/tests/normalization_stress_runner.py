"""Reproducible standalone differential, stress, and streaming runner for normalization.py.

Run from repository root:
    python -B research/tests/normalization_stress_runner.py --mode all
    python -B research/tests/normalization_stress_runner.py --mode diff
    python -B research/tests/normalization_stress_runner.py --mode stress
    python -B research/tests/normalization_stress_runner.py --mode stream

Kept separate from fast pytest discovery because the 3M-row streaming run takes ~9 min.
"""

from __future__ import annotations

import argparse
from datetime import date
import io
import sys
from time import perf_counter
import tracemalloc
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from research.data_pipeline.bhavcopy import ArchiveFormat, LEGACY_REQUIRED_COLUMNS, UDIFF_REQUIRED_COLUMNS
from research.data_pipeline import normalization as nm
from research.tests.support.reference_normalizer import ref_normalize_archive_bytes


_LEG_HDR = ",".join(LEGACY_REQUIRED_COLUMNS) + ",PREVCLOSE,TOTTRDVAL,TOTALTRADES,\n"
_UDF_HDR = ",".join(UDIFF_REQUIRED_COLUMNS) + ",PrvsClsgPric,FinInstrmId,FinInstrmTp,TtlTrfVal,TtlNbOfTxsExctd\n"


def _mkzip(text: str) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr("data.csv", text.encode("utf-8"))
    return b.getvalue()


def run_diff_100k() -> int:
    t0 = perf_counter()
    archives = src_rows = field_comps = acc_rows = rej_rows = exc_rows = 0
    for i in range(100):
        fmt = ArchiveFormat.LEGACY if i % 2 == 0 else ArchiveFormat.UDIFF
        td = date(2024, 7, 5) if fmt is ArchiveFormat.LEGACY else date(2024, 7, 8)
        lines = [_LEG_HDR if fmt is ArchiveFormat.LEGACY else _UDF_HDR]
        for r in range(1000):
            sym = f"S{r:04d}"
            isin = f"INE{r:04d}A0101"
            kind = r % 20
            base = 100 + (r % 500)
            o, h, l, c, v, pv = base, base + 5, base - 3, base + 2, 100 + r, base - 1
            srs = "EQ" if kind != 1 else "BE"
            itp = "BND" if (kind == 2 and fmt is ArchiveFormat.UDIFF) else "STK"
            if kind == 3:
                h = base - 10
            if kind == 4:
                o = "NaN"
            if kind == 5:
                v = "0"
            if kind == 6:
                isin = "BAD"
            if fmt is ArchiveFormat.LEGACY:
                lines.append(f"{sym},{srs},{o},{h},{l},{c},{v},05-JUL-2024,{isin},{pv},1000,10,\n")
            else:
                lines.append(f"2024-07-08,{sym},{srs},{o},{h},{l},{c},{v},{isin},{pv},{r},{itp},1000,10\n")
        data = _mkzip("".join(lines))
        prod = nm.normalize_archive_bytes(data, td, fmt, f"d_{i}.zip")
        ref = ref_normalize_archive_bytes(data, td, fmt.value, f"d_{i}.zip")
        assert prod.ok == ref.ok
        assert (prod.source_rows, prod.accepted_rows, prod.rejected_rows, prod.excluded_rows) == (
            ref.source_rows, ref.accepted_rows, ref.rejected_rows, ref.excluded_rows
        )
        assert prod.issue_counts == ref.issue_counts
        for pr, rr in zip(prod.records, ref.records):
            assert (
                pr.date, pr.historical_symbol, pr.series, pr.isin,
                pr.open, pr.high, pr.low, pr.close, pr.volume, pr.previous_close,
                pr.source_format, pr.source_archive, pr.source_archive_sha256,
                pr.source_row_number, pr.instrument_id, pr.instrument_type,
                pr.traded_value, pr.total_trades,
            ) == (
                rr.date, rr.historical_symbol, rr.series, rr.isin,
                rr.open, rr.high, rr.low, rr.close, rr.volume, rr.previous_close,
                rr.source_format, rr.source_archive, rr.source_archive_sha256,
                rr.source_row_number, rr.instrument_id, rr.instrument_type,
                rr.traded_value, rr.total_trades,
            )
            field_comps += 18
        archives += 1
        src_rows += prod.source_rows
        acc_rows += prod.accepted_rows
        rej_rows += prod.rejected_rows
        exc_rows += prod.excluded_rows
    dt = perf_counter() - t0
    print(f"DIFF_100K: archives={archives} src_rows={src_rows} acc={acc_rows} rej={rej_rows} exc={exc_rows} field_comparisons={field_comps} discrepancies=0 elapsed={dt:.2f}s", flush=True)
    return 0


def run_stress() -> int:
    for n in (1_000, 10_000, 50_000, 100_000):
        lines = [_UDF_HDR]
        for r in range(n):
            sym = f"S{r:06d}"
            isin = f"INE{r % 10000:04d}A0101"
            base = 100 + (r % 500)
            srs = "BE" if r % 10 == 0 else "EQ"
            h = base - 5 if r % 25 == 1 else base + 5
            lines.append(f"2024-07-08,{sym},{srs},{base}.25,{h}.50,{base-3}.00,{base+2}.75,{100+r},{isin},{base-1}.00,{r},STK,100000.00,10\n")
        payload = _mkzip("".join(lines))
        tracemalloc.start()
        t0 = perf_counter()
        res = nm.normalize_archive_bytes(payload, date(2024, 7, 8), ArchiveFormat.UDIFF, f"stress_{n}.zip")
        dt = perf_counter() - t0
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        assert res.ok
        print(f"STRESS n={n:6d} | acc={res.accepted_rows:6d} | rej={res.rejected_rows:5d} | exc={res.excluded_rows:5d} | issues={len(res.issues):5d} | t={dt:.3f}s | rps={n/dt:,.0f} | peak_mib={peak/1024/1024:.2f}", flush=True)
    return 0


def run_stream_3m() -> int:
    lines = [_UDF_HDR]
    for r in range(2420):
        srs = "BE" if r % 5 == 0 else "EQ"
        lines.append(f"2024-07-08,S{r:04d},{srs},100.00,105.00,99.00,102.00,{100+r},INE{r:04d}A0101,100.00,{r},STK,10000.00,10\n")
    payload = _mkzip("".join(lines))
    tracemalloc.start()
    t0 = perf_counter()
    tot_src = tot_acc = tot_rej = tot_exc = 0
    for i in range(1240):
        res = nm.normalize_archive_bytes(payload, date(2024, 7, 8), ArchiveFormat.UDIFF, f"s_{i:04d}.zip")
        assert res.ok
        tot_src += res.source_rows
        tot_acc += res.accepted_rows
        tot_rej += res.rejected_rows
        tot_exc += res.excluded_rows
        del res
        if i in (0, 99, 619, 1239):
            curr, peak = tracemalloc.get_traced_memory()
            print(f"STREAM checkpoint={i+1:4d}/1240 curr_mib={curr/1024/1024:.2f} peak_mib={peak/1024/1024:.2f}", flush=True)
    dt = perf_counter() - t0
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    print(f"STREAM_TOTAL: archives=1240 src_rows={tot_src} acc={tot_acc} rej={tot_rej} exc={tot_exc} peak_mib={peak/1024/1024:.2f} elapsed={dt:.2f}s rps={tot_src/dt:,.0f}", flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("diff", "stress", "stream", "all"), default="diff")
    args = parser.parse_args()
    if args.mode in ("diff", "all"):
        run_diff_100k()
    if args.mode in ("stress", "all"):
        run_stress()
    if args.mode in ("stream", "all"):
        run_stream_3m()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
