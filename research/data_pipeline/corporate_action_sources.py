"""Permission-gated local intake. No network transport or action interpretation."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

from research.data_pipeline.bhavcopy import _atomic_write_bytes, _reject_duplicate_json_keys, _writer_lock

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "data/raw/corporate_actions"
CONFIG = ROOT / "config/identity_mappings_2021_2025.json"
WINDOW = ("2021-01-01", "2025-12-31")
LIMIT = 32 * 1024 * 1024
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
ALIASES = {
    "symbol": "symbol", "companyname": "comp", "comp": "comp", "series": "series",
    "isin": "isin", "purpose": "subject", "subject": "subject", "exdate": "ex",
    "recorddate": "record", "recdate": "record", "announcementdate": "announcement",
    "publicationdate": "publication", "cabroadcastdate": "broadcast",
    "broadcastdate": "broadcast", "broadcastdatetime": "broadcast",
    "announcement": "announcement", "announcedat": "announcement",
    "publishedat": "publication", "publication": "publication", "broadcast": "broadcast",
}
DATES = ("announcement", "publication", "broadcast", "record", "ex")
REQUIRED = {"source", "url", "permission", "acquired_at", "format", "requested", "reported"}
OPTIONAL = {"revision", "sha256", "note", "scope", "date_basis", "column_map"}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return (json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")) + "\n").encode()


def invalid_number(value):
    raise ValueError(f"Non-finite number: {value}")


def decode(data):
    return json.loads(data.decode("utf-8-sig"), object_pairs_hook=_reject_duplicate_json_keys,
                      parse_constant=invalid_number, parse_float=Decimal)


def read_file(path):
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= LIMIT:
        raise ValueError(f"Missing, empty or oversized: {path.name}")
    with path.open("rb") as fh:
        data = fh.read(LIMIT + 1)
    if not 0 < len(data) <= LIMIT:
        raise ValueError("Invalid size")
    return data


def iso(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("Expected YYYY-MM-DD")
    return value


def validate_metadata(meta):
    if not isinstance(meta, dict) or not REQUIRED <= meta.keys() <= REQUIRED | OPTIONAL:
        raise ValueError("Unexpected receipt fields")
    for key in meta.keys() - {"requested", "reported", "column_map"}:
        if not isinstance(meta[key], str) or not meta[key].strip():
            raise ValueError(f"Invalid metadata: {key}")
    url = urlsplit(meta["url"])
    if url.scheme != "https" or not url.hostname or url.username is not None or url.query or url.fragment:
        raise ValueError("Use a public HTTPS locator without credentials, query or fragment")
    if meta["permission"].strip().lower() in {"unknown", "pending", "-", "none", "denied"}:
        raise ValueError("Missing permission reference")
    if meta["format"] not in ("csv", "json", "pdf"):
        raise ValueError("Unsupported format")
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z", meta["acquired_at"]):
        raise ValueError("Expected UTC timestamp with Z")
    datetime.fromisoformat(meta["acquired_at"][:-1])
    for key in ("requested", "reported"):
        bounds = meta[key]
        if bounds is None and (key == "reported" or meta["format"] == "pdf"):
            continue
        if not isinstance(bounds, list) or len(bounds) != 2 or iso(bounds[0]) > iso(bounds[1]):
            raise ValueError("Invalid inclusive interval")
    columns = meta.get("column_map", {})
    if not isinstance(columns, dict) or any(v not in ALIASES.values() for v in columns.values()):
        raise ValueError("Invalid column map")
    if "sha256" in meta and not re.fullmatch("[a-f0-9]{64}", meta["sha256"]):
        raise ValueError("Bad SHA-256")


def day(value):
    if value is None:
        return None
    if re.fullmatch(r"\d{2}-[A-Za-z]{3}-\d{4}", value):
        dd, month, year = value.split("-")
        return date(int(year), MONTHS.index(month.title()) + 1, int(dd)).isoformat()
    return iso(value)


def rows(data, meta):
    if b"\x00" in data or data.lstrip().startswith(b"<"):
        raise ValueError("NUL or markup in action input")
    if meta["format"] == "json":
        records = decode(data)
        if not isinstance(records, list):
            raise ValueError("Expected an action array")
        yield from records
        return
    reader = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    try:
        header = next(reader, [])
        if not header or len(header) != len(set(header)) or any(not k.strip() for k in header):
            raise ValueError("Missing or duplicate CSV heading")
        for fields in reader:
            if len(fields) != len(header):
                raise ValueError("CSV width mismatch")
            yield dict(zip(header, fields))
    except csv.Error as exc:
        raise ValueError("Malformed CSV") from exc


def project(row, columns):
    if not isinstance(row, dict) or not columns.keys() <= row.keys() or any(not k.strip() for k in row):
        raise ValueError("Missing provider fields")
    parsed = {}
    for key, value in row.items():
        name = columns.get(key, ALIASES.get(re.sub("[^a-z0-9]", "", key.lower())))
        if name:
            if name in parsed or value is not None and not isinstance(value, str):
                raise ValueError(f"Duplicate or invalid column: {key}")
            token = value.strip() if value else ""
            parsed[name] = None if token in ("", "-") else token
    if not {"symbol", "subject", "ex"} <= parsed.keys() or not parsed["subject"]:
        raise ValueError("Missing action columns or subject")
    if not (parsed["symbol"] or parsed.get("isin")):
        raise ValueError("Missing identifier")
    return parsed


def check_pdf(data):
    if not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF"):
        raise ValueError("Invalid PDF envelope")
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ValueError("PDF evidence requires the optional local pypdf reader") from exc
    try:
        pdf = PdfReader(io.BytesIO(data), strict=True)
        if pdf.is_encrypted or not len(pdf.pages):
            raise ValueError("Encrypted or empty document")
        for page in pdf.pages:
            page.get_contents()
    except Exception as exc:
        raise ValueError("Invalid PDF") from exc


def profile(data, meta):
    if meta["format"] == "pdf":
        check_pdf(data)
        return {"rows": 0, "kind": "evidence"}
    missing = Counter({key: 0 for key in DATES})
    dates = Counter()
    series = Counter()
    for row in rows(data, meta):
        fields = project(row, meta.get("column_map", {}))
        ex = day(fields["ex"])
        if ex:
            dates[ex] += 1
        day(fields.get("record"))
        missing.update(k for k in DATES if fields.get(k) is None)
        series[fields.get("series") or "unknown"] += 1
    if not series:
        raise ValueError("No action rows")
    return {"kind": "actions", "rows": sum(series.values()), "unknown": dict(missing),
            "ex_days": dict(dates), "series": dict(series)}


def object_path(root, sha):
    if not isinstance(sha, str) or not re.fullmatch("[a-f0-9]{64}", sha):
        raise ValueError("Invalid object key")
    path = root / "objects" / "sha256" / sha[:2] / sha
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("Object outside store")
    return path


def receipt(data, filename, meta):
    validate_metadata(meta)
    if not isinstance(filename, str) or not filename or any(ch in filename for ch in "/\\:"):
        raise ValueError("Unsafe filename")
    sha = digest(data)
    if meta.get("sha256", sha) != sha:
        raise ValueError("Source checksum mismatch")
    return {"sha256": sha, "bytes": len(data), "filename": filename, "metadata": meta,
            "profile": profile(data, meta), "completeness": "unknown"}


def envelope(entries):
    return {"schema": 1, "receipts": entries, "sha256": digest(canonical(entries))}


def verify(root=STORE):
    """Check complete manifest and recompute all profiles offline."""
    raw = read_file(root / "manifest.json")
    manifest = decode(raw)
    if not isinstance(manifest, dict) or not isinstance(manifest.get("receipts"), dict):
        raise ValueError("Invalid manifest")
    entries = manifest["receipts"]
    if raw != canonical(envelope(entries)):
        raise ValueError("Manifest integrity error")
    for key, entry in entries.items():
        if not isinstance(entry, dict) or key != digest(canonical(entry)) or entry.keys() != {
            "metadata", "sha256", "filename", "bytes", "profile", "completeness"
        }:
            raise ValueError("Receipt mismatch")
        data = read_file(object_path(root, entry["sha256"]))
        if digest(data) != entry["sha256"] or entry != receipt(data, entry["filename"], entry["metadata"]):
            raise ValueError("Artifact integrity error")
    return entries


def initialize(root=STORE):
    with _writer_lock(root):
        manifest = root / "manifest.json"
        if not manifest.exists():
            if (root / "objects").exists():
                raise ValueError("Missing manifest with existing objects")
            _atomic_write_bytes(manifest, canonical(envelope({})))
        return verify(root)


def _check_destination(root, meta):
    """Reject fixture deliveries before creating any production directory or lock."""
    target = root.resolve()
    if target.is_relative_to(STORE.resolve()):
        tags = (meta["source"], meta["permission"])
        host = urlsplit(meta["url"]).hostname.lower()
        if any(re.search(r"(?i)(?:^|[^a-z])(?:synthetic|fixture[s]?|test|demo)(?:$|[^a-z])", t)
               for t in tags) or host.endswith((".invalid", ".example", ".test", ".localhost")) or host in (
                   "example.org", "example.com", "example.net", "localhost"):
            raise ValueError("Synthetic deliveries require an isolated store")


def ingest(path, meta, root=STORE):
    """Import a permitted local file. No transport, implicit clock or network."""
    data = read_file(path)
    entry = receipt(data, path.name, meta)
    _check_destination(root, meta)
    key = digest(canonical(entry))
    if not (root / "manifest.json").exists():
        initialize(root)
    with _writer_lock(root):
        manifest = root / "manifest.json"
        entries = verify(root)
        if key in entries:
            return key, "duplicate"
        dest = object_path(root, entry["sha256"])
        existed = dest.exists()
        if existed:
            if read_file(dest) != data:
                raise ValueError("Corrupt object already present")
        else:
            _atomic_write_bytes(dest, data)
        if digest(read_file(dest)) != entry["sha256"]:
            raise ValueError("Object publication failed")
        entries[key] = entry
        _atomic_write_bytes(manifest, canonical(envelope(entries)))
    return key, "shared" if existed else "new"


def observations(root=STORE):
    """Yield receipt, one-based ordinal, original fields and separate diagnostic projection."""
    for key, entry in verify(root).items():
        meta = entry["metadata"]
        if meta["format"] == "pdf":
            continue
        data = read_file(object_path(root, entry["sha256"]))
        if digest(data) != entry["sha256"]:
            raise ValueError("Artifact changed during replay")
        for number, row in enumerate(rows(data, meta), 1):
            yield key, number, row, project(row, meta.get("column_map", {}))


class HistoricalScope:
    """Diagnostic candidates only. No promotion, replacement or price join."""

    def __init__(self, path=CONFIG):
        payload = decode(path.read_bytes())
        self.slots = {s["security_id"]: s["universe_ticker"] for s in payload["selected"]}
        self.blocked = {q["security_id"] for q in payload["quarantine"]}
        self.spans = defaultdict(list)
        for mapping in payload["mappings"]:
            self.spans[mapping["security_id"]].append(mapping)
        for group in payload["quarantine"]:
            self.spans[group["security_id"]].extend(group["mappings"])
        if len(self.slots) != 60 or self.slots.keys() != self.spans.keys():
            raise ValueError("Selection differs from approved histories")

    def diagnose(self, fields):
        ex = day(fields["ex"])
        symbol, isin = fields["symbol"], fields.get("isin")
        hits = {}
        for sid, spans in self.spans.items():
            candidates = [m for m in spans if symbol == m["historical_symbol"]
                          or isin == m["historical_isin"]]
            if not candidates:
                continue
            if not ex:
                state = "undated"
            elif any(m["historical_symbol"] == symbol and m["historical_isin"] == isin
                     and m["valid_from"] <= ex <= m["valid_to"] for m in candidates):
                state = "pair_in_span"
            else:
                state = "review_identifier"
            hits[sid] = {"label": self.slots[sid], "quarantined": sid in self.blocked, "state": state}
        return hits


def days(bounds):
    start, end = map(date.fromisoformat, bounds)
    for offset in range((end - start).days + 1):
        yield (start + timedelta(days=offset)).isoformat()


def coverage(root=STORE):
    """Calendar days. Receipt of a delivery cannot certify any day."""
    entries = verify(root)
    acquired = set()
    reported = set()
    requested = set()
    by_source = Counter()
    counts = Counter()
    for entry in entries.values():
        meta, stats = entry["metadata"], entry["profile"]
        if stats["kind"] != "actions":
            continue
        by_source[meta["source"]] += stats["rows"]
        counts.update(stats["ex_days"])
        requested.update(days(meta["requested"]))
        if meta["reported"]:
            reported.update(days(meta["reported"]))
        if meta.get("scope") == "all_equities_all_actions" and meta.get("date_basis") == "ex":
            if meta["reported"]:
                acquired.update(days(meta["reported"]))
            acquired.update(stats["ex_days"])
    annual = {}
    for year in range(2021, 2026):
        window = set(days((f"{year}-01-01", f"{year}-12-31")))
        annual[year] = dict(target_days=len(window), requested_days=len(window & requested),
                            reported_days=len(window & reported), observed_days=len(window & counts.keys()),
                            records=sum(counts[d] for d in window), acquired_days=len(window & acquired),
                            unknown_days=len(window & acquired), missing_days=len(window - acquired),
                            verified_complete_days=0)
    return {"target": WINDOW, "target_securities": len(HistoricalScope().slots),
            "scope": "all_equities_all_actions", "by_source": dict(by_source),
            "years": annual, "undated": sum(by_source.values()) - sum(counts.values()),
            "outside_window": sum(n for d, n in counts.items() if not WINDOW[0] <= d <= WINDOW[1]),
            "complete": False}


def check_pending(root=STORE):
    """Check local holds in place without issuing permission or creating event receipts."""
    inventory = decode(read_file(root / "pending.json"))
    if not isinstance(inventory, list) or not inventory:
        raise ValueError("Invalid hold list")
    for item in inventory:
        name = item["filename"]
        if not re.fullmatch("[A-Za-z0-9_.-]+", name) or name in (".", ".."):
            raise ValueError("Invalid hold filename")
        if item["state"] == "awaiting_delivery":
            if item["sha256"] is not None:
                raise ValueError("Unexpected hash for undelivered document")
        elif item["state"] == "permission_unknown":
            if digest(read_file(root / name)) != item["sha256"]:
                raise ValueError("Held artifact mismatch")
        else:
            raise ValueError("Unexpected pending state")
    return inventory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    add = commands.add_parser("import")
    add.add_argument("file", type=Path)
    add.add_argument("metadata", type=Path)
    for name in ("init", "verify", "coverage", "diagnose", "pending"):
        commands.add_parser(name)
    args = parser.parse_args()
    if args.action == "import":
        key, result = ingest(args.file, decode(read_file(args.metadata)))
        print(result, key)
    elif args.action == "init":
        print("Initialized receipts:", len(initialize()))
    elif args.action == "pending":
        print(json.dumps(check_pending(), indent=2))
    elif args.action == "verify":
        print("Verified receipts:", len(verify()))
    elif args.action == "coverage":
        print(json.dumps(coverage(), indent=2))
    else:
        scope = HistoricalScope()
        for key, number, _, fields in observations():
            print(json.dumps([key, number, scope.diagnose(fields)], sort_keys=True))


if __name__ == "__main__":
    main()
