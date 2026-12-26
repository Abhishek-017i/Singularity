"""Reproducible isolated mutation runner for research/data_pipeline/trading_calendar.py.

Run from the repository root:
    python -B research/tests/calendar_mutation_runner.py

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
TARGET_REL = Path("research/data_pipeline/trading_calendar.py")

MUTATIONS: tuple[tuple[str, str, str, str], ...] = (
    ("M01", "Reversed range check disabled", "if start > end:", "if start < end and False:"),
    ("M02", "Off-by-one upper bound", "self.supported_start <= session_date <= self.supported_end", "self.supported_start <= session_date < self.supported_end"),
    ("M03", "Weekend includes Friday", "if session_date.weekday() >= 5:", "if session_date.weekday() >= 4:"),
    ("M04", "Ignore holiday overrides", "if override is not None:", "if False:"),
    ("M05", "Ignore special session in is_trading", "return self in (SessionType.REGULAR_TRADING, SessionType.SPECIAL_TRADING)", "return self in (SessionType.REGULAR_TRADING,)"),
    ("M06", "Swap weekend before override", "override = self._overrides.get(session_date)\n        if override is not None:", "if session_date.weekday() >= 5:\n            return CalendarDay(session_date=session_date, classification=SessionType.WEEKEND_CLOSURE, description='Weekend closure', evidence_status='calendar_rule', bhavcopy_status=bhavcopy_status)\n        override = self._overrides.get(session_date)\n        if override is not None:"),
    ("M07", "Remove duplicate detection", "if entry.session_date in self._overrides:", "if False:"),
    ("M08", "Remove evidence_status validation", "if entry.evidence_status not in VALID_EVIDENCE_STATUSES:", "if False:"),
    ("M09", "Allow datetime subclass as date", "if type(value) is not date:", "if not isinstance(value, date):"),
    ("M10", "Previous session goes forward", "current = session_date - timedelta(days=1)", "current = session_date + timedelta(days=1)"),
    ("M11", "Next session goes backward", "current = session_date + timedelta(days=1)", "current = session_date - timedelta(days=1)"),
    ("M12", "Exclude end date in range", "while current <= end:", "while current < end:"),
    ("M13", "Hide UNKNOWN in unresolved_dates", "if self.classify(d).classification is SessionType.UNKNOWN", "if False"),
    ("M14", "Treat HTTP_404 as OK on trading day", "BhavCopyStatus.HTTP_404,\n", ""),
    ("M15", "Treat NOT_CHECKED as missing on trading day", "BhavCopyStatus.MISSING,", "BhavCopyStatus.MISSING,\n                    BhavCopyStatus.NOT_CHECKED,"),
    ("M16", "Wrong expected_bhavcopy_count", "expected_bhavcopy_count=c[SessionType.REGULAR_TRADING] + c[SessionType.SPECIAL_TRADING]", "expected_bhavcopy_count=c[SessionType.REGULAR_TRADING]"),
    ("M17", "Skip duplicate JSON key rejection", "if key in result:", "if False:"),
    ("M18", "Skip schema_version check", "if type(version) is not int or version != SUPPORTED_SCHEMA_VERSION:", "if False:"),
    ("M19", "Skip BhavCopyStatus type check in reconcile", "if type(v) is not BhavCopyStatus:", "if False:"),
    ("M20", "Skip provenance date validation", "if allow_year_month and _YEAR_MONTH_RE.match(value):", "if True:"),
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_one(orig_src: str, mutant: tuple[str, str, str, str] | None = None, timeout: int = 20) -> tuple[str, str, str]:
    mid = mutant[0] if mutant else "control"
    with tempfile.TemporaryDirectory(prefix="cal-mut-") as td:
        root = Path(td)
        for rel in ("research/config", "research/data_pipeline", "research/tests"):
            shutil.copytree(ROOT / rel, root / rel, ignore=shutil.ignore_patterns("__pycache__", "calendar_mutation_runner.py", "test_calendar_properties.py"))
        if mutant is not None:
            _, _, before, after = mutant
            if orig_src.count(before) != 1:
                return mid, "INVALID", f"anchor count={orig_src.count(before)}"
            changed = orig_src.replace(before, after, 1)
            try:
                compile(changed, "trading_calendar.py", "exec")
            except SyntaxError as exc:
                return mid, "INVALID", f"SyntaxError: {exc}"
            (root / TARGET_REL).write_text(changed, encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "PYTEST"))}
        env.update(PYTHONPATH=str(root), PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")
        t0 = perf_counter()
        try:
            proc = subprocess.run(
                [sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider", "research/tests/test_calendar.py", "-q", "-x", "--tb=line"],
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
    for mut in MUTATIONS:
        res = run_one(orig_src, mut)
        counts[res[1]] += 1
        print("MUTANT:", res, "-", mut[1], flush=True)
    after_sha = _sha256(src_path)
    print("SUMMARY:", dict(counts), "TOTAL:", len(MUTATIONS), flush=True)
    print("SHA256_UNCHANGED:", before_sha == after_sha, before_sha, flush=True)
    if before_sha != after_sha:
        return 3
    return 0 if counts["KILLED"] == len(MUTATIONS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
