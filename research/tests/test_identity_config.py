"""Tests for the production 60-stock identity_mappings_2021_2025.json configuration."""

from datetime import date
import json
import hashlib
from pathlib import Path

import pytest

from research.data_pipeline.identity import (
    EligibilityStatus,
    IDENTITY_SCHEMA_VERSION,
    IdentityRegistry,
    ResolutionStatus,
)


CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "identity_mappings_2021_2025.json"


CONFIG_SHA256 = "bac4df544959a6ac8e212817a2365d6e384eca80048a5f182fc647262fac1df8"


def test_registry_loads_only_approved_histories():
    reg = IdentityRegistry.from_json_file(CONFIG_PATH)
    sec_ids = {m.security_id for m in reg.mappings}
    tickers = {m.universe_ticker for m in reg.mappings}
    assert len(sec_ids) == 57
    assert len(tickers) == 57
    assert len(reg.transitions) == 0

    # ETERNAL / ZOMATO rename
    assert reg.resolve(date(2025, 4, 8), "NSE", "ZOMATO", "INE758T01015", "EQ").universe_ticker == "ETERNAL"
    assert reg.resolve(date(2025, 4, 9), "NSE", "ETERNAL", "INE758T01015", "EQ").universe_ticker == "ETERNAL"
    # UNOMINDA / MINDAIND rename
    assert reg.resolve(date(2022, 8, 4), "NSE", "MINDAIND", "INE405E01023", "EQ").universe_ticker == "UNOMINDA"
    assert reg.resolve(date(2022, 8, 5), "NSE", "UNOMINDA", "INE405E01023", "EQ").universe_ticker == "UNOMINDA"
    # LTI / LTIM (LTM is post-2025)
    assert reg.resolve(date(2022, 12, 2), "NSE", "LTI", "INE214T01019", "EQ").universe_ticker == "LTM"
    assert reg.resolve(date(2022, 12, 5), "NSE", "LTIM", "INE214T01019", "EQ").universe_ticker == "LTM"
    assert reg.resolve(date(2025, 12, 31), "NSE", "LTM", "INE214T01019", "EQ").status is not ResolutionStatus.RESOLVED
    # ATGL / ADANIGAS rename
    assert reg.resolve(date(2021, 1, 12), "NSE", "ADANIGAS", "INE399L01023", "EQ").universe_ticker == "ATGL"
    assert reg.resolve(date(2021, 1, 13), "NSE", "ATGL", "INE399L01023", "EQ").universe_ticker == "ATGL"
    # BE series stays ineligible
    assert reg.resolve(date(2024, 7, 8), "NSE", "TECHNOE", "INE285K01026", "BE").eligibility is EligibilityStatus.INELIGIBLE_NON_EQ


def test_json_transition_parser_validation_and_strict_pit(tmp_path: Path):
    base_maps = [
        {
            "security_id": "SEC_V", "universe_ticker": "VBL", "exchange": "NSE",
            "historical_symbol": "VBL", "historical_isin": "INE200M01013",
            "valid_from": "2021-01-01", "valid_to": "2023-06-14", "trading_series": "EQ",
            "event_type": "initial_observation", "evidence_status": "verified",
            "evidence_refs": [{"source_id": "S1", "description": "d"}],
            "effective_date": "2021-01-01", "availability_date": "2021-01-01",
        },
        {
            "security_id": "SEC_V", "universe_ticker": "VBL", "exchange": "NSE",
            "historical_symbol": "VBL", "historical_isin": "INE200M01021",
            "valid_from": "2023-06-15", "valid_to": "2025-12-31", "trading_series": "EQ",
            "event_type": "isin_replacement", "evidence_status": "verified",
            "evidence_refs": [{"source_id": "S2", "description": "d"}],
            "effective_date": "2023-06-15", "availability_date": "2023-06-15",
        },
    ]
    good_tr = {
        "security_id": "SEC_V", "predecessor_isin": "INE200M01013", "successor_isin": "INE200M01021",
        "effective_date": "2023-06-15", "event_type": "isin_replacement", "evidence_status": "verified",
        "evidence_refs": [{"source_id": "TR1", "description": "d"}], "availability_date": "2023-06-20",
    }

    # Missing or empty transitions on multi-ISIN fails closed
    with pytest.raises(ValueError, match="requires explicit IdentityTransition"):
        IdentityRegistry.from_json_dict({"schema_version": IDENTITY_SCHEMA_VERSION, "mappings": base_maps})
    with pytest.raises(ValueError, match="requires explicit IdentityTransition"):
        IdentityRegistry.from_json_dict({"schema_version": IDENTITY_SCHEMA_VERSION, "mappings": base_maps, "transitions": []})
    # Null / wrong container / wrong element / bad refs list
    with pytest.raises(ValueError, match="'transitions' must be a list"):
        IdentityRegistry.from_json_dict({"schema_version": IDENTITY_SCHEMA_VERSION, "mappings": [], "transitions": None})
    with pytest.raises(ValueError, match="must be an object"):
        IdentityRegistry.from_json_dict({"schema_version": IDENTITY_SCHEMA_VERSION, "mappings": [], "transitions": ["bad"]})
    with pytest.raises(ValueError, match="evidence_refs must be a list"):
        IdentityRegistry.from_json_dict({"schema_version": IDENTITY_SCHEMA_VERSION, "mappings": base_maps, "transitions": [{**good_tr, "evidence_refs": "bad"}]})
    # Missing field / bad ISIN / bad effective date / self-loop / unverified
    with pytest.raises(ValueError, match="invalid transition"):
        IdentityRegistry.from_json_dict({"schema_version": IDENTITY_SCHEMA_VERSION, "mappings": base_maps, "transitions": [{}]})
    with pytest.raises(ValueError, match="check digit"):
        IdentityRegistry.from_json_dict({"schema_version": IDENTITY_SCHEMA_VERSION, "mappings": base_maps, "transitions": [{**good_tr, "successor_isin": "INE200M01022"}]})
    with pytest.raises(ValueError, match="must differ"):
        IdentityRegistry.from_json_dict({"schema_version": IDENTITY_SCHEMA_VERSION, "mappings": base_maps, "transitions": [{**good_tr, "successor_isin": "INE200M01013"}]})
    with pytest.raises(ValueError, match="disconnected"):
        IdentityRegistry.from_json_dict({"schema_version": IDENTITY_SCHEMA_VERSION, "mappings": base_maps, "transitions": [{**good_tr, "evidence_status": "observed_unverified", "evidence_refs": []}]})

    # Valid JSON load enforces strict PIT using transition availability_date (2023-06-20)
    p = tmp_path / "valid.json"
    p.write_text(json.dumps({"schema_version": IDENTITY_SCHEMA_VERSION, "mappings": base_maps, "transitions": [good_tr]}), encoding="utf-8")
    reg = IdentityRegistry.from_json_file(p)
    assert reg.resolve(date(2023, 6, 16), "NSE", "VBL", "INE200M01021", "EQ", as_of=date(2023, 6, 19)).status is ResolutionStatus.UNRESOLVED
    assert reg.resolve(date(2023, 6, 16), "NSE", "VBL", "INE200M01021", "EQ", as_of=date(2023, 6, 20)).status is ResolutionStatus.RESOLVED
    assert reg.resolve(date(2023, 6, 16), "NSE", "VBL", "INE200M01021", "EQ", as_of=date(2023, 6, 19), strict_pit=False).status is ResolutionStatus.EVIDENCE_UNAVAILABLE

    # Duplicate JSON key inside transitions rejected
    dup = tmp_path / "dup.json"
    dup.write_text('{"schema_version": 1, "mappings": [], "transitions": [{"a": 1, "a": 2}]}', encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate JSON key"):
        IdentityRegistry.from_json_file(dup)


def test_selection_and_availability():
    # Canonical LF bytes also work in Windows checkouts with autocrlf enabled.
    data = CONFIG_PATH.read_text(encoding="utf-8").encode("utf-8")
    assert hashlib.sha256(data).hexdigest() == CONFIG_SHA256
    payload = json.loads(data)
    assert len(payload["selected"]) == 60
    registry = IdentityRegistry.from_json_dict(payload)
    assert {m.security_id for m in registry.mappings}.isdisjoint(
        q["security_id"] for q in payload["quarantine"])
    assert {m.security_id for m in registry.mappings} | {
        q["security_id"] for q in payload["quarantine"]
    } == {f"SEC_{n:04d}" for n in range(1, 61)}
    for m in registry.mappings:
        args = (m.valid_from, "NSE", m.historical_symbol, m.historical_isin, "EQ")
        assert registry.resolve(*args).status is ResolutionStatus.RESOLVED
        result = registry.resolve(*args, as_of=m.valid_from)
        if m.historical_symbol == "ATGL":
            assert m.availability_date is None
            assert result.status is ResolutionStatus.UNRESOLVED
            assert result.security_id is None
        else:
            assert result.status is ResolutionStatus.RESOLVED


def test_isolation_and_dates():
    payload = json.loads(CONFIG_PATH.read_bytes())
    groups = {q["universe_ticker"]: q for q in payload["quarantine"]}
    assert set(groups) == {"AFFLE", "VBL", "NAVA"}
    assert [m["valid_from"] for m in groups["NAVA"]["mappings"][1:]] == ["2022-07-29", "2025-01-20"]
    split = groups["AFFLE"]["mappings"][1]
    assert split["corporate_event_date"] == "2021-10-07"
    assert split["valid_from"] == "2021-10-08"
    assert [(m["date_type"], m["valid_from"]) for m in groups["VBL"]["mappings"][1:]] == [
        ("record", "2023-06-15"), ("record", "2024-09-12")]
    for group in groups.values():
        assert all(t["evidence_status"] == "unresolved" for t in group["transitions"])
        with pytest.raises(ValueError, match="unverified cross-ISIN"):
            IdentityRegistry.from_json_dict(dict(schema_version=1, mappings=group["mappings"],
                                                 transitions=group["transitions"]))


def test_sources_and_series():
    payload = json.loads(CONFIG_PATH.read_bytes())
    mappings = payload["mappings"] + [m for q in payload["quarantine"] for m in q["mappings"]]
    assert all(m["trading_series"] == "EQ" for m in mappings)
    assert {k: v["sessions"] for k, v in payload["be_only"].items()} == {
        "AFFLE": 65, "ATGL": 178, "TECHNOE": 63, "PFOCUS": 116, "TRIDENT": 61}
    assert payload["excluded_concurrent_series"]["AFFLE"] == {"BL": "2022-10-03"}
    events = [m for m in mappings if m.get("event_verified")]
    assert len(events) == 9
    for m in events:
        ref = m["evidence_refs"][-1]
        assert ref["source_id"].startswith("identity_evidence/")
        assert ref["url"].startswith("https://")
        checksum = ref["description"].split(" SHA256 ")[-1]
        assert len(checksum) == 64 and len(bytes.fromhex(checksum)) == 32
        assert m["announcement_date"] is None or m["announcement_date"] < m["valid_from"]
