"""Run with python -B -m research.tests.historical_identity_audit RUN_NAME."""
import csv
import hashlib
import json
import sys
import zipfile
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from time import perf_counter

from research.data_pipeline.historical_identity import APPROVED, DEFAULT_RAW_DIR, stream

BASELINE = dict(source_rows=3134307, accepted_rows=2274816, excluded_rows=859491, rejected_rows=0)
BE = {"AFFLE": 65, "ATGL": 178, "TECHNOE": 63, "PFOCUS": 116, "TRIDENT": 61}


def raw_rows(path, symbols, isins):
    with zipfile.ZipFile(path) as archive:
        lines = archive.read(archive.namelist()[0]).decode("utf-8-sig").splitlines()
    reader = csv.reader(lines)
    header = next(reader)
    fields = ("SYMBOL SERIES ISIN OPEN HIGH LOW CLOSE TOTTRDQTY" if "SYMBOL" in header
              else "TckrSymb SctySrs ISIN OpnPric HghPric LwPric ClsPric TtlTradgVol")
    sym, series, isin, *prices = [header.index(k) for k in fields.split()]
    for number, row in enumerate(reader, 2):
        symbol = row[sym].strip()
        code = row[isin].strip()
        if symbol in symbols or code in isins:
            yield number, symbol, code, row[series].strip(), [row[k] for k in prices]


class Reference:
    """Raw interval join, independent of registry methods and normalization results."""

    def __init__(self, config):
        self.spans = defaultdict(list)
        self.symbols = set()
        self.isins = set()
        self.blocked = set()
        self.first = {}
        rows = list(config["mappings"])
        for group in config["quarantine"]:
            self.blocked.add(group["security_id"])
            rows.extend(group["mappings"])
        for m in rows:
            self.spans[m["security_id"]].append(m)
            self.symbols.add(m["historical_symbol"])
            self.isins.add(m["historical_isin"])

    def check(self, day, path, cells):
        active = {}
        observations = defaultdict(list)
        for sid, spans in self.spans.items():
            for m in spans:
                if m["valid_from"] <= day <= m["valid_to"]:
                    active[m["historical_symbol"], m["historical_isin"]] = m
        for number, symbol, code, series, values in raw_rows(path, self.symbols, self.isins):
            if series != "EQ" and code not in self.isins:
                continue
            m = active.get((symbol, code))
            if not m and series != "EQ":
                m, = [span for spans in self.spans.values() for span in spans
                      if span["historical_symbol"] == symbol and span["historical_isin"] == code]
            if not m:
                raise ValueError((day, symbol, code))
            sid = m["security_id"]
            observations[sid].append((number, symbol, code, series))
            self.first.setdefault(sid, day)
            obs = next(o for o in cells[sid]["observations"] if o["row"] == number)
            if series != "EQ":
                obs["raw_ohlcv"] = values
            elif list(map(Decimal, values)) != list(map(Decimal, obs["ohlcv"])):
                raise ValueError(f"Price mismatch {day} {sid}")
        if cells.keys() != self.spans.keys():
            raise ValueError("Selection mismatch")
        for sid, cell in cells.items():
            raw = observations[sid]
            actual = [(o["row"], o["symbol"], o["isin"], o["series"]) for o in cell["observations"]]
            if sorted(raw) != sorted(actual):
                raise ValueError((day, sid, raw, actual))
            eq = [r for r in raw if r[3] == "EQ"]
            if sid in self.blocked:
                expected = ("quarantine", "quarantine")
            elif eq:
                _, symbol, code, _ = eq[0]
                available = active[symbol, code]["availability_date"]
                expected = ("resolved", "resolved" if available and available <= day else "unavailable")
            elif raw:
                expected = ("non_eq", "non_eq")
            elif sid in self.first:
                expected = ("missing", "missing")
            else:
                expected = ("before", "before")
            if expected != (cell["retro"], cell["pit"]):
                raise ValueError((day, sid, expected, cell))


def run(out):
    payload = json.loads(APPROVED.read_bytes())
    reference = Reference(payload)
    stats = defaultdict(Counter)
    totals = Counter()
    sessions = 0
    out.mkdir(parents=True, exist_ok=False)
    with (out / "matrix.jsonl").open("wb") as matrix, (out / "quarantine.jsonl").open("wb") as isolated:
        isolated.write(json.dumps(payload["quarantine"], sort_keys=True).encode() + b"\n")
        for archive, cells in stream(payload, date(2021, 1, 1), date(2025, 12, 31)):
            day = archive.target_date.isoformat()
            reference.check(day, DEFAULT_RAW_DIR / archive.source_archive, cells)
            sessions += 1
            for key in BASELINE:
                totals[key] += getattr(archive, key)
            for cell in cells.values():
                counts = stats[cell["universe_ticker"]]
                counts["sessions"] += 1
                for policy in ("retro", "pit"):
                    counts[policy + "_" + cell[policy]] += 1
                series = [o["series"] for o in cell["observations"]]
                counts.update(series)
                if not series:
                    counts["absent"] += 1
                if series == ["BE"]:
                    counts["be_only"] += 1
                line = json.dumps(cell, sort_keys=True, separators=(",", ":")).encode() + b"\n"
                matrix.write(line)
                if cell["retro"] == "quarantine":
                    isolated.write(line)
            if sessions % 200 == 0:
                print(sessions, flush=True)
    if sessions != 1240 or totals != BASELINE or len(stats) != 60:
        raise ValueError((sessions, totals))
    if {k: v["be_only"] for k, v in stats.items() if v["be_only"]} != dict(BE, JUBLINGREA=10):
        raise ValueError("Unexpected BE counts")
    summary = dict(normalization=totals, securities=stats, sessions=sessions,
                   counts=sum(stats.values(), Counter()), compared=sessions * len(stats),
                   availability="retro: retrospective; pit: session close as_of date, no intraday claim")
    (out / "summary.json").write_bytes(json.dumps(summary, sort_keys=True, indent=2).encode())
    for path in sorted(out.iterdir()):
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1048576), b""):
                digest.update(chunk)
        print(path.name, digest.hexdigest())
    print(summary["counts"])


if __name__ == "__main__":
    start = perf_counter()
    run(DEFAULT_RAW_DIR.parent / "audit" / Path(sys.argv[1]).name)
    print("seconds", perf_counter() - start)
    if sys.platform == "win32":
        import os
        from subprocess import check_output
        print("peak bytes", check_output(["powershell.exe", "-NoProfile", "-Command",
                                          f"(Get-Process -Id {os.getpid()}).PeakWorkingSet64"],
                                         text=True).strip())
