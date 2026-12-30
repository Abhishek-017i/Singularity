"""Reproducible isolated mutation runner for research/data_pipeline/quality.py.

Run from repository root:
    python -B research/tests/quality_mutation_runner.py

Never modifies production files; runs each mutant inside a fresh TemporaryDirectory.
"""

from __future__ import annotations

from collections import Counter
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from time import perf_counter


ROOT = Path(__file__).resolve().parents[2]
TARGET_REL = Path("research/data_pipeline/quality.py")

MUTATIONS: tuple[tuple[str, str, str, str], ...] = (
    # Structural & OHLCV rules
    ("Q01", "Allow non-date trading_date", "if type(obs.trading_date) is not date:", "if False:"),
    ("Q02", "Allow blank historical_symbol", "if not isinstance(obs.historical_symbol, str) or not obs.historical_symbol.strip():", "if False:"),
    ("Q03", "Allow blank provenance", "if not isinstance(obs.provenance, str) or not obs.provenance.strip():", "if False:"),
    ("Q04", "Allow non-Decimal or non-finite price", "if type(px) is not Decimal or not px.is_finite():", "if False:"),
    ("Q05", "Allow zero price instead of strictly positive", "elif px <= 0:", "elif px < 0:"),
    ("Q06", "Bypass high < low check", "if obs.high < obs.low or obs.high < obs.open or obs.high < obs.close:", "if obs.high < obs.open or obs.high < obs.close:"),
    ("Q07", "Bypass high < open check", "if obs.high < obs.low or obs.high < obs.open or obs.high < obs.close:", "if obs.high < obs.low or obs.high < obs.close:"),
    ("Q08", "Bypass low > open check", "if obs.low > obs.open or obs.low > obs.close:", "if obs.low > obs.close:"),
    ("Q09", "Bypass low > close check", "if obs.low > obs.open or obs.low > obs.close:", "if obs.low > obs.open:"),
    ("Q10", "Allow negative or non-int volume", "if type(obs.volume) is not int or obs.volume < 0:", "if False:"),
    # Threshold validation
    ("Q11", "Allow non-positive price thresholds", "if self.extreme_return_abs <= 0 or self.extreme_gap_abs <= 0 or self.unusual_range_ratio <= 0:", "if False:"),
    ("Q12", "Allow volume_spike_multiple <= 1", "if self.volume_spike_multiple <= 1:", "if False:"),
    ("Q13", "Allow invalid window/run thresholds", "if self.min_volume_history < 1 or self.unchanged_close_run < 2 or self.zero_volume_run < 1:", "if False:"),
    # Causal anomaly detection
    ("Q14", "Ignore contiguous_session flag", "if prev_c is not None and contiguous_session and prev_c > 0:", "if prev_c is not None and prev_c > 0:"),
    ("Q15", "Disable extreme_close_return threshold", "if abs(ret) >= th.extreme_return_abs:", "if False:"),
    ("Q16", "Disable extreme_overnight_gap threshold", "if abs(gap) >= th.extreme_gap_abs:", "if False:"),
    ("Q17", "Disable unusual_intraday_range threshold", "if rng_ratio >= th.unusual_range_ratio:", "if False:"),
    ("Q18", "Disable volume_spike threshold", "if med > 0 and Decimal(obs.volume) >= med * th.volume_spike_multiple:", "if False:"),
    ("Q19", "Disable repeated_unchanged_close flag", "if self._unchanged_run[security_id] >= th.unchanged_close_run:", "if False:"),
    ("Q20", "Disable zero_volume_run flag", "if self._zero_vol_run[security_id] >= th.zero_volume_run:", "if False:"),
    # Five-dimension readiness & digest
    ("Q21", "Misclassify non-EQ adjustment eligibility", 'elif trading_series is not None and trading_series != "EQ":', "elif False:"),
    ("Q22", "Disable deterministic key sorting in digest", "json.dumps(summary, sort_keys=True,", "json.dumps(summary, sort_keys=False,"),
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_one(orig_src: str, mutant: tuple[str, str, str, str] | None = None, timeout: int = 30) -> tuple[str, str, str]:
    mid = mutant[0] if mutant else "control"
    with tempfile.TemporaryDirectory(prefix="qual-mut-") as td:
        root = Path(td)
        for rel in ("research/data_pipeline", "research/tests"):
            shutil.copytree(
                ROOT / rel,
                root / rel,
                ignore=shutil.ignore_patterns(
                    "__pycache__",
                    "quality_mutation_runner.py",
                    "identity_mutation_runner.py",
                    "normalization_mutation_runner.py",
                    "bhavcopy_mutation_runner.py",
                    "calendar_mutation_runner.py",
                    "corporate_action_mutations.py",
                ),
            )
        if mutant is not None:
            _, _, before, after = mutant
            if orig_src.count(before) != 1:
                return mid, "INVALID", f"anchor count={orig_src.count(before)}"
            changed = orig_src.replace(before, after, 1)
            try:
                compile(changed, "quality.py", "exec")
            except SyntaxError as exc:
                return mid, "INVALID", f"SyntaxError: {exc}"
            (root / TARGET_REL).write_text(changed, encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "PYTEST"))}
        env.update(PYTHONPATH=str(root), PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")
        t0 = perf_counter()
        try:
            proc = subprocess.run(
                [
                    sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider",
                    "research/tests/test_quality.py", "-q", "-x", "--tb=line",
                ],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            dt = perf_counter() - t0
            if proc.returncode == 0:
                return mid, ("SURVIVED" if mutant else "CLEAN"), f"{dt:.2f}s"
            if proc.returncode == 1:
                return mid, ("KILLED" if mutant else "INFRASTRUCTURE ERROR"), f"{dt:.2f}s rc=1"
            return mid, "INFRASTRUCTURE ERROR", f"{dt:.2f}s rc={proc.returncode}"
        except subprocess.TimeoutExpired:
            return mid, "TIMEOUT", f">{timeout}s"


def main() -> int:
    src_path = ROOT / TARGET_REL
    before_sha = _sha256(src_path)
    orig_src = src_path.read_text(encoding="utf-8")
    control = run_one(orig_src, None)
    print("CONTROL:", control, flush=True)
    if control[1] != "CLEAN":
        return 2
    counts: Counter[str] = Counter()
    survivors: list[str] = []
    for mut in MUTATIONS:
        res = run_one(orig_src, mut)
        counts[res[1]] += 1
        if res[1] != "KILLED":
            survivors.append(f"{res[0]}({res[1]})")
        print("MUTANT:", res, "-", mut[1], flush=True)
    after_sha = _sha256(src_path)
    print("SUMMARY:", dict(counts), "TOTAL:", len(MUTATIONS), flush=True)
    if survivors:
        print("NON_KILLED:", survivors, flush=True)
    print("SHA256_UNCHANGED:", before_sha == after_sha, before_sha, flush=True)
    if before_sha != after_sha:
        return 3
    return 0 if counts["KILLED"] == len(MUTATIONS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
