"""Reproducible isolated mutation runner for research/data_pipeline/normalization.py.

Run from the repository root:
    python -B research/tests/normalization_mutation_runner.py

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
TARGET_REL = Path("research/data_pipeline/normalization.py")

MUTATIONS: tuple[tuple[str, str, str, str], ...] = (
    # Numeric correctness
    ("N01", "Allow non-ASCII digits in decimal regex", r'_ASCII_DECIMAL_RE = re.compile(r"\A[0-9]+(?:\.[0-9]+)?\Z")', r'_ASCII_DECIMAL_RE = re.compile(r"^\d+(\.\d+)?$")'),
    ("N02", "Allow trailing newline in decimal regex (equivalent after strip())", r'_ASCII_DECIMAL_RE = re.compile(r"\A[0-9]+(?:\.[0-9]+)?\Z")', r'_ASCII_DECIMAL_RE = re.compile(r"^[0-9]+(?:\.[0-9]+)?$")'),
    ("N03", "Bypass decimal max length limit", "if len(text) > _MAX_NUMERIC_LEN:\n        raise ValueError(f\"numeric string too long for {field}\")\n    if not _ASCII_DECIMAL_RE.match(text):", "if False:\n        raise ValueError(f\"numeric string too long for {field}\")\n    if not _ASCII_DECIMAL_RE.match(text):"),
    ("N04", "Bypass decimal overflow check", "if val > _MAX_DECIMAL_ABS:", "if False:"),
    ("N05", "Bypass integer ASCII check", "if not text.isascii() or not text.isdigit():", "if not text.isdigit():"),
    ("N06", "Bypass integer max length limit", "if len(text) > _MAX_NUMERIC_LEN:\n        raise ValueError(f\"numeric string too long for {field}\")\n    if not text.isascii()", "if False:\n        raise ValueError(f\"numeric string too long for {field}\")\n    if not text.isascii()"),
    ("N07", "Bypass integer overflow check", "if val > _MAX_INT_VALUE:", "if False:"),
    ("N08", "Convert parsed decimal to float", "return val\n\n\ndef _parse_non_negative_int", "return Decimal(float(val))\n\n\ndef _parse_non_negative_int"),
    ("N09", "Allow blank required decimal", "if allow_blank:\n            return None\n        raise ValueError(f\"missing {field}\")\n    if len(text) > _MAX_NUMERIC_LEN:\n        raise ValueError(f\"numeric string too long for {field}\")\n    if not _ASCII_DECIMAL_RE", "return None\n        raise ValueError(f\"missing {field}\")\n    if len(text) > _MAX_NUMERIC_LEN:\n        raise ValueError(f\"numeric string too long for {field}\")\n    if not _ASCII_DECIMAL_RE"),
    # Financial invariants
    ("F01", "Disable high < low check", "if high_p < low_p or", "if False or"),
    ("F02", "Disable high < open check", "or high_p < open_p or", "or False or"),
    ("F03", "Disable high < close check", "or high_p < close_p or", "or False or"),
    ("F04", "Disable low > open check", "or low_p > open_p or", "or False or"),
    ("F05", "Disable low > close check", "or low_p > close_p:", "or False:"),
    ("F06", "Reject equal high and low", "if high_p < low_p or", "if high_p <= low_p or"),
    ("F07", "Suppress zero_volume unusual_valid issue", "if volume == 0:", "if False:"),
    ("F08", "Suppress zero_price unusual_valid issue", "elif open_p == 0 or high_p == 0 or low_p == 0 or close_p == 0:", "elif False:"),
    # Historical identity & eligibility
    ("I01", "Strip leading zeros from symbol", 'sym = (row.get("SYMBOL") or "").strip()', 'sym = (row.get("SYMBOL") or "").strip().lstrip("0")'),
    ("I02", "Allow blank symbol", "if not sym:\n        return reject(\"missing_symbol\"", "if False:\n        return reject(\"missing_symbol\""),
    ("I03", "Allow blank series", "if not series:\n        return reject(\"missing_series\"", "if False:\n        return reject(\"missing_series\""),
    ("I04", "Bypass non-EQ exclusion", "if series != _ELIGIBLE_SERIES:", "if False:"),
    ("I05", "Bypass non-STK UDiFF exclusion", "if source_format is ArchiveFormat.UDIFF and inst_type is not None and inst_type != _ELIGIBLE_UDIFF_INST_TYPE:", "if False:"),
    ("I06", "Bypass ISIN validation", "if not isin or not _ISIN_RE.match(isin):", "if False:"),
    ("I07", "Drop UDiFF instrument_id", 'inst_id = (row.get("FinInstrmId") or "").strip() or None', "inst_id = None"),
    ("I08", "Drop UDiFF instrument_type", 'inst_type = (row.get("FinInstrmTp") or "").strip() or None', "inst_type = None"),
    # Duplicate & conflict handling
    ("D01", "Skip conflict check on duplicate key", "if is_conflict:", "if False:"),
    ("D02", "Ignore previous_close in conflict check", "prev.open, prev.high, prev.low, prev.close, prev.volume, prev.previous_close", "prev.open, prev.high, prev.low, prev.close, prev.volume"),
    ("D03", "Keep first row on conflict (first-row-wins)", "del accepted_by_key[key]\n                    conflicted_keys.add(key)\n                    first_rec = first_seen_row[key]\n                    rejected_rows += 2", "conflicted_keys.add(key)\n                    first_rec = first_seen_row[key]\n                    rejected_rows += 1"),
    ("D04", "Ignore third row in conflicted group", "if key in conflicted_keys:", "if False:"),
    ("D05", "Accept exact duplicates instead of rejecting", "rejected_rows += 1\n                    issue_counts[\"duplicate_record\"] += 1", "issue_counts[\"duplicate_record\"] += 1"),
    ("D06", "Drop ISIN from duplicate identity key", "key = (rec.date, rec.historical_symbol, rec.series, rec.isin)", "key = (rec.date, rec.historical_symbol, rec.series)"),
    # Archive integrity & manifest
    ("A01", "Bypass SHA-256 mismatch check", "if expected_sha256 is not None and actual_sha != expected_sha256:", "if False:"),
    ("A02", "Bypass validate_archive failure", "if not val.ok:", "if False:"),
    ("A03", "Bypass manifest trusted status check", "if rec.status not in _TRUSTED_MANIFEST_STATUSES:", "if False:"),
    ("A04", "Bypass manifest missing file check", "if not archive_path.is_file():", "if False:"),
    ("A05", "Bypass manifest file size check", "if rec.file_size is not None and len(data) != rec.file_size:", "if False:"),
    ("A06", "Bypass malformed row width check", "if None in row or any(k is None for k in row):", "if False:"),
    # Accounting, ordering & provenance
    ("P01", "Invert row accounting ok check", "and self.source_rows == self.accepted_rows + self.rejected_rows + self.excluded_rows", "and True"),
    ("P02", "Return ok=True despite fatal_error", "self.fatal_error is None", "True"),
    ("P03", "Skip deterministic output sorting", "accepted_by_key[k] for k in sorted(accepted_by_key)", "accepted_by_key[k] for k in accepted_by_key"),
    ("P04", "Corrupt source_row_number provenance", "source_archive_sha256=source_sha256,\n        source_row_number=row_number,", "source_archive_sha256=source_sha256,\n        source_row_number=0,"),
    ("P05", "Corrupt archive SHA-256 provenance", "source_archive_sha256=source_sha256,", 'source_archive_sha256="0" * 64,'),
    ("P06", "Return exit code 0 on CLI failure", "return 0 if all_ok else 1", "return 0"),
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_one(orig_src: str, mutant: tuple[str, str, str, str] | None = None, timeout: int = 30) -> tuple[str, str, str]:
    mid = mutant[0] if mutant else "control"
    with tempfile.TemporaryDirectory(prefix="norm-mut-") as td:
        root = Path(td)
        for rel in ("research/config", "research/data_pipeline", "research/tests"):
            shutil.copytree(
                ROOT / rel,
                root / rel,
                ignore=shutil.ignore_patterns(
                    "__pycache__",
                    "normalization_mutation_runner.py",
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
                compile(changed, "normalization.py", "exec")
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
                    "research/tests/test_normalization.py",
                    "research/tests/test_normalization_advanced.py",
                    "research/tests/test_normalization_differential.py",
                    "-k", "not test_hyp_ and not test_differential_100k and not test_exhaustive_bounded",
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
