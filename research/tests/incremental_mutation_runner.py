"""Targeted mutation testing runner for incremental.py (Phase 1C.7).

Run from repository root:
    python -B research/tests/incremental_mutation_runner.py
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
    target: str
    replacement: str
    desc: str


MUTANTS: tuple[Mutant, ...] = (
    Mutant("I01", "if not entry.evidence.strip():", "if False:", "accept calendar entry without evidence"),
    Mutant("I02", 'return ExtensionSessionType.UNKNOWN, "unverified_future_date"', 'return ExtensionSessionType.VERIFIED_TRADING, "unverified_future_date"', "allow unverified future dates"),
    Mutant("I03", "if not dlv.authorization_ref.strip() or not dlv.delivery_provenance.strip():", "if False:", "skip authorization metadata check"),
    Mutant("I04", "if actual_sha.lower() != dlv.expected_sha256.lower():", "if False:", "skip delivery SHA-256 verification"),
    Mutant("I05", "if not val.ok:", "if False:", "skip archive ZIP validation"),
    Mutant("I06", "if not norm.ok:", "if False:", "skip normalization error check"),
    Mutant("I07", "if tkr in QUARANTINED_TICKERS:", "if False:", "disable quarantined ticker exclusion"),
    Mutant("I08", "if conflicts > 0:", "if False:", "allow conflicting observations to pass"),
    Mutant("I09", "if _rows_equal_ohlcv_identity(retro_p[key], cand):", "if True:", "treat conflicting retro row as duplicate"),
    Mutant("I10", "if parent_gen is not None and added_retro == 0 and added_pit == 0 and request.allow_empty_noop:", "if False:", "disable idempotent no-op"),
    Mutant("I11", "if request.dry_run:", "if False:", "publish during dry_run"),
    Mutant("I12", 'if stype not in (ExtensionSessionType.VERIFIED_TRADING, ExtensionSessionType.SPECIAL_SESSION):', "if False:", "bypass calendar gate on update"),
    Mutant("I13", 'if child.is_dir() and child.name.startswith(".staging-"):', 'if child.is_dir() and child.name.startswith(".never-"):', "break staging dir recovery"),
    Mutant("I14", "res_pit = request.identity_registry.resolve(rec.date, \"NSE\", rec.historical_symbol, rec.isin, rec.series, as_of=rec.date)", "res_pit = request.identity_registry.resolve(rec.date, \"NSE\", rec.historical_symbol, rec.isin, rec.series)", "leak future identity into strict_pit"),
    Mutant("I15", "a.close == b.close", "True", "ignore close mismatch in conflict check"),
    Mutant("I16", "a.volume == b.volume", "True", "ignore volume mismatch in conflict check"),
)


def _run_mutant(m: Mutant, work_root: Path) -> str:
    ws = work_root / m.mid
    if ws.exists():
        shutil.rmtree(ws)
    for rel in (
        "research/__init__.py",
        "research/data_pipeline/__init__.py",
        "research/data_pipeline/bhavcopy.py",
        "research/data_pipeline/trading_calendar.py",
        "research/data_pipeline/normalization.py",
        "research/data_pipeline/identity.py",
        "research/data_pipeline/quality.py",
        "research/data_pipeline/storage.py",
        "research/data_pipeline/export.py",
        "research/data_pipeline/incremental.py",
        "research/tests/test_incremental.py",
    ):
        src = ROOT / rel
        if src.is_file():
            dst = ws / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

    tf = ws / "research/data_pipeline/incremental.py"
    text = tf.read_text(encoding="utf-8")
    cnt = text.count(m.target)
    if cnt != 1:
        return f"invalid(occurrences={cnt})"
    tf.write_text(text.replace(m.target, m.replacement, 1), encoding="utf-8")
    try:
        proc = subprocess.run(
            [VENV_PY, "-B", "-m", "pytest", "-p", "no:cacheprovider", "-q", "-x", "research/tests/test_incremental.py"],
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
    with tempfile.TemporaryDirectory(prefix="singularity-inc-mut-") as td:
        work_root = Path(td)
        for m in MUTANTS:
            status = _run_mutant(m, work_root)
            bucket = status.split("(")[0]
            counts[bucket] = counts.get(bucket, 0) + 1
            print(f"{m.mid}: {status} — {m.desc}", flush=True)
    print("SUMMARY:", counts, f"total={len(MUTANTS)}", flush=True)
    return 0 if counts.get("killed", 0) == len(MUTANTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
