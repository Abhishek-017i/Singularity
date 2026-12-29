"""Reproducible standalone stress and performance runner for research/data_pipeline/identity.py.

Run from repository root:
    python -B research/tests/identity_stress_runner.py --mode all
"""

from __future__ import annotations

import argparse
from datetime import date, timedelta
import sys
from time import perf_counter
import tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from research.data_pipeline.identity import (
    EventType,
    EvidenceRef,
    EvidenceStatus,
    IdentityMapping,
    IdentityRegistry,
    IdentityTransition,
)


_REF = (EvidenceRef(source_id="STRESS-1", description="Synthetic stress"),)


def _synth_isin(n: int) -> str:
    body = f"IN{n:09d}"
    expanded = "".join(str(ord(c) - 55) if "A" <= c <= "Z" else c for c in body)
    total = 0
    for i, ch in enumerate(reversed(expanded)):
        d = int(ch)
        if i % 2 == 0:
            d *= 2
            d = d - 9 if d > 9 else d
        total += d
    return f"{body}{(10 - (total % 10)) % 10}"


def bench_construction() -> None:
    for n in (60, 500, 3_000, 10_000):
        maps = [
            IdentityMapping(
                f"SEC_{i}", f"S{i}", "NSE", f"S{i}", _synth_isin(i),
                date(2021, 1, 1), date(2025, 12, 31), "EQ",
                EventType.INITIAL_OBSERVATION, EvidenceStatus.VERIFIED, _REF, date(2021, 1, 1),
            )
            for i in range(n)
        ]
        tracemalloc.start()
        t0 = perf_counter()
        reg = IdentityRegistry(maps)
        dt = perf_counter() - t0
        curr, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        assert len(reg.mappings) == n
        print(f"BUILD n={n:5d} | t={dt:.3f}s | retained_mib={curr/1024/1024:.2f} | peak_mib={peak/1024/1024:.2f}", flush=True)


def bench_deep_chains() -> None:
    for length in (10, 100, 500, 1_000):
        base = date(2000, 1, 1)
        isins = [_synth_isin(i) for i in range(length + 1)]
        maps = []
        trs = []
        for i in range(length + 1):
            vf = base + timedelta(days=i * 2)
            vt = vf + timedelta(days=1)
            ev = EventType.INITIAL_OBSERVATION if i == 0 else EventType.ISIN_REPLACEMENT
            maps.append(IdentityMapping("SEC_CHAIN", "CH", "NSE", "CH", isins[i], vf, vt, "EQ", ev, EvidenceStatus.VERIFIED, _REF, vf))
            if i > 0:
                trs.append(IdentityTransition("SEC_CHAIN", isins[i - 1], isins[i], vf, EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _REF, vf))
        t0 = perf_counter()
        reg = IdentityRegistry(maps, transitions=trs)
        dt = perf_counter() - t0
        assert len(reg.transitions) == length
        # Confirm late cycle is caught without RecursionError
        bad_tr = IdentityTransition("SEC_CHAIN", isins[-1], isins[0], base + timedelta(days=(length + 2) * 2), EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _REF)
        caught = False
        try:
            IdentityRegistry(maps, transitions=trs + [bad_tr])
        except ValueError as exc:
            caught = "cyclic" in str(exc)
        assert caught
        print(f"CHAIN len={length:4d} | t={dt:.3f}s | cycle_caught={caught}", flush=True)


def bench_resolution_throughput() -> None:
    maps = [
        IdentityMapping(
            f"SEC_{i}", f"S{i}", "NSE", f"S{i}", _synth_isin(i),
            date(2021, 1, 1), date(2025, 12, 31), "EQ",
            EventType.INITIAL_OBSERVATION, EvidenceStatus.VERIFIED, _REF, date(2021, 1, 1),
            availability_date=date(2021, 1, 1),
        )
        for i in range(60)
    ]
    isins = [_synth_isin(i) for i in range(60)]
    reg = IdentityRegistry(maps)
    qd = date(2024, 7, 8)
    for total in (10_000, 100_000, 1_000_000):
        t0 = perf_counter()
        resolved = 0
        for k in range(total):
            idx = k % 60
            r = reg.resolve(qd, "NSE", f"S{idx}", isins[idx], "EQ", as_of=qd, strict_pit=True)
            if r.security_id is not None:
                resolved += 1
        dt = perf_counter() - t0
        assert resolved == total
        print(f"RESOLVE n={total:7d} | t={dt:.3f}s | rps={total/dt:,.0f}", flush=True)


def bench_five_year_and_stream() -> None:
    isins = [_synth_isin(i) for i in range(60)]
    maps = [
        IdentityMapping(
            f"SEC_{i}", f"S{i}", "NSE", f"S{i}", isins[i],
            date(2021, 1, 1), date(2025, 12, 31), "EQ",
            EventType.INITIAL_OBSERVATION, EvidenceStatus.VERIFIED, _REF, date(2021, 1, 1),
            availability_date=date(2021, 1, 1),
        )
        for i in range(60)
    ]
    reg = IdentityRegistry(maps)
    qd = date(2024, 7, 8)

    # E2: 60 securities x 1,240 sessions = 74,400 observations
    t0 = perf_counter()
    eq_ok = non_eq = missing = 0
    for s in range(1_240):
        for i in range(60):
            if (s + i) % 50 == 0:
                r = reg.resolve(qd, "NSE", f"S{i}", isins[i], "BE", as_of=qd)
                non_eq += int(r.eligibility.value == "ineligible_non_eq")
            elif (s + i) % 97 == 0:
                r = reg.resolve(qd, "NSE", f"S{i}", None, "EQ", as_of=qd)
                missing += int(r.security_id is None)
            else:
                r = reg.resolve(qd, "NSE", f"S{i}", isins[i], "EQ", as_of=qd)
                eq_ok += int(r.security_id is not None)
    dt = perf_counter() - t0
    assert eq_ok + non_eq + missing == 74_400
    print(f"FIVE_YEAR n=74400 | eq_ok={eq_ok} non_eq={non_eq} missing={missing} | t={dt:.3f}s | rps={74400/dt:,.0f}", flush=True)

    # E3: 2,274,816 streamed observations (bounded memory)
    target = 2_274_816
    tracemalloc.start()
    t0 = perf_counter()
    resolved = 0
    for k in range(target):
        i = k % 60
        r = reg.resolve(qd, "NSE", f"S{i}", isins[i], "EQ", as_of=qd)
        if r.security_id is not None:
            resolved += 1
    dt = perf_counter() - t0
    curr, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert resolved == target
    print(f"STREAM_2M n={target} | resolved={resolved} | t={dt:.2f}s | rps={target/dt:,.0f} | retained_mib={curr/1024/1024:.2f} | peak_mib={peak/1024/1024:.2f}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("build", "chain", "resolve", "stream", "all"), default="all")
    args = parser.parse_args()
    if args.mode in ("build", "all"):
        bench_construction()
    if args.mode in ("chain", "all"):
        bench_deep_chains()
    if args.mode in ("resolve", "all"):
        bench_resolution_throughput()
    if args.mode in ("stream", "all"):
        bench_five_year_and_stream()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
