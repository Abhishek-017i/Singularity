"""Bounded-memory NSE identity audit. Each yielded session includes all selected cells."""
import csv
from collections import defaultdict
from pathlib import Path

from research.data_pipeline.bhavcopy import DEFAULT_RAW_DIR, ManifestStore
from research.data_pipeline.identity import IdentityRegistry, ResolutionStatus
from research.data_pipeline.normalization import normalize_date_from_manifest
from research.data_pipeline.trading_calendar import TradingCalendar

CONFIG = Path(__file__).resolve().parents[1] / "config"
APPROVED = CONFIG / "identity_mappings_2021_2025.json"


def histories(payload):
    yield from payload["mappings"]
    for group in payload["quarantine"]:
        yield from group["mappings"]


class SessionResolver:
    """Audit keys identify selection slots even when no identity is approved."""

    def __init__(self, payload):
        self.registry = IdentityRegistry.from_json_dict(payload)
        self.selected = {s["security_id"]: s["universe_ticker"] for s in payload["selected"]}
        self.isolated = {g["security_id"] for g in payload["quarantine"]}
        self.symbols = set(self.selected.values())
        self.isins = set()
        self.intervals = defaultdict(list)
        for m in histories(payload):
            pair = m["historical_symbol"], m["historical_isin"]
            self.symbols.add(pair[0])
            self.isins.add(pair[1])
            self.intervals[pair].append(m)
        for sid in set(self.selected) - self.isolated:
            if len({m.historical_isin for m in self.registry.mappings if m.security_id == sid}) != 1:
                raise ValueError("Unapproved continuity")
        self.seen = set()
        self.previous = None

    def match(self, day, symbol, isin, series):
        if symbol not in self.symbols and isin not in self.isins:
            return None
        matches = [m for m in self.intervals[symbol, isin]
                   if m["valid_from"] <= day <= m["valid_to"]]
        if not matches and series != "EQ":
            # A pre-EQ observation is diagnostic only, never approval for EQ.
            matches = self.intervals[symbol, isin]
        if len(matches) != 1:
            raise ValueError(f"Unsupported or conflicting observation {day} {symbol} {isin}")
        return matches[0]

    def session(self, archive):
        day = archive.target_date.isoformat()
        if self.previous and day <= self.previous:
            raise ValueError("Duplicate or unordered session")
        if not archive.ok or archive.rejected_rows:
            raise ValueError(f"Normalization failure {day}: {archive.issue_counts}")
        cells = {}
        for sid, label in self.selected.items():
            cells[sid] = dict(date=day, security_id=sid, universe_ticker=label, observations=[])
        for row in (*archive.records, *archive.issues):
            if row.series != "EQ" and row.isin not in self.isins:
                continue
            mapping = self.match(day, row.historical_symbol, row.isin, row.series)
            if not mapping:
                continue
            sid = mapping["security_id"]
            cell = cells[sid]
            if any(o["series"] == row.series for o in cell["observations"]):
                raise ValueError(f"Duplicate selected row {sid} {day}")
            if not row.source_row_number or not archive.source_archive or not archive.source_archive_sha256:
                raise ValueError("Missing provenance")
            obs = dict(symbol=row.historical_symbol, isin=row.isin, series=row.series,
                       row=row.source_row_number, archive=archive.source_archive,
                       sha256=archive.source_archive_sha256, evidence=mapping["evidence_refs"])
            cell["observations"].append(obs)
            if row.series != "EQ":
                continue
            if (row.date, row.source_archive, row.source_archive_sha256) != (
                    archive.target_date, archive.source_archive, archive.source_archive_sha256):
                raise ValueError("Provenance mismatch")
            obs["ohlcv"] = [str(row.open), str(row.high), str(row.low), str(row.close), row.volume]
            if sid in self.isolated:
                continue
            for policy, cutoff in (("retro", None), ("pit", row.date)):
                result = self.registry.resolve(row.date, "NSE", row.historical_symbol,
                                               row.isin, row.series, as_of=cutoff, strict_pit=True)
                if result.status == ResolutionStatus.RESOLVED:
                    if (result.security_id, result.universe_ticker) != (sid, cell["universe_ticker"]):
                        raise ValueError("Incorrect merge")
                    cell[policy] = "resolved"
                elif cutoff and result.status == ResolutionStatus.UNRESOLVED and (
                        not mapping["availability_date"] or mapping["availability_date"] > day):
                    if result.security_id is not None:
                        raise ValueError("PIT leak")
                    cell[policy] = "unavailable"
                else:
                    raise ValueError(f"Unexpected identity conflict {day} {sid} {result.reason}")
        for sid, cell in cells.items():
            if cell["observations"]:
                self.seen.add(sid)
            if sid in self.isolated:
                status = "quarantine"
            elif cell["observations"]:
                status = "non_eq"
            else:
                status = "missing" if sid in self.seen else "before"
            for policy in ("retro", "pit"):
                cell.setdefault(policy, status)
        self.previous = day
        return cells


def stream(payload, start, end):
    with (CONFIG / "universe.csv").open(encoding="utf8") as fh:
        labels = [r["ticker"] for r in csv.DictReader(fh)]
    if labels != [r["universe_ticker"] for r in payload["selected"]] or len(set(labels)) != 60:
        raise ValueError("Universe mismatch")
    calendar = TradingCalendar.from_json()
    manifest = ManifestStore(DEFAULT_RAW_DIR / "manifest.json")
    manifest.load()
    resolver = SessionResolver(payload)
    for day in calendar.expected_trading_sessions(start, end):
        archive = normalize_date_from_manifest(day, raw_dir=DEFAULT_RAW_DIR,
                                              manifest=manifest, calendar=calendar)
        yield archive, resolver.session(archive)
