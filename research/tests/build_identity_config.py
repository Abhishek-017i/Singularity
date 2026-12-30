"""Build approved EQ mappings and isolated historical candidates offline."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UNIVERSE_CSV = ROOT / "research" / "config" / "universe.csv"
OUT_JSON = ROOT / "research" / "config" / "identity_mappings_2021_2025.json"

WINDOW_START = "2021-01-01"
WINDOW_END = "2025-12-31"

# Verified local archive spans for the 7 multi-period transition stocks + 10 post-2021 listings
_OVERRIDE_SEGMENTS: dict[str, list[dict]] = {
    "ETERNAL": [
        {"sym": "ZOMATO", "isin": "INE758T01015", "vf": "2021-07-23", "vt": "2025-04-08", "ev": "initial_observation"},
        {"sym": "ETERNAL", "isin": "INE758T01015", "vf": "2025-04-09", "vt": WINDOW_END, "ev": "symbol_rename"},
    ],
    "UNOMINDA": [
        {"sym": "MINDAIND", "isin": "INE405E01023", "vf": WINDOW_START, "vt": "2022-08-04", "ev": "initial_observation"},
        {"sym": "UNOMINDA", "isin": "INE405E01023", "vf": "2022-08-05", "vt": WINDOW_END, "ev": "symbol_rename"},
    ],
    "LTM": [
        {"sym": "LTI", "isin": "INE214T01019", "vf": WINDOW_START, "vt": "2022-12-02", "ev": "initial_observation"},
        {"sym": "LTIM", "isin": "INE214T01019", "vf": "2022-12-05", "vt": WINDOW_END, "ev": "symbol_rename"},
    ],
    "ATGL": [
        {"sym": "ADANIGAS", "isin": "INE399L01023", "vf": WINDOW_START, "vt": "2021-01-12", "ev": "initial_observation"},
        {"sym": "ATGL", "isin": "INE399L01023", "vf": "2021-01-13", "vt": WINDOW_END, "ev": "symbol_rename"},
    ],
    "NAVA": [
        {"sym": "NBVENTURES", "isin": "INE725A01022", "vf": WINDOW_START, "vt": "2022-07-28", "ev": "initial_observation"},
        {"sym": "NAVA", "isin": "INE725A01022", "vf": "2022-07-29", "vt": "2025-01-17", "ev": "symbol_rename"},
        {"sym": "NAVA", "isin": "INE725A01030", "vf": "2025-01-20", "vt": WINDOW_END, "ev": "isin_replacement"},
    ],
    "VBL": [
        {"sym": "VBL", "isin": "INE200M01013", "vf": WINDOW_START, "vt": "2023-06-14", "ev": "initial_observation"},
        {"sym": "VBL", "isin": "INE200M01021", "vf": "2023-06-15", "vt": "2024-09-11", "ev": "isin_replacement"},
        {"sym": "VBL", "isin": "INE200M01039", "vf": "2024-09-12", "vt": WINDOW_END, "ev": "isin_replacement"},
    ],
    "AFFLE": [
        {"sym": "AFFLE", "isin": "INE00WC01019", "vf": WINDOW_START, "vt": "2021-10-07", "ev": "initial_observation"},
        {"sym": "AFFLE", "isin": "INE00WC01027", "vf": "2021-10-08", "vt": WINDOW_END, "ev": "isin_replacement"},
    ],
    # Post-2021 listings (first EQ observation date in local BhavCopy)
    "RAILTEL": [{"sym": "RAILTEL", "isin": "INE0DD101019", "vf": "2021-02-26", "vt": WINDOW_END, "ev": "initial_observation"}],
    "JUBLINGREA": [{"sym": "JUBLINGREA", "isin": "INE0BY001018", "vf": "2021-04-06", "vt": WINDOW_END, "ev": "initial_observation"}],
    "NYKAA": [{"sym": "NYKAA", "isin": "INE388Y01029", "vf": "2021-11-10", "vt": WINDOW_END, "ev": "initial_observation"}],
    "SYRMA": [{"sym": "SYRMA", "isin": "INE0DYJ01015", "vf": "2022-08-26", "vt": WINDOW_END, "ev": "initial_observation"}],
    "SIGNATURE": [{"sym": "SIGNATURE", "isin": "INE903U01023", "vf": "2023-09-27", "vt": WINDOW_END, "ev": "initial_observation"}],
    "JSWINFRA": [{"sym": "JSWINFRA", "isin": "INE880J01026", "vf": "2023-10-03", "vt": WINDOW_END, "ev": "initial_observation"}],
    "IGIL": [{"sym": "IGIL", "isin": "INE0Q9301021", "vf": "2024-12-20", "vt": WINDOW_END, "ev": "initial_observation"}],
    "JAINREC": [{"sym": "JAINREC", "isin": "INE0YD401026", "vf": "2025-10-01", "vt": WINDOW_END, "ev": "initial_observation"}],
    "CANHLIFE": [{"sym": "CANHLIFE", "isin": "INE01TY01017", "vf": "2025-10-17", "vt": WINDOW_END, "ev": "initial_observation"}],
    "TENNIND": [{"sym": "TENNIND", "isin": "INE19RI01016", "vf": "2025-11-19", "vt": WINDOW_END, "ev": "initial_observation"}],
}



RAW = ROOT / "research/data/raw"
ARCHIVE = RAW / "identity_evidence"


def build():
    with UNIVERSE_CSV.open(encoding="utf-8") as fh:
        universe = list(csv.DictReader(fh))
    if len({row["ticker"] for row in universe}) != 60 or len(universe) != 60:
        raise ValueError("Expected 60 distinct tickers")
    inventory = json.loads((ARCHIVE / "evidence_inventory.json").read_bytes())
    manifest = json.loads((ARCHIVE / "manifest.json").read_bytes())
    documents = {doc["filename"]: doc for doc in manifest["documents"]}
    events = {(e["ticker"], e["effective_date"]): e for e in inventory["transitions"]}
    bhav = RAW / "bhavcopy/manifest.json"
    sessions = json.loads(bhav.read_bytes())["records"]
    exclusions = {ticker: dict(sessions=item["BE"], span=item["span"])
                  for ticker, item in inventory["non_eq_only"].items()}
    exclusions["AFFLE"] = inventory["affle_resolution"]["INE00WC01019_BE"]
    selected, approved, quarantine = [], [], []
    for index, row in enumerate(universe, 1):
        ticker = row["ticker"]
        key = {"security_id": f"SEC_{index:04d}", "universe_ticker": ticker}
        spans = _OVERRIDE_SEGMENTS.get(ticker) or [
            dict(sym=ticker, isin=row["isin"], vf=WINDOW_START, vt=WINDOW_END,
                 ev="initial_observation")
        ]
        isolated = len({s["isin"] for s in spans}) > 1
        readiness = "quarantined" if isolated else "strict_pit"
        history, edges = [], []
        for pos, span in enumerate(spans):
            start = span["vf"]
            refs = [dict(source_id=f"bhavcopy/manifest.json#{day}",
                         description=f"{sessions[day]['archive_path']} SHA256 {sessions[day]['sha256']}",
                         source_type="local_bhavcopy") for day in (start, span["vt"])]
            mapping = dict(**key, exchange="NSE", historical_symbol=span["sym"],
                           historical_isin=span["isin"], valid_from=start, valid_to=span["vt"],
                           trading_series="EQ", event_type=span["ev"], effective_date=start,
                           announcement_date=None, availability_date=start, evidence_refs=refs,
                           evidence_status="observed_unverified" if isolated else "verified",
                           provenance="reconciled_bhavcopy_EQ")
            if pos:
                event = events.pop((ticker, start))
                name = event["filename"]
                doc = documents[name]
                digest = hashlib.sha256((ARCHIVE / name).read_bytes()).hexdigest()
                if digest != doc["sha256"] or digest != event["sha256"]:
                    raise ValueError(f"Evidence mismatch for {name}")
                refs.append(dict(source_id="identity_evidence/" + name, url=doc["url"],
                                 description=doc["description"] + " SHA256 " + digest,
                                 source_type="exchange_history" if name.endswith(".csv") else "official_pdf"))
                issued = doc["publication_date"]
                mapping.update(announcement_date=issued, availability_date=max(start, issued) if issued and not isolated else None,
                               corporate_event_date=doc["effective_date"], date_type=event["date_type"],
                               event_verified=True, event_availability_proxy=issued)
                previous = spans[pos-1]
                if previous["isin"] != span["isin"]:
                    if (event["from_isin"], event["to_isin"]) != (previous["isin"], span["isin"]):
                        raise ValueError("ISIN observation mismatch")
                    edges.append(dict(security_id=key["security_id"], predecessor_isin=previous["isin"],
                                      successor_isin=span["isin"], effective_date=start,
                                      event_type="isin_replacement", evidence_status="unresolved",
                                      availability_date=None, evidence_refs=[history[-1]["evidence_refs"][1], *refs]))
                elif (event["from"], event["to"], event["isin"]) != (previous["sym"], span["sym"], span["isin"]):
                    raise ValueError("Rename observation mismatch")
                elif issued is None:
                    readiness = "retrospective_only"
            history.append(mapping)
        selected.append(dict(**key, readiness=readiness))
        if isolated:
            quarantine.append(dict(**key, reason="No authoritative ISIN linkage", mappings=history,
                                   transitions=edges))
        else:
            approved.extend(history)
    if events:
        raise ValueError("Unmatched evidence")
    return dict(schema_version=1, window=dict(start=WINDOW_START, end=WINDOW_END),
                selected=selected, mappings=approved, transitions=[], quarantine=quarantine,
                be_only=exclusions, excluded_concurrent_series={"AFFLE": {"BL": "2022-10-03"}})


def main():
    OUT_JSON.write_bytes((json.dumps(build(), indent=2) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
