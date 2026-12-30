"""Reproducible isolated mutation runner for research/data_pipeline/identity.py.

Run from repository root:
    python -B research/tests/identity_mutation_runner.py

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
TARGET_REL = Path("research/data_pipeline/identity.py")

MUTATIONS: tuple[tuple[str, str, str, str], ...] = (
    # A. Input validation
    ("V01", "Bypass ISIN check digit", "if int(isin[11]) != expected_check:", "if False:"),
    ("V02", "Bypass ISIN format regex", "if type(isin) is not str or not _ISIN_FORMAT_RE.match(isin):", "if False:"),
    ("V03", "Allow datetime subclass as date", "if type(value) is date:", "if isinstance(value, date):"),
    ("V04", "Bypass ISO date format regex", "if not _ISO_DATE_RE.match(value):", "if False:"),
    ("V05", "Bypass control character check", "if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):", "if False:"),
    ("V06", "Bypass duplicate JSON key check", "if key in result:", "if False:"),
    ("V07", "Bypass schema_version check", "if type(version) is not int or version != IDENTITY_SCHEMA_VERSION:", "if False:"),
    ("V08", "Bypass security_id format check", 'if type(self.security_id) is not str or not _SECURITY_ID_RE.match(self.security_id):\n            raise ValueError(f"invalid security_id: {self.security_id!r}")\n        _require_non_empty_str(self.universe_ticker', 'if False:\n            raise ValueError(f"invalid security_id: {self.security_id!r}")\n        _require_non_empty_str(self.universe_ticker'),
    # B. Temporal boundaries
    ("T01", "Make valid_from exclusive", "if trading_date < self.valid_from:", "if trading_date <= self.valid_from:"),
    ("T02", "Make valid_to exclusive", "if self.valid_to is not None and trading_date > self.valid_to:", "if self.valid_to is not None and trading_date >= self.valid_to:"),
    ("T03", "Allow reversed validity interval", "if self.valid_to is not None and self.valid_from > self.valid_to:", "if False:"),
    ("T04", "Break overlap start check", "if a.valid_to is not None and b.valid_from > a.valid_to:", "if a.valid_to is not None and b.valid_from >= a.valid_to:"),
    ("T05", "Bypass exact duplicate mapping check", "if exact in seen_exact:", "if False:"),
    ("T06", "Bypass overlapping mapping check", "for prev in by_hist_key.get(hk, ()):", "for prev in ():"),
    # C. Security ownership
    ("O01", "Bypass conflicting ISIN ownership", "if prev.security_id != m.security_id and _intervals_overlap(prev, m):", "if False:"),
    ("O02", "Include trading_series in ownership key", "ei = (m.exchange, m.historical_isin)", "ei = (m.exchange, m.historical_isin, m.trading_series)"),
    ("O03", "Drop exchange from ownership key", "ei = (m.exchange, m.historical_isin)", "ei = (m.historical_isin,)"),
    # D. Transition continuity
    ("C01", "Allow identical predecessor and successor ISIN", "if self.predecessor_isin == self.successor_isin:", "if False:"),
    ("C02", "Bypass transition event_type check", "if not isinstance(self.event_type, EventType) or self.event_type.value not in _CROSS_ISIN_EVENT_TYPES:", "if False:"),
    ("C03", "Allow verified transition without evidence_refs", 'if self.evidence_status is EvidenceStatus.VERIFIED and len(self.evidence_refs) == 0:\n            raise ValueError("verified identity transitions require at least one evidence_ref")', 'if False:\n            raise ValueError("verified identity transitions require at least one evidence_ref")'),
    ("C04", "Bypass mandatory transition records check", "if not sec_trs:", "if False:"),
    ("C05", "Bypass out-of-security ISIN transition check", "if tr.predecessor_isin not in distinct_isins or tr.successor_isin not in distinct_isins:", "if False:"),
    ("C06", "Allow unverified transition link", "if tr.evidence_status is EvidenceStatus.VERIFIED:\n                        verified_edges.setdefault", "if True:\n                        verified_edges.setdefault"),
    ("C07", "Bypass effective_date match on transition", "if tr.successor_isin in earliest_by_isin and tr.effective_date != earliest_by_isin[tr.successor_isin]:", "if False:"),
    ("C08", "Bypass disconnected chain check", "if missing_links:", "if False:"),
    ("C09", "Bypass cycle detection", "if visited_count != len(in_deg):", "if False:"),
    ("C10", "Bypass contradictory successor check", "if tr.successor_isin in seen_succ and seen_succ[tr.successor_isin] != tr.predecessor_isin:", "if False:"),
    ("C11", "Bypass unverified cross-ISIN mapping check", "if unverified:", "if False:"),
    ("C12", "Bypass cross-ISIN transition event_type check on mapping", "if not has_transition:", "if False:"),
    # E. Point-in-time behavior
    ("P01", "Treat unknown availability as available", "def is_available_as_of(self, as_of: date) -> bool:\n        if self.availability_date is None:\n            return False\n        return self.availability_date <= as_of\n\n\ndef _intervals_overlap", "def is_available_as_of(self, as_of: date) -> bool:\n        if self.availability_date is None:\n            return True\n        return self.availability_date <= as_of\n\n\ndef _intervals_overlap"),
    ("P02", "Make availability_date exclusive", "def is_available_as_of(self, as_of: date) -> bool:\n        if self.availability_date is None:\n            return False\n        return self.availability_date <= as_of\n\n\n@dataclass", "def is_available_as_of(self, as_of: date) -> bool:\n        if self.availability_date is None:\n            return False\n        return self.availability_date < as_of\n\n\n@dataclass"),
    ("P03", "Disable strict_pit pre-filter", "if (strict_pit and as_of is not None)", "if False"),
    ("P04", "Leak unavailable candidate IDs in EVIDENCE_UNAVAILABLE", 'if not available:\n                # Never leak unavailable/future security_ids in point-in-time mode.\n                return IdentityResolution(\n                    status=ResolutionStatus.EVIDENCE_UNAVAILABLE,\n                    eligibility=elig,\n                    trading_date=trading_date,\n                    exchange=ex,\n                    historical_symbol=sym,\n                    historical_isin=isin,\n                    trading_series=srs,\n                    security_id=None,\n                    universe_ticker=None,\n                    matched_mapping=None,\n                    candidate_security_ids=(),', 'if not available:\n                # Never leak unavailable/future security_ids in point-in-time mode.\n                return IdentityResolution(\n                    status=ResolutionStatus.EVIDENCE_UNAVAILABLE,\n                    eligibility=elig,\n                    trading_date=trading_date,\n                    exchange=ex,\n                    historical_symbol=sym,\n                    historical_isin=isin,\n                    trading_series=srs,\n                    security_id=None,\n                    universe_ticker=None,\n                    matched_mapping=None,\n                    candidate_security_ids=(in_window[0].security_id,),'),
    ("P05", "Bypass as_of filter on sym_other_isin", "and (as_of is None or m.is_available_as_of(as_of))", "and True"),
    ("P06", "Disable strict_pit default", "strict_pit: bool = True,", "strict_pit: bool = False,"),
    ("P07", "Allow future observation (trading_date > as_of)", "if strict_pit and as_of is not None and trading_date > as_of:", "if False:"),
    ("P08", "Bypass transition-level PIT availability check", "if match.historical_isin not in seen_i:", "if False:"),
    ("P09", "Ignore transition availability_date in PIT graph", "and tr.is_available_as_of(as_of):", "and True:"),
    # F. Resolution & eligibility
    ("R01", "Mark non-EQ as eligible", "elig = EligibilityStatus.ELIGIBLE_EQ if srs == _ELIGIBLE_SERIES else EligibilityStatus.INELIGIBLE_NON_EQ", "elig = EligibilityStatus.ELIGIBLE_EQ"),
    ("R02", "Allow missing ISIN to continue", 'if historical_isin is None or not str(historical_isin).strip():', "if False:"),
    ("R03", "Return RESOLVED for conflicting evidence", "if match.evidence_status is EvidenceStatus.CONFLICTING:", "if False:"),
    ("R04", "Return RESOLVED for unverified evidence", "if match.evidence_status is not EvidenceStatus.VERIFIED:", "if False:"),
    ("R05", "Drop exchange from exact_key_all", "if m.exchange == ex\n            and m.historical_symbol == sym", "if True\n            and m.historical_symbol == sym"),
    ("R06", "Drop historical_symbol from exact_key_all", "and m.historical_symbol == sym\n            and m.historical_isin == isin", "and True\n            and m.historical_isin == isin"),
    ("R07", "Drop trading_series from exact_key_all", "and m.historical_isin == isin\n            and m.trading_series == srs", "and m.historical_isin == isin\n            and True"),
    ("R08", "Suppress symbol_matches_different_isin conflict", "if sym_other_isin:", "if False:"),
    # G. Determinism & verified-evidence rule
    ("D01", "Allow verified mapping without evidence_refs", 'if self.evidence_status is EvidenceStatus.VERIFIED and len(self.evidence_refs) == 0:\n            raise ValueError("verified identity mappings require at least one evidence_ref")', 'if False:\n            raise ValueError("verified identity mappings require at least one evidence_ref")'),
    ("D02", "Disable registry deterministic sorting", "ordered = tuple(\n            sorted(\n                mappings,\n                key=lambda m: (\n                    m.exchange,\n                    m.historical_symbol,\n                    m.historical_isin,\n                    m.trading_series,\n                    m.valid_from,\n                    m.valid_to or date.max,\n                    m.security_id,\n                    m.evidence_status.value,\n                ),\n            )\n        )", "ordered = tuple(mappings)"),
    ("J01", "Ignore transitions container type check in JSON loader", "if type(raw_transitions) is not list:", "if False:"),
    ("J02", "Drop transitions when returning from JSON loader", "return cls(parsed, transitions=parsed_transitions)", "return cls(parsed)"),
    ("J03", "Ignore transition element dict check in JSON loader", 'if type(item) is not dict:\n                raise ValueError(f"transition[{idx}] must be an object")', 'if False:\n                raise ValueError(f"transition[{idx}] must be an object")'),
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_one(orig_src: str, mutant: tuple[str, str, str, str] | None = None, timeout: int = 30) -> tuple[str, str, str]:
    mid = mutant[0] if mutant else "control"
    with tempfile.TemporaryDirectory(prefix="id-mut-") as td:
        root = Path(td)
        for rel in ("research/config", "research/data_pipeline", "research/tests"):
            shutil.copytree(
                ROOT / rel,
                root / rel,
                ignore=shutil.ignore_patterns(
                    "__pycache__",
                    "identity_mutation_runner.py",
                    "normalization_mutation_runner.py",
                    "bhavcopy_mutation_runner.py",
                    "calendar_mutation_runner.py",
                ),
            )
        if mutant is not None:
            _, _, before, after = mutant
            if orig_src.count(before) != 1:
                return mid, "INVALID", f"anchor count={orig_src.count(before)}"
            changed = orig_src.replace(before, after, 1)
            try:
                compile(changed, "identity.py", "exec")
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
                    "research/tests/test_identity.py",
                    "research/tests/test_identity_config.py",
                    "research/tests/test_identity_advanced.py",
                    "research/tests/test_identity_exhaustive.py",
                    "research/tests/test_identity_differential.py",
                    "-k", "not test_differential_100k and not test_differential_10k",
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
