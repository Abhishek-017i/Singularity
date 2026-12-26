"""Regression tests for the isolated mutation harness (exchange/mutation_runner.py)."""

import json
from pathlib import Path
import subprocess
import sys

import pytest

from exchange import mutation_runner as mr


def _write_result(root: Path, files: dict[str, str], pid: int, nodes=None, passed=1, failures=None, errors=None, skips=None):
    payload = {
        "passed": passed,
        "failures": failures or [],
        "errors": errors or [],
        "skips": skips or [],
        "nodes": nodes if nodes is not None else ["exchange/tests/test_sample.py::test_ok"],
        "files": files,
        "pid": str(pid),
    }
    (root / "result.json").write_text(json.dumps(payload), encoding="utf-8")


def _synthetic_mutation(key="T01", before="return 1", after="return 2", file="order_book.py"):
    return mr.Mutation(key=key, description="synthetic mutation", before=before, after=after, file=file)


def test_mutation_apply_exact_replacement_and_line():
    source = "def alpha():\n    return 1\n"
    changed, line = _synthetic_mutation().apply(source)
    assert changed == "def alpha():\n    return 2\n"
    assert line == 2


@pytest.mark.parametrize(
    "before,after",
    [
        ("", "x"),
        ("same", "same"),
        ("missing", "other"),
        ("dup", "x"),
    ],
)
def test_mutation_apply_rejects_invalid_and_ambiguous_sites(before, after):
    source = "dup = 1\ndup = 2\n"
    with pytest.raises(ValueError):
        _synthetic_mutation(before=before, after=after).apply(source)


def test_mutation_apply_rejects_syntax_error():
    source = "def alpha():\n    return 1\n"
    with pytest.raises(SyntaxError):
        _synthetic_mutation(before="return 1", after="return (").apply(source)


def test_catalogue_entries_are_unique_and_valid():
    cat = mr.catalogue()
    keys = [m.key for m in cat]
    assert len(keys) == len(set(keys))
    assert "I07" not in keys
    assert len(cat) == 70
    for m in cat:
        source = (mr.ROOT / "exchange" / m.file).read_text(encoding="utf-8")
        changed, line = m.apply(source)
        assert changed != source
        assert line >= 1


def test_unmodified_control_run_isolated_and_cleaned(monkeypatch):
    captured = {}
    before = mr.checksums(mr.ROOT)

    real_launch = mr.launch

    def spy_launch(root, args, timeout):
        captured["root"] = root
        captured["exists_during"] = root.is_dir()
        return real_launch(root, args, timeout)

    monkeypatch.setattr(mr, "launch", spy_launch)
    row = mr.run_one(None, before, fixtures=None, timeout=30, test="test_parser.py")
    assert row["status"] == "CLEAN"
    assert row["failed"] == 0
    assert row["passed"] > 0
    assert captured["exists_during"] is True
    assert not captured["root"].exists()
    assert mr.checksums(mr.ROOT) == before


def test_killed_mutant_detected_via_focused_test():
    before = mr.checksums(mr.ROOT)
    mutant = next(m for m in mr.catalogue() if m.key == "I04")
    row = mr.run_one(mutant, before, fixtures=None, timeout=30, test="test_parser.py")
    assert row["status"] == "KILLED"
    assert row["failed"] >= 1
    assert "test_parser.py" in row["detector"]
    assert mr.checksums(mr.ROOT) == before


def test_surviving_mutant_detected_on_unrelated_test():
    before = mr.checksums(mr.ROOT)
    mutant = next(m for m in mr.catalogue() if m.key == "I04")
    row = mr.run_one(mutant, before, fixtures=None, timeout=30, test="test_models or test_cancellation")
    assert row["status"] == "SURVIVED"
    assert row["failed"] == 0
    assert mr.checksums(mr.ROOT) == before


def test_infrastructure_failure_not_classified_as_killed(monkeypatch):
    before = mr.checksums(mr.ROOT)
    mutant = next(m for m in mr.catalogue() if m.key == "I04")

    def fake_launch(root, args, timeout):
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        files = {name: str((root / "exchange" / name).resolve()) for name in manifest}
        (root / "proof" / "12345").write_text("\n".join(manifest) + "\n", encoding="utf-8")
        _write_result(
            root,
            files=files,
            pid=12345,
            passed=0,
            failures=[["exchange/tests/test_parser.py::test_x", "ModuleNotFoundError: No module named 'foo'"]],
        )
        return 1, "ModuleNotFoundError: No module named 'foo'"

    monkeypatch.setattr(mr, "launch", fake_launch)
    row = mr.run_one(mutant, before, fixtures=None, timeout=30, preflight_nodes=False)
    assert row["status"] == "INFRASTRUCTURE ERROR"


def test_pytest_log_not_masked_by_clean_fixture_log(monkeypatch, tmp_path):
    before = mr.checksums(mr.ROOT)
    mutant = next(m for m in mr.catalogue() if m.key == "I04")
    fixtures = tmp_path / "fx"
    for case in mr.CASES:
        d = fixtures / case
        d.mkdir(parents=True)
        (d / "orders.txt").write_text("", encoding="utf-8")
        (d / "expected.txt").write_text("", encoding="utf-8")

    calls = []

    def fake_launch(root, args, timeout):
        calls.append(args)
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        files = {name: str((root / "exchange" / name).resolve()) for name in manifest}
        if len(calls) == 1:
            (root / "proof" / "111").write_text("\n".join(manifest) + "\n", encoding="utf-8")
            _write_result(
                root,
                files=files,
                pid=111,
                passed=0,
                failures=[["exchange/tests/test_parser.py::test_x", "AssertionError: boom"]],
            )
            return 1, "WRONG SOURCE detected in pytest worker"
        (root / "proof" / "222").write_text("\n".join(manifest) + "\n", encoding="utf-8")
        return 0, "\n".join(f"PASS fixtures/{c}: byte-identical" for c in mr.CASES) + "\n"

    monkeypatch.setattr(mr, "launch", fake_launch)
    row = mr.run_one(mutant, before, fixtures=fixtures, timeout=30, preflight_nodes=False)
    assert len(calls) == 2
    assert row["status"] == "INFRASTRUCTURE ERROR"


def test_timeout_classified_as_timeout(monkeypatch):
    before = mr.checksums(mr.ROOT)
    mutant = next(m for m in mr.catalogue() if m.key == "I04")

    def fake_launch(root, args, timeout):
        raise subprocess.TimeoutExpired(cmd=args, timeout=timeout)

    monkeypatch.setattr(mr, "launch", fake_launch)
    row = mr.run_one(mutant, before, fixtures=None, timeout=1, preflight_nodes=False)
    assert row["status"] == "TIMEOUT"


def test_preflight_kills_mutant_before_full_suite(monkeypatch):
    before = mr.checksums(mr.ROOT)
    mutant = next(m for m in mr.catalogue() if m.key == "C06")
    calls = []

    real_launch = mr.launch

    def spy_launch(root, args, timeout):
        calls.append(args)
        return real_launch(root, args, timeout)

    monkeypatch.setattr(mr, "launch", spy_launch)
    row = mr.run_one(mutant, before, fixtures=None, timeout=30)
    assert len(calls) == 1
    assert calls[0] == mr.PREFLIGHT_COMMAND
    assert row["status"] == "KILLED"
    assert row["phase"] == "preflight"
    assert "test_cancel_final_order_removes_empty_level" in row["detector"]


def test_preflight_infra_failure_not_classified_as_killed(monkeypatch):
    before = mr.checksums(mr.ROOT)
    mutant = next(m for m in mr.catalogue() if m.key == "C06")

    def fake_launch(root, args, timeout):
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        files = {name: str((root / "exchange" / name).resolve()) for name in manifest}
        (root / "proof" / "12345").write_text("\n".join(manifest) + "\n", encoding="utf-8")
        _write_result(
            root,
            files=files,
            pid=12345,
            passed=0,
            failures=[["exchange/tests/test_mutation_preflight.py::t", "ImportError: boom"]],
        )
        return 1, "ImportError: boom"

    monkeypatch.setattr(mr, "launch", fake_launch)
    row = mr.run_one(mutant, before, fixtures=None, timeout=30)
    assert row["status"] == "INFRASTRUCTURE ERROR"


def test_wrong_source_origin_rejected_by_evaluate(tmp_path):
    pkg = tmp_path / "exchange"
    pkg.mkdir()
    proof = tmp_path / "proof"
    proof.mkdir()
    manifest = {}
    for name in mr.SOURCES:
        path = pkg / name
        path.write_text("# ok\n", encoding="utf-8")
        manifest[name] = mr.digest(path)
    (proof / "99").write_text("\n".join(manifest) + "\n", encoding="utf-8")
    report = {
        "passed": 1,
        "failures": [],
        "errors": [],
        "skips": [],
        "nodes": ["t::a"],
        "files": {name: str((mr.ROOT / "exchange" / name).resolve()) for name in manifest},
        "pid": "99",
    }
    with pytest.raises(RuntimeError, match="unexpected origin"):
        mr.evaluate(tmp_path, manifest, 0, report, ["t::a"])


def test_wrong_source_audit_marker_rejected_by_evaluate(tmp_path):
    pkg = tmp_path / "exchange"
    pkg.mkdir()
    proof = tmp_path / "proof"
    proof.mkdir()
    manifest = {}
    for name in mr.SOURCES:
        path = pkg / name
        path.write_text("# ok\n", encoding="utf-8")
        manifest[name] = mr.digest(path)
    (proof / "99").write_text("\n".join(manifest) + "\nWRONG SOURCE\n", encoding="utf-8")
    report = {
        "passed": 1,
        "failures": [],
        "errors": [],
        "skips": [],
        "nodes": ["t::a"],
        "files": {name: str((pkg / name).resolve()) for name in manifest},
        "pid": "99",
    }
    with pytest.raises(RuntimeError, match="incomplete source proof"):
        mr.evaluate(tmp_path, manifest, 0, report, ["t::a"])


def test_launch_timeout_cleans_up_subprocess(tmp_path):
    with pytest.raises(subprocess.TimeoutExpired):
        mr.launch(tmp_path, ["-c", "import time; time.sleep(10)"], timeout=0.3)


def test_evaluate_normalizes_ephemeral_mock_memory_ids(tmp_path):
    pkg = tmp_path / "exchange"
    pkg.mkdir()
    proof = tmp_path / "proof"
    proof.mkdir()
    manifest = {}
    for name in mr.SOURCES:
        path = pkg / name
        path.write_text("# ok\n", encoding="utf-8")
        manifest[name] = mr.digest(path)
    (proof / "99").write_text("\n".join(manifest) + "\n", encoding="utf-8")
    control_nodes = ["exchange/tests/test_adversarial.py::t[<Mock spec='OrderType' id='111'>]"]
    worker_nodes = ["exchange/tests/test_adversarial.py::t[<Mock spec='OrderType' id='999999'>]"]
    report = {
        "passed": 1,
        "failures": [],
        "errors": [],
        "skips": [],
        "nodes": worker_nodes,
        "files": {name: str((pkg / name).resolve()) for name in manifest},
        "pid": "99",
    }
    assert mr.evaluate(tmp_path, manifest, 0, report, control_nodes) == 1
    with pytest.raises(RuntimeError, match="collection differs from control"):
        mr.evaluate(tmp_path, manifest, 0, report, ["exchange/tests/test_other.py::t"])


def test_summarize_mutation_score_and_incomplete_reporting():
    rows = [
        {"status": "KILLED"},
        {"status": "KILLED"},
        {"status": "SURVIVED"},
        {"status": "TIMEOUT"},
        {"status": "INFRASTRUCTURE ERROR"},
    ]
    summary = mr.summarize(rows, expected_total=7, elapsed=1.2345)
    assert summary["total"] == 7
    assert summary["completed"] == 5
    assert summary["incomplete"] == 2
    assert summary["counts"] == {"KILLED": 2, "SURVIVED": 1, "TIMEOUT": 1, "INFRASTRUCTURE ERROR": 1}
    assert summary["score"] == pytest.approx(200 / 3)
    assert summary["elapsed"] == 1.234
