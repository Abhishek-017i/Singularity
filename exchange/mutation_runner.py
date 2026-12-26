"""Isolated, one-site mutation experiments for the Week 1 exchange.

Run from the repository root. The campaign is opt-in; no campaign starts on import.
"""

import argparse
from collections import Counter
import signal
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter


ROOT = Path(__file__).resolve().parents[1]
SOURCES = ("models.py", "order_book.py", "parser.py", "book.py")
CASES = ("", "tests/empty", "tests/no_cross", "tests/fifo", "tests/levels", "tests/cancel", "tests/sweep")
COMMAND = ["-B", "-m", "pytest", "exchange/tests", "-q", "-p", "probe", "-p", "no:cacheprovider", "--tb=line"]
PREFLIGHT_COMMAND = ["-B", "-m", "pytest", "exchange/tests/test_mutation_preflight.py", "-q", "-p", "probe", "-p", "no:cacheprovider", "--tb=line"]
PREFLIGHT_MODULES = ("models.py", "order_book.py")
CATEGORIES = {"P": "Priority", "Q": "Quantity", "L": "Lifecycle", "C": "Cancellation",
              "V": "Validation", "S": "Integrity", "I": "Parser", "O": "Output"}


@dataclass(frozen=True)
class Mutation:
    key: str
    description: str
    before: str
    after: str
    file: str = "order_book.py"

    def apply(self, source: str) -> tuple[str, int]:
        """Fail closed on source drift, ambiguous anchors, no-ops or invalid syntax."""
        if not self.before or self.before == self.after or source.count(self.before) != 1:
            raise ValueError(f"{self.key}: expected exactly one distinct replacement site")
        changed = source.replace(self.before, self.after, 1)
        compile(changed, self.file, "exec")
        return changed, source[:source.index(self.before)].count("\n") + 1


def catalogue():
    m = Mutation
    return [
        m("P01", "Choose lowest bid", "max(self._bids,", "min(self._bids,"),
        m("P02", "Choose highest ask", "min(self._asks,", "max(self._asks,"),
        m("P03", "Insert new maker at FIFO head", "queue.append(order.order_id)", "queue.appendleft(order.order_id)"),
        m("P04", "Give last maker priority only on a market sweep", "queue = opposite[price]",
          "queue = opposite[price]\n            if incoming.order_type is OrderType.MARKET:\n                queue.reverse()"),
        m("P05", "Execute crossing limits at taker price", "resting.price, quantity))",
          "incoming.price or resting.price, quantity))"),
        m("P06", "Exclude equal buy limit", "buying and price > incoming.price", "buying and price >= incoming.price"),
        m("P07", "Ignore sell price floor", "not buying and price < incoming.price", "not buying and False"),
        m("P08", "Return after one trade", "        return trades", "                return trades\n        return trades"),
        m("P09", "Skip best ask during a multi-price buy", "price = best_price()",
          "price = sorted(opposite)[1] if buying and len(opposite) > 1 else best_price()"),
        m("P10", "Move partially filled maker to tail", "resting.remaining_quantity -= quantity",
          "resting.remaining_quantity -= quantity\n                    queue.rotate(-1)"),

        m("Q01", "Overfill with the larger balance", "quantity = min(", "quantity = max("),
        m("Q02", "Report one extra share", "resting.price, quantity))", "resting.price, quantity + 1))"),
        m("Q03", "Leave partial maker undebited", "resting.remaining_quantity -= quantity", "pass"),
        m("Q04", "Leave incoming balance unchanged on maker exhaustion", "incoming.remaining_quantity -= quantity",
          "if quantity < resting.remaining_quantity:\n                    incoming.remaining_quantity -= quantity"),
        m("Q05", "Debit partial maker twice", "resting.remaining_quantity -= quantity",
          "resting.remaining_quantity -= 2 * quantity"),
        m("Q06", "Emit a zero-share execution for a one-share fill", "resting.price, quantity))",
          "resting.price, 0 if quantity == 1 else quantity))"),
        m("Q07", "Discard incoming unmatched limit remainder after a fill", "if incoming.remaining_quantity == 0:",
          "if trades and order_type is OrderType.LIMIT:\n            incoming.remaining_quantity = 0\n        if incoming.remaining_quantity == 0:"),
        m("Q08", "Leave expired shares outstanding", "incoming.remaining_quantity = 0\n            incoming.status = OrderStatus.EXPIRED",
          "incoming.status = OrderStatus.EXPIRED"),

        m("L01", "Rest unfilled market remainder", "elif order_type is OrderType.LIMIT:", "elif incoming.remaining_quantity:"),
        m("L02", "Report original market size on partial expiry", "expired = incoming.remaining_quantity", "expired = quantity"),
        m("L03", "Omit expired quantity from API result", "incoming.remaining_quantity, expired\n",
          "incoming.remaining_quantity, 0\n"),
        m("L04", "Mark partially consumed maker filled", "resting.remaining_quantity -= quantity",
          "resting.remaining_quantity -= quantity\n                    resting.status = OrderStatus.FILLED"),
        m("L05", "Mark completed taker resting", "incoming.status = OrderStatus.FILLED", "incoming.status = OrderStatus.RESTING"),
        m("L06", "Leave accepted expired market pending", "incoming.status = OrderStatus.EXPIRED", "incoming.status = OrderStatus.PENDING"),
        m("L07", "Allow a cancelled record with positive remainder to requeue", "order.status is not OrderStatus.PENDING or",
          "order.status not in (OrderStatus.PENDING, OrderStatus.CANCELLED) or"),
        m("L08", "Return a mutable trade sequence", "tuple(trades)", "trades"),
        m("L09", "Allow fill record mutation", "@dataclass(frozen=True)\nclass Trade:", "@dataclass\nclass Trade:", "models.py"),

        m("C01", "Accept cancellation of filled record", "if order is None or order.status is not OrderStatus.RESTING:",
          "if order is not None and order.status is OrderStatus.FILLED:\n            return CancellationResult(order_id, 0)\n        if order is None or order.status is not OrderStatus.RESTING:"),
        m("C02", "Accept a repeated cancellation", "if order is None or order.status is not OrderStatus.RESTING:",
          "if order is not None and order.status is OrderStatus.CANCELLED:\n            return CancellationResult(order_id, 0)\n        if order is None or order.status is not OrderStatus.RESTING:"),
        m("C03", "Always remove head on cancel", "queue.remove(order_id)", "queue.popleft()"),
        m("C04", "Report zero cancelled shares", "CancellationResult(order_id, removed)", "CancellationResult(order_id, 0)"),
        m("C05", "Retain cancelled ID in deque", "queue.remove(order_id)", "pass"),
        m("C06", "Leave empty level after cancellation", "self._remove_empty_level(order.side, order.price)\n        order.remaining_quantity", "order.remaining_quantity"),
        m("C07", "Drop live siblings on cancellation", "queue.remove(order_id)", "queue.clear()"),
        m("C08", "Preserve outstanding shares on cancelled record", "order.remaining_quantity = 0\n        order.status = OrderStatus.CANCELLED", "order.status = OrderStatus.CANCELLED"),

        m("V01", "Permit duplicate active ID", "if order_id in self._seen_ids:", "if order_id in self._seen_ids and order_id not in self._queued_ids:"),
        m("V02", "Release completed taker ID", "incoming.status = OrderStatus.FILLED",
          "incoming.status = OrderStatus.FILLED\n            self._seen_ids.remove(order_id)"),
        m("V03", "Allow zero submission quantity", "type(quantity) is not int or quantity <= 0", "type(quantity) is not int or quantity < 0"),
        m("V04", "Allow negative submission quantity", "type(quantity) is not int or quantity <= 0", "type(quantity) is not int or quantity == 0"),
        m("V05", "Allow zero limit price through registration", "OrderType.LIMIT and price <= 0", "OrderType.LIMIT and price < 0"),
        m("V06", "Permit nonzero market price", "if order_type is OrderType.MARKET and price != 0:", "if order_type is OrderType.MARKET and price < 0:"),
        m("V07", "Permit Boolean quantities", "type(quantity) is not int", "not isinstance(quantity, int)"),
        m("V08", "Accept floating prices", "if type(price) is not int:\n            raise ValueError(\"Price must be an integer\")",
          "if type(price) not in (int, float):\n            raise ValueError(\"Price must be an integer\")"),
        m("V09", "Accept side impersonation", "type(side) is not Side", "not isinstance(side, Side)"),
        m("V10", "Reserve ID before validating terms", "if type(order_type) is not OrderType:", "self._seen_ids.add(order_id)\n        if type(order_type) is not OrderType:"),
        m("V11", "Consume sequence on duplicate rejection", "if order_id in self._seen_ids:",
          "if order_id in self._seen_ids:\n            self._next_arrival_sequence += 1"),

        m("S01", "Expose live single record", "return replace(record) if record is not None else None", "return record"),
        m("S02", "Share bid deques with snapshot", "queue.copy() for price, queue in self._bids.items()", "queue for price, queue in self._bids.items()"),
        m("S03", "Share authoritative registry records", "key: replace(order)", "key: order"),
        m("S04", "Bypass queued-ID guard for insertion", "if order.order_id in self._queued_ids:", "if False:"),
        m("S05", "Enqueue a second copy on insertion", "queue.append(order.order_id)", "queue.extend((order.order_id, order.order_id))"),
        m("S06", "Keep stale membership after fill", "self._queued_ids.remove(order.order_id)", "pass"),
        m("S07", "Expose the live accepted-ID set", "return frozenset(self._seen_ids)", "return self._seen_ids"),
        m("S08", "Accept an equal but detached pending order", "if self._orders.get(order.order_id) is not order:\n            raise ValueError(\"Order must be the registered record\")\n        if order.order_id in",
          "if self._orders.get(order.order_id) != order:\n            raise ValueError(\"Order must be the registered record\")\n        if order.order_id in"),

        m("I01", "Treat unknown command as limit", 'if command not in ("L", "M") or',
          'if command not in ("L", "M", "X"):\n        command = "L"\n    if command not in ("L", "M") or', "parser.py"),
        m("I02", "Allow underscore-separated integers", "token.isdecimal()", 'token.replace("_", "").isdecimal()', "parser.py"),
        m("I03", "Treat an unknown side as a sell", 'raise ParseError(key, "invalid side")', 'side = "S"', "parser.py"),
        m("I04", "Ignore valid cancellation commands", "return Cancellation(key)", "return None", "parser.py"),
        m("I05", "Accept non-ASCII decimal digits", "token.isascii() and token.isdecimal()", "token.isdecimal()", "parser.py"),
        m("I06", "Allow trailing cancellation fields", 'if command == "X" and not args:', 'if command == "X":', "parser.py"),
        m("I08", "Strip leading zeros from numeric-looking IDs", "command, key, *args = fields", 'command, key, *args = fields\n    key = key.lstrip("0") or "0"', "parser.py"),

        m("O01", "Drop engine rejection", 'print(f"REJECT {command.order_id}")', "pass", "book.py"),
        m("O02", "Drop fills from output", "for t in result.trades", "for t in ()", "book.py"),
        m("O03", "Reverse final OPEN order", "for order in book.orders.values():", "for order in reversed(book.orders.values()):", "book.py"),
        m("O04", "Remove final OPEN newline", 'print(f"OPEN {order.order_id} {order.side.value} {order.price} {order.remaining_quantity}")',
          'print(f"OPEN {order.order_id} {order.side.value} {order.price} {order.remaining_quantity}", end="")', "book.py"),
        m("O05", "Double separator after REST", 'f"REST {result.order_id}', 'f"REST  {result.order_id}', "book.py"),
        m("O06", "Stop input at a blank row", "if command is None:\n                continue", "if command is None:\n                break", "book.py"),
        m("O07", "Remove UTF-8 BOM handling", 'encoding="utf-8-sig"', 'encoding="utf-8"', "book.py"),
        m("O08", "Sort OPEN by ID", "for order in book.orders.values():", "for order in sorted(book.orders.values(), key=lambda r: r.order_id):", "book.py"),
        m("O09", "Route missing-ID diagnostic to stdout", "file=sys.stderr", "file=sys.stdout", "book.py"),
    ]

def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def checksums(root):
    return {name: digest(root / "exchange" / name) for name in (*SOURCES, "worksheet.csv")}


# Inherited by script and -m children, including those launched from pytest's tmp_path.
# Check the code actually executed, not just the location of a file on disk.
PROBE = r'''
import hashlib, json, os, sys
from pathlib import Path

root = Path(__file__).resolve().parent
manifest = json.loads((root / "manifest.json").read_text(encoding="utf8"))
marker = root / "proof" / str(os.getpid())
marker.write_text("startup\n", encoding="utf8")


def audit(event, args):
    if event != "exec":
        return
    code = args[0]
    filename = code.co_filename
    if not filename.endswith(".py"):
        return
    path = Path(filename)
    if path.name not in manifest or path.parent.name != "exchange":
        return
    data = path.read_bytes()
    if (path.resolve() != root / "exchange" / path.name
            or hashlib.sha256(data).hexdigest() != manifest[path.name]
            or code != compile(data, filename, "exec", dont_inherit=True)):
        with marker.open("a") as log:
            print("WRONG SOURCE", file=log)
        raise RuntimeError("WRONG SOURCE")
    with marker.open("a") as log:
        print(path.name, file=log)


sys.addaudithook(audit)
'''

PLUGIN = r'''
import json
from pathlib import Path
import sys
import sitecustomize

results = {"passed": 0, "failures": [], "errors": [], "skips": []}


def pytest_runtest_logreport(report):
    if report.skipped:
        results["skips"].append(report.nodeid)
    elif report.failed:
        label = "failures" if report.when == "call" else "errors"
        lines = str(report.longrepr).splitlines()
        reason = next((l[1:].strip() for l in lines if l.startswith("E ")), lines[-1])
        results[label].append([report.nodeid, reason[:320]])
    elif report.when == "call":
        results["passed"] += 1


def pytest_sessionfinish(session, exitstatus):
    results["nodes"] = [t.nodeid for t in session.items]
    results["files"] = {name: str(Path(sys.modules["exchange." + Path(name).stem].__file__).resolve())
                        for name in sitecustomize.manifest
                        if ("exchange." + Path(name).stem) in sys.modules}
    results["pid"] = str(sitecustomize.os.getpid())
    (sitecustomize.root / "result.json").write_text(json.dumps(results), encoding="utf8")
'''


def prepare(root, mutant, baseline, fixtures):
    """Allowlist source, worksheet, tests and only the specified fixture pairs."""
    package = root / "exchange"
    package.mkdir()
    (package / "__init__.py").touch()
    for file in (ROOT / "exchange").rglob("*.py"):
        if "__pycache__" not in file.parts and file.name != "test_mutation.py":
            target = root / file.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, target)
    shutil.copyfile(ROOT / "exchange/worksheet.csv", package / "worksheet.csv")
    if checksums(root) != baseline:
        raise RuntimeError("input digest drift")
    if fixtures:
        for case in CASES:
            dest = root / "fixtures" / case
            dest.mkdir(parents=True)
            for name in ("orders.txt", "expected.txt"):
                shutil.copyfile(fixtures / case / name, dest / name)
    if mutant:
        target = package / mutant.file
        source, line = mutant.apply(target.read_text(encoding="utf8"))
        target.write_text(source, encoding="utf8", newline="")
    else:
        line = None
    manifest = {name: digest(package / name) for name in SOURCES}
    (root / "proof").mkdir()
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf8")
    (root / "sitecustomize.py").write_text(PROBE, encoding="utf8")
    (root / "probe.py").write_text(PLUGIN, encoding="utf8")
    return line, manifest


def launch(root, args, timeout):
    """Isolate import paths, disable plugins/caches and bound the worker tree."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "PYTEST"))}
    env.update(PYTHONPATH=str(root), PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1",
               PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    # The tree is newly created without bytecode. -B also applies to the parent worker.
    with (root / "worker.log").open("wb") as log:
        worker = subprocess.Popen([sys.executable, *args], env=env, cwd=root, stdout=log,
                                  stderr=subprocess.STDOUT, start_new_session=os.name != "nt")
        try:
            code = worker.wait(timeout=timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            if os.name == "nt":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(worker.pid)], capture_output=True)
            else:
                os.killpg(worker.pid, signal.SIGKILL)
            worker.wait()
            raise
    return code, (root / "worker.log").read_text(encoding="utf8", errors="replace")


def _normalize_nodes(nodes: list[str]) -> list[str]:
    """Strip ephemeral Mock object memory addresses while preserving exact collection."""
    return [re.sub(r"\bid='\d+'", "id='<addr>'", node) for node in nodes]


def evaluate(root, manifest, code, report, nodes, required=None):
    """Require a complete suite and proven module execution before scoring."""
    expected_modules = set(manifest) if required is None else set(required)
    missing = expected_modules - set(report["files"])
    if missing:
        raise RuntimeError(f"missing required modules: {sorted(missing)}")
    for name, origin in report["files"].items():
        path = root / "exchange" / name
        if origin != str(path.resolve()) or digest(path) != manifest[name]:
            raise RuntimeError(f"unexpected origin or hash for {name}")
    proof = list((root / "proof").iterdir())
    for marker in proof:
        loaded = set(marker.read_text().splitlines())
        if "WRONG SOURCE" in loaded or not expected_modules <= loaded:
            raise RuntimeError(f"incomplete source proof {marker.name}: {loaded}")
    if not (root / "proof" / report["pid"]).is_file():
        raise RuntimeError("missing worker or CLI proof")
    if nodes is not None and _normalize_nodes(report["nodes"]) != _normalize_nodes(nodes):
        raise RuntimeError("collection differs from control")
    if (not report["nodes"] or report["errors"] or report["skips"]
            or report["passed"] + len(report["failures"]) != len(report["nodes"])
            or code != int(bool(report["failures"]))):
        raise RuntimeError(f"pytest infrastructure: exit {code}, errors={report['errors']}, skips={report['skips']}")
    return len(proof)


INFRA_MARKERS = ("ModuleNotFoundError", "ImportError", "PermissionError",
                 "FileNotFoundError", "MemoryError", "WRONG SOURCE")


def summarize(rows: list[dict], expected_total: int, elapsed: float | None = None) -> dict:
    """Compute counts, completion status, and mutation score from result rows."""
    counts = Counter(row["status"] for row in rows)
    denominator = counts["KILLED"] + counts["SURVIVED"]
    completed = len(rows)
    incomplete = max(0, expected_total - completed)
    summary = {
        "counts": dict(counts),
        "total": expected_total,
        "completed": completed,
        "incomplete": incomplete,
        "score": (100 * counts["KILLED"] / denominator) if denominator else None,
    }
    if elapsed is not None:
        summary["elapsed"] = round(elapsed, 3)
    return summary


def run_one(mutant, baseline, fixtures, timeout, nodes=None, test=None, preflight_nodes=None):
    start = perf_counter()
    row = {"id": mutant.key if mutant else "control", "status": "INFRASTRUCTURE ERROR",
           "command": COMMAND + (["-k", test] if test else [])}
    try:
        with TemporaryDirectory(prefix="singularity-mut-") as folder:
            root = Path(folder).resolve()
            try:
                row["line"], manifest = prepare(root, mutant, baseline, fixtures)
            except (ValueError, SyntaxError) as exc:
                row.update(status="INVALID", reason=str(exc))
                return row
            row["hashes"] = manifest
            preflight_log = ""
            if (test is None and preflight_nodes is not False
                    and (not mutant or mutant.file in PREFLIGHT_MODULES)):
                pf_code, preflight_log = launch(root, PREFLIGHT_COMMAND, timeout)
                if not (root / "result.json").exists():
                    raise RuntimeError(f"preflight worker did not complete: {preflight_log[-1000:]}")
                pf_report = json.loads((root / "result.json").read_text(encoding="utf8"))
                pf_processes = evaluate(root, manifest, pf_code, pf_report, preflight_nodes, required=PREFLIGHT_MODULES)
                if not mutant:
                    row["preflight_nodes"] = pf_report["nodes"]
                    if pf_report["failures"]:
                        raise RuntimeError(f"preflight control failed: {pf_report['failures'][0]}")
                elif any(s in preflight_log for s in INFRA_MARKERS):
                    raise RuntimeError(preflight_log[-500:])
                elif pf_report["failures"]:
                    detector, reason = pf_report["failures"][0]
                    if any(s in reason for s in INFRA_MARKERS):
                        raise RuntimeError(f"{detector}: {reason}")
                    row.update(
                        status="KILLED",
                        phase="preflight",
                        processes=pf_processes,
                        passed=pf_report["passed"],
                        failed=len(pf_report["failures"]),
                        detector=detector,
                        reason=reason,
                    )
                    return row
                (root / "result.json").unlink()
                for marker in (root / "proof").iterdir():
                    marker.unlink()
            code, pytest_log = launch(root, row["command"], timeout)
            if not (root / "result.json").exists():
                raise RuntimeError(f"worker did not complete: {pytest_log[-1000:]}")
            report = json.loads((root / "result.json").read_text(encoding="utf8"))
            pytest_processes = evaluate(root, manifest, code, report, nodes)
            row["processes"] = pytest_processes
            row["passed"] = report["passed"]
            row["failed"] = len(report["failures"])
            if not mutant:
                row["nodes"] = report["nodes"]
            fixture_log = ""
            if fixtures and (not mutant or mutant.file in ("parser.py", "book.py")):
                fx_code, fixture_log = launch(
                    root,
                    ["-B", "-c", "import exchange.book, runpy; "
                     "runpy.run_path('exchange/verify_fixtures.py', run_name='__main__')",
                     "fixtures"],
                    timeout,
                )
                failures = [s for s in fixture_log.splitlines() if s.startswith("FAIL ")]
                if (fx_code not in (0, 1)
                        or fixture_log.count("PASS ") + len(failures) != 7
                        or "Traceback" in fixture_log):
                    raise RuntimeError(f"fixture worker error: {fixture_log[-500:]}")
                if not mutant and fixture_log.count("byte-identical") != 7:
                    raise RuntimeError(f"fixture control failed: {fixture_log}")
                row["fixtures"] = failures
                row["processes"] = evaluate(root, manifest, int(bool(report["failures"])), report, nodes)
                if row["processes"] <= pytest_processes:
                    raise RuntimeError("missing fixture subprocess source proof")
            combined_log = "\n".join(part for part in (preflight_log, pytest_log, fixture_log) if part)
            if any(s in combined_log for s in INFRA_MARKERS):
                raise RuntimeError(combined_log[-500:])
            if report["failures"]:
                detector, reason = report["failures"][0]
                if any(s in reason for s in INFRA_MARKERS):
                    raise RuntimeError(f"{detector}: {reason}")
                row.update(status="KILLED", phase="suite", detector=detector, reason=reason)
            elif row.get("fixtures"):
                row.update(status="KILLED", phase="fixtures", detector=row["fixtures"][0], reason="fixture output mismatch")
            else:
                row.update(status="SURVIVED" if mutant else "CLEAN", reason="all selected checks passed")
    except subprocess.TimeoutExpired as error:
        row.update(status="TIMEOUT", reason=str(error))
    except Exception as error:
        row.update(status="INFRASTRUCTURE ERROR", reason=f"{type(error).__name__}: {error}")
    finally:
        row["seconds"] = round(perf_counter() - start, 3)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ids", nargs="+", help="Select one or more mutation IDs")
    parser.add_argument("--category", choices=CATEGORIES)
    parser.add_argument("--timeout", type=float, default=90, help="seconds per subprocess group")
    parser.add_argument("--workers", type=int, choices=(1, 2), default=1)
    parser.add_argument("--fixtures", type=Path, help="Guide02 folder for control and parser/CLI checks")
    parser.add_argument("--test", help="Optional pytest -k expression for focused replay")
    parser.add_argument("--control", action="store_true", help="Only check the unmutated sandbox")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("positive timeout required")
    selected = [m for m in catalogue() if (not args.ids or m.key in args.ids)
                and (not args.category or m.key.startswith(args.category))]
    if not selected or (args.ids and set(args.ids) != {m.key for m in selected}):
        parser.error("empty selection or unknown ID")
    if not __debug__:
        parser.error("enable assertions")
    before = checksums(ROOT)
    print(json.dumps({"before": before, "python": sys.version, "timeout": args.timeout,
                      "workers": args.workers, "fixtures": str(args.fixtures)}), flush=True)
    try:
        control = run_one(None, before, args.fixtures, args.timeout, test=args.test)
        nodes = control.pop("nodes", [])
        preflight_nodes = control.pop("preflight_nodes", False)
        print(json.dumps(control), flush=True)
        if control["status"] != "CLEAN":
            return 2
        if args.control:
            return 0
        start = perf_counter()
        rows = []
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            def run(m):
                return run_one(m, before, args.fixtures, args.timeout, nodes, args.test, preflight_nodes)

            for row in pool.map(run, selected):
                print(json.dumps(row), flush=True)
                rows.append(row)
        summary = summarize(rows, len(selected), perf_counter() - start)
        print(json.dumps(summary), flush=True)
        return 0 if summary["counts"].get("KILLED", 0) == len(selected) else 1
    finally:
        after = checksums(ROOT)
        print(json.dumps({"after": after}))
        if after != before:
            raise RuntimeError("Working tree source or worksheet changed during campaign")


if __name__ == "__main__":
    sys.exit(main())
