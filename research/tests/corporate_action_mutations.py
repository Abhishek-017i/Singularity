"""Bounded in-memory mutations. Never edits a module or reuses pytest state."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT/"research"/"data_pipeline"
FILES = dict(S="corporate_action_sources", P="corporate_actions", A="adjustments")
# Every rule is a unique single change. The fresh interpreter runs ordinary assertions.
CASES = [
    ("S", 'meta.get("sha256", sha) != sha', 'False'),
    ("S", 'if raw != canonical(envelope(entries)):', 'if False:'),
    ("S", 'key != digest(canonical(entry))', 'False'),
    ("S", 'if digest(data) != entry["sha256"] or entry != receipt', 'if False and entry != receipt'),
    ("S", 'if digest(data) != entry["sha256"]:', 'if False:'),
    ("S", 'if key in entries:', 'if False:'),
    ("S", 'if read_file(dest) != data:', 'if False:'),
    ("S", 'if target.is_relative_to(STORE.resolve()):', 'if False:'),
    ("S", 'object_pairs_hook=_reject_duplicate_json_keys', 'object_pairs_hook=dict'),
    ("S", 'len(fields) != len(header)', 'len(fields) > len(header)'),
    ("S", 'enumerate(rows(data, meta), 1)', 'enumerate(rows(data, meta), 2)'),
    ("S", 'verified_complete_days=0','verified_complete_days=len(window & acquired)'),
    ("S", 'if not series:', 'if series is None:'),
    ("S", 'missing.update(k for k in DATES if fields.get(k) is None)', 'missing.update(())'),
    ("S", 'if meta["permission"].strip().lower() in', 'if False and meta["permission"].strip().lower() in'),
    ("P", 'new = old + extra','new = extra + extra'),
    ("P", 'old / new if match.re is FACE', 'new / old if match.re is FACE'),
    ("P", 'if order == "new:old" else', 'if order == "old:new" else'),
    ("P", 'if len(parts) > 1 or', 'if len(parts) > 2 or'),
    ("P", 'if len(hits) > 1:', 'if len(hits) > 0:'),
    ("P", 'if fields.get("series") != "EQ":', 'if False:'),
    ("P", 'if not self.calendar.classify(session).classification.is_trading:', 'if False:'),
    ("P", 'if terms.category in SHARE_ACTIONS and any(', 'if False and any('),
    ("P", 'if any(item.availability is None for item in family):','if all(item.availability is None for item in family):'),
    ("P", 'if (not unique_dates or', 'if (False or'),
    ("P", 'ordered[:-1]] + [ordered[-1]]','ordered[1:]] + [ordered[0]]'),
    ("P", 'if len(indices) > 1:', 'if len(indices) > 2:'),
    ("P", 'item.availability > as_of:', 'item.availability >= as_of:'),
    ("P", 'if item.availability is None or item.availability > as_of:', 'if item.availability and item.availability > as_of:'),
    ("P", 'd > as_of for d in (item.announcement, item.publication, item.broadcast)', 'd > as_of for d in (item.announcement, item.broadcast)'),
    ("P", 'd > as_of for d in (item.ex_date, item.effective_boundary)', 'd >= as_of for d in (item.ex_date, item.effective_boundary)'),
    ("P", 'if item.revision != Revision.ORIGINAL:\n                visible.append(replace(item, security_id=None, status=Status.QUARANTINE,\n                                       reasons=("future_boundary",)))', 'if False:\n                pass'),
    ("P", 'Revision.CANCELLED:\n            status = Status.CANCELLED','Revision.CANCELLED:\n            status = Status.REVIEW'),
    ("P", 'copies[item.version_id].append(item)', 'copies[item.event_id].append(item)'),
    ("P", 'result.extend(_mark(item, Status.DUPLICATE, "duplicate_observation") for item in group[1:])',
          'result.extend(group[1:])'),
    ("P", 'if name and value is not None:', 'if name and value is not None and name != "parent":'),
    ("A", 'units * action.ratio', 'units / action.ratio'),
    ("A", 'units * action.ratio', 'ONE * action.ratio'),
    ("A", 'bisect_right(plan.days, day)', 'bisect_right(plan.days, day - __import__("datetime").timedelta(days=1))'),
    ("A", 'price = ONE / volume','price = volume'),
    ("A", 'qty * volume)', 'qty * price)'),
    ("A", 'v * price for v in ohlc', 'v * price for v in reversed(ohlc)'),
    ("A", 'if day > horizon:', 'if False:'),
    ("A", 'd <= horizon for d in', 'd < horizon for d in'),
    ("A", 'if horizon > as_of:', 'if False:'),
    ("A", 'if as_of and proof.available_on > as_of:', 'if False:'),
    ("A", 'horizon <= proof.end','True'),
    ("A", 'and proof.reference.startswith(namespace)', 'and True'),
    ("A", 'and all(ref.startswith(namespace) for ref in raw.provenance.evidence)', 'and True'),
    ("A", 'if sid in scope.blocked:', 'if False:'),
    ("A", 'as_of=cutoff,\n                                                         strict_pit=True', 'as_of=None,\n                                                         strict_pit=True'),
    ("A", 'scope.slots.get(sid) != raw.universe_ticker', 'sid not in scope.slots'),
    ("A", 'self._plans.get(sid)', 'next(iter(self._plans.values()), None)'),
    ("A", 'if len(claims) != 1 or any(', 'if not claims or any('),
    ("A", 'proof.available_on < hit.availability','False'),
    ("A", 'if not as_of or review.available_on <= as_of:', 'if True:'),
    ("A", 'if type(raw) is not RawBar:', 'if raw is None:'),
    ("A", 'if issues:\n            reasons.append(', 'if False:\n            reasons.append('),
    ("A", 'if count > MAX_RECORDS:', 'if count > MAX_RECORDS * 2:'),
    ("A", 'MAX_FACTOR_BITS = 512','MAX_FACTOR_BITS = 1024'),
]


def changed(index):
    group, anchor, substitute = CASES[index]
    file = BASE / (FILES[group]+".py")
    original = file.read_text(encoding="utf-8")
    if original.count(anchor) != 1 or anchor == substitute:
        raise ValueError(f"anchor count={original.count(anchor)}")
    return file, compile(original.replace(anchor, substitute), str(file), "exec")


def worker(index):
    import pytest
    import research.data_pipeline as package

    if index >= 0:
        name = FILES[CASES[index][0]]
        path, code = changed(index)
        fullname = "research.data_pipeline." + name
        spec = importlib.util.spec_from_file_location(fullname,path)
        mutant = importlib.util.module_from_spec(spec)
        sys.modules[fullname] = mutant
        setattr(package,name,mutant)
        exec(code,mutant.__dict__)

    class Signals:
        witness = None
        errors = False

        def pytest_runtest_logreport(self, report):
            if report.failed:
                if report.when == "call":
                    self.witness = report.nodeid
                else:
                    self.errors = True

    capture = Signals()
    target = "research/tests/test_"
    result = pytest.main(["-x","-qq","--tb=line","-p","no:cacheprovider",
                          target+"corporate_action_integration.py",target+"corporate_action_sources.py",
                          target+"corporate_actions.py",target+"adjustments.py",
                          "-k","not property and not randomized and not reference and not independent"],
                         plugins=[capture])
    if capture.errors or result not in (0,1) or (result == 1 and not capture.witness):
        print("VERDICT infra")
    elif result == 1:
        print("VERDICT killed", capture.witness)
    else:
        print("VERDICT survived")


def launch(index):
    identity = "control" if index<0 else CASES[index][0]+str(index+1).zfill(2)
    start = perf_counter()
    reason = ""
    try:
        if index >= 0:
            changed(index)
        env = dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONDONTWRITEBYTECODE="1")
        env.pop("PYTEST_ADDOPTS",None)
        proc = subprocess.run([sys.executable,"-B","-m","research.tests.corporate_action_mutations",
                               "--worker",str(index)],cwd=ROOT,env=env,capture_output=True,text=True,timeout=40)
        answers = [line for line in proc.stdout.splitlines() if line.startswith("VERDICT ")]
        if len(answers)!=1 or proc.returncode:
            verdict, reason = "infra",(proc.stdout+proc.stderr)[-300:]
        else:
            _,verdict,*details = answers[0].split(" ",2)
            reason = details[0] if details else ""
    except subprocess.TimeoutExpired:
        verdict = "timeout"
    except (SyntaxError,ValueError) as exc:
        verdict, reason="invalid",str(exc)
    except OSError as exc:
        verdict, reason="infra",str(exc)
    return identity,verdict,reason,round(perf_counter()-start,3)


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--worker",type=int)
    cli.add_argument("--only",nargs="+",type=int)
    args=cli.parse_args()
    if args.worker is not None:
        return worker(args.worker)
    start=perf_counter()
    control=launch(-1)
    if control[1]!="survived":
        raise RuntimeError(f"Clean control failed: {control}")
    print(json.dumps(control),flush=True)
    selected=[n-1 for n in args.only] if args.only else range(len(CASES))
    if len(set(selected))!=len(selected) or not set(selected)<=set(range(len(CASES))):
        raise ValueError("Invalid campaign selection")
    with ThreadPoolExecutor(max_workers=2) as pool:
        for line in pool.map(launch,selected):
            print(json.dumps(line),flush=True)
    print("elapsed",round(perf_counter()-start,2))


if __name__=="__main__":
    main()
