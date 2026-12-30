"""Targeted mutation testing runner for storage.py and export.py (Phase 1C.6.1).

Run from repository root:
    python -B research/tests/storage_mutation_runner.py

Executes each mutant in an isolated temporary workspace copy (never mutating
production files) and classifies outcome as:
  killed | survived | equivalent | invalid | timeout | infrastructure_error
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
VENV_PY = sys.executable


@dataclass(frozen=True)
class Mutant:
    mid: str
    rel_path: str
    target: str
    replacement: str
    desc: str


MUTANTS: tuple[Mutant, ...] = (
    Mutant("S01", "research/data_pipeline/storage.py", "if val < 0:", "if val < -1:", "allow negative decimal"),
    Mutant("S02", "research/data_pipeline/storage.py", "if quant != val:", "if False:", "allow silent decimal rounding"),
    Mutant("S03", "research/data_pipeline/storage.py", 'if abs(quant) >= Decimal("1e14"):', 'if abs(quant) >= Decimal("1e20"):', "weaken decimal128 overflow bound"),
    Mutant("S04", "research/data_pipeline/storage.py", "if type(val) is not int or val < 0 or val > _MAX_INT64:", "if type(val) is not int or val < -1 or val > _MAX_INT64:", "allow negative volume"),
    Mutant("S05", "research/data_pipeline/storage.py", "if r.universe_ticker in _QUARANTINED_TICKERS:", "if False:", "disable quarantine rejection"),
    Mutant("S06", "research/data_pipeline/storage.py", 'if r.corporate_action_coverage != "unknown":', "if False:", "allow unverified CA coverage"),
    Mutant("S07", "research/data_pipeline/storage.py", 'if r.research_readiness != "not_ready":', "if False:", "allow unverified readiness"),
    Mutant("S08", "research/data_pipeline/storage.py", "if key in seen_keys:", "if False:", "allow duplicate (date, ticker) key"),
    Mutant("S09", "research/data_pipeline/storage.py", '        if type(r.trading_date) is not date:\n            raise ValueError(f"invalid trading_date: {r.trading_date!r}")\n        if r.universe_ticker in _QUARANTINED_TICKERS:', '        if False:\n            raise ValueError(f"invalid trading_date: {r.trading_date!r}")\n        if r.universe_ticker in _QUARANTINED_TICKERS:', "skip trading_date type check"),
    Mutant("S10", "research/data_pipeline/storage.py", "if type(r.source_row_number) is not int or r.source_row_number < 1 or r.source_row_number > _MAX_INT64:", "if False:", "skip source_row_number check"),
    Mutant("S11", "research/data_pipeline/storage.py", "if not table.schema.equals(RAW_PRICES_ARROW_SCHEMA, check_metadata=False):", "if False:", "skip Parquet schema check on read"),
    Mutant("S12", "research/data_pipeline/storage.py", "if type(r.raw_valid) is not bool:", "if False:", "skip readiness raw_valid bool check"),
    Mutant("S13", "research/data_pipeline/storage.py", "if key in seen:\n            raise ValueError(f\"duplicate readiness key:", "if False:\n            raise ValueError(f\"duplicate readiness key:", "allow duplicate readiness key"),
    Mutant("S14", "research/data_pipeline/storage.py", "if r.finding_id in seen:", "if False:", "allow duplicate finding_id"),
    Mutant("S15", "research/data_pipeline/storage.py", "if actual_m_sha != ptr[\"manifest_sha256\"]:", "if False:", "skip manifest SHA-256 verification"),
    Mutant("S16", "research/data_pipeline/storage.py", "if len(raw) != info[\"bytes\"]:", "if False:", "skip artifact byte-size check"),
    Mutant("S17", "research/data_pipeline/storage.py", "if got_sha != info[\"sha256\"]:", "if False:", "skip artifact SHA-256 verification"),
    Mutant("S18", "research/data_pipeline/storage.py", "if existing_manifest.is_file() and _sha256_file(existing_manifest) == manifest_sha:", "if True:", "overwrite differing immutable generation"),
    Mutant("S19", "research/data_pipeline/storage.py", "fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)", "fd = os.open(lock_path, os.O_CREAT | os.O_WRONLY)", "disable exclusive publish lock"),
    Mutant("S20", "research/data_pipeline/storage.py", 'if "/" in generation_id or "\\\\" in generation_id or ".." in generation_id or generation_id.startswith("."):', "if False:", "disable unsafe generation_id guard"),
    Mutant("E01", "research/data_pipeline/export.py", 'CONTRACT_1_HEADER = "date,ticker,open,high,low,close,volume"', 'CONTRACT_1_HEADER = "date,symbol,open,high,low,close,volume"', "wrong Contract 1 CSV header"),
    Mutant("E02", "research/data_pipeline/export.py", 's = format(val, "f")', "s = str(val)", "allow scientific notation in CSV"),
    Mutant("E03", "research/data_pipeline/export.py", 'content = ("\\n".join(lines) + "\\n").encode("utf-8")', 'content = ("\\r\\n".join(lines) + "\\r\\n").encode("utf-8")', "emit CRLF instead of LF"),
)


def _run_mutant(m: Mutant, work_root: Path) -> str:
    ws = work_root / m.mid
    if ws.exists():
        shutil.rmtree(ws)
    (ws / "research" / "data_pipeline").mkdir(parents=True)
    (ws / "research" / "tests").mkdir(parents=True)
    for rel in (
        "research/__init__.py",
        "research/data_pipeline/__init__.py",
        "research/data_pipeline/storage.py",
        "research/data_pipeline/export.py",
        "research/tests/test_storage.py",
        "research/tests/test_export.py",
    ):
        src = ROOT / rel
        if src.is_file():
            dst = ws / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

    target_file = ws / m.rel_path
    text = target_file.read_text(encoding="utf-8")
    count = text.count(m.target)
    if count != 1:
        return f"invalid(occurrences={count})"
    target_file.write_text(text.replace(m.target, m.replacement, 1), encoding="utf-8")

    try:
        proc = subprocess.run(
            [VENV_PY, "-B", "-m", "pytest", "-p", "no:cacheprovider", "-q", "-x", "research/tests/test_storage.py", "research/tests/test_export.py"],
            cwd=ws,
            capture_output=True,
            text=True,
            timeout=60,
        )
    except subprocess.TimeoutExpired:
        return "timeout"

    if proc.returncode == 0:
        return "survived"
    if proc.returncode == 1:
        return "killed"
    return f"infrastructure_error(rc={proc.returncode})"


def main() -> int:
    counts: dict[str, int] = {}
    results: list[tuple[str, str, str]] = []
    with tempfile.TemporaryDirectory(prefix="singularity-pq-mut-") as td:
        work_root = Path(td)
        for m in MUTANTS:
            status = _run_mutant(m, work_root)
            bucket = status.split("(")[0]
            counts[bucket] = counts.get(bucket, 0) + 1
            results.append((m.mid, status, m.desc))
            print(f"{m.mid}: {status} — {m.desc}", flush=True)
    print("SUMMARY:", counts, f"total={len(MUTANTS)}", flush=True)
    return 0 if counts.get("killed", 0) == len(MUTANTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
