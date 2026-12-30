"""Reproducible isolated mutation runner for research/data_pipeline/bhavcopy.py.

Run from the repository root:
    python -B research/tests/bhavcopy_mutation_runner.py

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
TARGET_REL = Path("research/data_pipeline/bhavcopy.py")

MUTATIONS: tuple[tuple[str, str, str, str], ...] = (
    # Source routing
    ("R01", "Shift UDiFF transition off by one", "if target_date < UDIFF_TRANSITION_DATE:", "if target_date <= UDIFF_TRANSITION_DATE:"),
    ("R02", "Invert legacy/UDiFF branch", "if target_date < UDIFF_TRANSITION_DATE:", "if target_date > UDIFF_TRANSITION_DATE:"),
    ("R03", "Drop leading zero in legacy day", "{target_date.day:02d}{mon}", "{target_date.day}{mon}"),
    # Network security
    ("N01", "Allow HTTP downgrade", 'if parsed.scheme != "https":', "if False:"),
    ("N02", "Allow unapproved hosts", "if parsed.hostname not in APPROVED_HOSTS:", "if False:"),
    ("N03", "Allow embedded credentials", "if parsed.username is not None or parsed.password is not None:", "if False:"),
    ("N04", "Allow unexpected ports", "if port not in (None, 443):", "if False:"),
    ("N05", "Ignore redirect Location check", "if not location:", "if False:"),
    ("N06", "Allow single redirect hop only", "for _ in range(MAX_REDIRECTS + 1):", "for _ in range(1):"),
    # Retry & rate limiting
    ("T01", "Disable Retry-After integer parsing", "if text.isdigit():", "if False:"),
    ("T02", "Allow extreme Retry-After sleep", "if ra is not None and ra > MAX_RETRY_AFTER_SLEEP:", "if False:"),
    ("T03", "Ignore HTTP 403 access denial deferral", "if consecutive_denials >= self.max_access_denials:", "if False:"),
    ("T04", "Treat HTTP 404 as retryable", '"http_404",\n                        "Archive not found (HTTP 404); not proof of market closure",\n                        False,', '"http_404",\n                        "Archive not found (HTTP 404); not proof of market closure",\n                        True,'),
    ("T05", "Skip retry on HTTP 5xx/429", "if http_status in RETRYABLE_HTTP_STATUSES:", "if False:"),
    ("T06", "Allow negative/NaN min_interval", "not math.isfinite(min_interval) or min_interval < 0", "False"),
    # Archive validation
    ("A01", "Ignore empty payload", "if not data:", "if False:"),
    ("A02", "Ignore HTML/JSON error body", 'if stripped.startswith((b"<!doctype", b"<html", b"{", b"[")):', "if False:"),
    ("A03", "Ignore ZIP signature check", 'if data[:4] != b"PK\\x03\\x04":', "if False:"),
    ("A04", "Ignore multiple ZIP members", "if len(infos) != 1:", "if False:"),
    ("A05", "Ignore unsafe member path", "if not _is_safe_member_name(info.filename):", "if False:"),
    ("A06", "Ignore encrypted member flag", "if info.flag_bits & 0x1:", "if False:"),
    ("A07", "Ignore compression ratio limit", "if ratio > max_compression_ratio:", "if False:"),
    ("A08", "Ignore compressed size limit", "if len(data) > max_compressed_bytes:", "if False:"),
    ("A09", "Ignore uncompressed size limit", "if info.file_size > max_uncompressed_bytes:", "if False:"),
    # CSV validation
    ("V01", "Ignore duplicate CSV columns", "if len(stripped_nonempty) != len(set(stripped_nonempty)):", "if False:"),
    ("V02", "Ignore missing required columns", "if missing:", "if False:"),
    ("V03", "Ignore trading date mismatch", "if parsed_dt != target_date:", "if False:"),
    ("V04", "Ignore empty data rows", "if row_count == 0:", "if False:"),
    ("V05", "Wrong malformed_csv code on header csv.Error", 'return ArchiveValidation(False, "malformed_csv", f"CSV header parsing failed: {exc}")', 'return ArchiveValidation(False, "schema_error", f"CSV header parsing failed: {exc}")'),
    ("V06", "Wrong malformed_csv code on row csv.Error", 'return ArchiveValidation(False, "malformed_csv", f"CSV parsing failed: {exc}")', 'return ArchiveValidation(False, "date_mismatch", f"CSV parsing failed: {exc}")'),
    # Filesystem, manifest, concurrency, CLI
    ("F01", "Ignore Content-Length mismatch", "if not cl_text.isdigit() or int(cl_text) != len(body):", "if False:"),
    ("F02", "Ignore duplicate manifest JSON keys", "if key in result:", "if False:"),
    ("F03", "Ignore unsafe manifest archive_path", "if not _is_safe_relative_archive_path(rec.archive_path):", "if False:"),
    ("F04", "Return exit code 0 on CLI failure", "return 0 if summary.ok else 1", "return 0"),
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_one(orig_src: str, mutant: tuple[str, str, str, str] | None = None, timeout: int = 30) -> tuple[str, str, str]:
    mid = mutant[0] if mutant else "control"
    with tempfile.TemporaryDirectory(prefix="bhav-mut-") as td:
        root = Path(td)
        for rel in ("research/config", "research/data_pipeline", "research/tests"):
            shutil.copytree(
                ROOT / rel,
                root / rel,
                ignore=shutil.ignore_patterns(
                    "__pycache__",
                    "bhavcopy_mutation_runner.py",
                    "calendar_mutation_runner.py",
                    "test_calendar_properties.py",
                    "test_bhavcopy_closure.py",
                ),
            )
        if mutant is not None:
            _, _, before, after = mutant
            if orig_src.count(before) != 1:
                return mid, "INVALID", f"anchor count={orig_src.count(before)}"
            changed = orig_src.replace(before, after, 1)
            try:
                compile(changed, "bhavcopy.py", "exec")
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
                    "research/tests/test_bhavcopy.py",
                    "research/tests/test_bhavcopy_advanced.py",
                    "-k", "not test_hyp_ and not test_differential_100k",
                    "-q", "-x", "--tb=line",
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
