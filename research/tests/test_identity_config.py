"""Synthetic transition parser and strict PIT checks."""

from datetime import date
import json
from pathlib import Path

import pytest

from research.data_pipeline.identity import IDENTITY_SCHEMA_VERSION, IdentityRegistry, ResolutionStatus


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
