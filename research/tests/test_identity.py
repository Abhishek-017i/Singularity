"""Unit, boundary, evidence, point-in-time, and synthetic case-study tests for identity.py."""

from dataclasses import FrozenInstanceError
from datetime import date, datetime
import json
from pathlib import Path

import pytest

from research.data_pipeline.identity import (
    EligibilityStatus,
    EventType,
    EvidenceRef,
    EvidenceStatus,
    IDENTITY_SCHEMA_VERSION,
    IdentityMapping,
    IdentityRegistry,
    IdentityTransition,
    ResolutionStatus,
    validate_isin,
)


def _syn_ref(ref_id: str = "SYN-001") -> tuple[EvidenceRef, ...]:
    return (EvidenceRef(source_id=ref_id, description="Synthetic test evidence", source_type="synthetic"),)


def _make_mapping(**overrides) -> IdentityMapping:
    base = dict(
        security_id="SEC_0001",
        universe_ticker="INFY",
        exchange="NSE",
        historical_symbol="INFY",
        historical_isin="INE009A01021",
        valid_from=date(2021, 1, 1),
        valid_to=date(2025, 12, 31),
        trading_series="EQ",
        event_type=EventType.INITIAL_OBSERVATION,
        evidence_status=EvidenceStatus.VERIFIED,
        evidence_refs=_syn_ref(),
        effective_date=date(2021, 1, 1),
        announcement_date=date(2020, 12, 15),
        availability_date=date(2021, 1, 1),
        provenance="synthetic_fixture",
    )
    base.update(overrides)
    return IdentityMapping(**base)


def test_temporal_boundaries_and_leap_day():
    m = _make_mapping(valid_from=date(2024, 2, 28), valid_to=date(2024, 3, 1))
    reg = IdentityRegistry([m])
    assert reg.resolve(date(2024, 2, 27), "NSE", "INFY", "INE009A01021", "EQ").status is ResolutionStatus.OUTSIDE_VALIDITY_INTERVAL
    assert reg.resolve(date(2024, 2, 28), "NSE", "INFY", "INE009A01021", "EQ").status is ResolutionStatus.RESOLVED
    assert reg.resolve(date(2024, 2, 29), "NSE", "INFY", "INE009A01021", "EQ").status is ResolutionStatus.RESOLVED
    assert reg.resolve(date(2024, 3, 1), "NSE", "INFY", "INE009A01021", "EQ").status is ResolutionStatus.RESOLVED
    assert reg.resolve(date(2024, 3, 2), "NSE", "INFY", "INE009A01021", "EQ").status is ResolutionStatus.OUTSIDE_VALIDITY_INTERVAL

    # Single-day interval
    one = _make_mapping(valid_from=date(2024, 7, 8), valid_to=date(2024, 7, 8))
    reg_one = IdentityRegistry([one])
    assert reg_one.resolve(date(2024, 7, 8), "NSE", "INFY", "INE009A01021", "EQ").status is ResolutionStatus.RESOLVED
    assert reg_one.resolve(date(2024, 7, 9), "NSE", "INFY", "INE009A01021", "EQ").status is ResolutionStatus.OUTSIDE_VALIDITY_INTERVAL

    # Reversed interval rejected
    with pytest.raises(ValueError, match="reversed validity interval"):
        _make_mapping(valid_from=date(2024, 7, 10), valid_to=date(2024, 7, 5))


def test_overlapping_and_duplicate_mappings_rejected():
    a = _make_mapping(security_id="SEC_0001", valid_from=date(2021, 1, 1), valid_to=date(2022, 6, 30))
    b = _make_mapping(security_id="SEC_0002", valid_from=date(2022, 6, 30), valid_to=date(2023, 12, 31))
    with pytest.raises(ValueError, match="overlapping mappings"):
        IdentityRegistry([a, b])

    with pytest.raises(ValueError, match="duplicate mapping"):
        IdentityRegistry([a, a])


def test_same_isin_rename_and_cross_isin_verified_vs_unverified():
    # Synthetic ETERNAL / ZOMATO same-ISIN rename (adjacent non-overlapping handoff)
    z1 = _make_mapping(
        security_id="SEC_ETERNAL", universe_ticker="ETERNAL",
        historical_symbol="ZOMATO", historical_isin="INE758T01015",
        valid_from=date(2021, 7, 23), valid_to=date(2025, 4, 8),
        effective_date=date(2021, 7, 23),
    )
    z2 = _make_mapping(
        security_id="SEC_ETERNAL", universe_ticker="ETERNAL",
        historical_symbol="ETERNAL", historical_isin="INE758T01015",
        valid_from=date(2025, 4, 9), valid_to=None,
        event_type=EventType.SYMBOL_RENAME, effective_date=date(2025, 4, 9),
        announcement_date=date(2025, 4, 1), availability_date=date(2025, 4, 9),
    )
    reg = IdentityRegistry([z2, z1])  # Reversed order must be deterministic
    r_old = reg.resolve(date(2025, 4, 8), "NSE", "ZOMATO", "INE758T01015", "EQ")
    r_new = reg.resolve(date(2025, 4, 9), "NSE", "ETERNAL", "INE758T01015", "EQ")
    assert r_old.status is ResolutionStatus.RESOLVED and r_old.security_id == "SEC_ETERNAL"
    assert r_new.status is ResolutionStatus.RESOLVED and r_new.security_id == "SEC_ETERNAL"

    # Cross-ISIN continuity requires VERIFIED evidence on all records for that security_id
    v1 = _make_mapping(
        security_id="SEC_VBL", universe_ticker="VBL",
        historical_symbol="VBL", historical_isin="INE200M01013",
        valid_from=date(2021, 1, 1), valid_to=date(2023, 6, 14),
        evidence_status=EvidenceStatus.OBSERVED_UNVERIFIED, evidence_refs=(),
    )
    v2 = _make_mapping(
        security_id="SEC_VBL", universe_ticker="VBL",
        historical_symbol="VBL", historical_isin="INE200M01039",
        valid_from=date(2024, 9, 12), valid_to=None,
        event_type=EventType.ISIN_REPLACEMENT,
    )
    with pytest.raises(ValueError, match="unverified cross-ISIN"):
        IdentityRegistry([v1, v2])

    # Verified cross-ISIN chain (synthetic VBL 3-ISIN sequence) succeeds
    v1_ok = _make_mapping(
        security_id="SEC_VBL", universe_ticker="VBL",
        historical_symbol="VBL", historical_isin="INE200M01013",
        valid_from=date(2021, 1, 1), valid_to=date(2023, 6, 14),
    )
    v2_ok = _make_mapping(
        security_id="SEC_VBL", universe_ticker="VBL",
        historical_symbol="VBL", historical_isin="INE200M01021",
        valid_from=date(2023, 6, 15), valid_to=date(2024, 9, 11),
        event_type=EventType.ISIN_REPLACEMENT,
    )
    v3_ok = _make_mapping(
        security_id="SEC_VBL", universe_ticker="VBL",
        historical_symbol="VBL", historical_isin="INE200M01039",
        valid_from=date(2024, 9, 12), valid_to=date(2025, 12, 31),
        event_type=EventType.ISIN_REPLACEMENT,
    )
    t12 = IdentityTransition("SEC_VBL", "INE200M01013", "INE200M01021", date(2023, 6, 15), EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _syn_ref("SYN-T1"), date(2023, 6, 15))
    t23 = IdentityTransition("SEC_VBL", "INE200M01021", "INE200M01039", date(2024, 9, 12), EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _syn_ref("SYN-T2"), date(2024, 9, 12))
    # Omitting transitions on a multi-ISIN security_id must fail closed
    with pytest.raises(ValueError, match="requires explicit IdentityTransition"):
        IdentityRegistry([v3_ok, v1_ok, v2_ok])
    reg_vbl = IdentityRegistry([v3_ok, v1_ok, v2_ok], transitions=[t12, t23])
    assert reg_vbl.resolve(date(2023, 6, 14), "NSE", "VBL", "INE200M01013", "EQ").security_id == "SEC_VBL"
    assert reg_vbl.resolve(date(2023, 6, 15), "NSE", "VBL", "INE200M01021", "EQ").security_id == "SEC_VBL"
    assert reg_vbl.resolve(date(2024, 9, 12), "NSE", "VBL", "INE200M01039", "EQ").security_id == "SEC_VBL"


def test_point_in_time_no_future_leakage_and_unknown_availability():
    m_future = _make_mapping(
        availability_date=date(2025, 4, 15),
        announcement_date=date(2025, 4, 10),
    )
    reg = IdentityRegistry([m_future])
    # Retrospective succeeds
    assert reg.resolve(date(2025, 4, 9), "NSE", "INFY", "INE009A01021", "EQ").status is ResolutionStatus.RESOLVED
    # Diagnostic mode (strict_pit=False) before availability returns EVIDENCE_UNAVAILABLE
    pit_early = reg.resolve(date(2025, 4, 9), "NSE", "INFY", "INE009A01021", "EQ", as_of=date(2025, 4, 12), strict_pit=False)
    assert pit_early.status is ResolutionStatus.EVIDENCE_UNAVAILABLE
    # Default strict PIT mode returns UNRESOLVED with zero leakage
    pit_strict = reg.resolve(date(2025, 4, 9), "NSE", "INFY", "INE009A01021", "EQ", as_of=date(2025, 4, 12))
    assert pit_strict.status is ResolutionStatus.UNRESOLVED and pit_strict.candidate_security_ids == ()
    # Point-in-time on/after availability succeeds
    pit_ok = reg.resolve(date(2025, 4, 9), "NSE", "INFY", "INE009A01021", "EQ", as_of=date(2025, 4, 15))
    assert pit_ok.status is ResolutionStatus.RESOLVED

    # Unknown availability_date is conservatively unavailable in point-in-time mode
    reg_unk = IdentityRegistry([_make_mapping(availability_date=None)])
    assert reg_unk.resolve(date(2024, 7, 8), "NSE", "INFY", "INE009A01021", "EQ", as_of=date(2025, 1, 1), strict_pit=False).status is ResolutionStatus.EVIDENCE_UNAVAILABLE
    assert reg_unk.resolve(date(2024, 7, 8), "NSE", "INFY", "INE009A01021", "EQ", as_of=date(2025, 1, 1)).status is ResolutionStatus.UNRESOLVED


def test_non_eq_eligibility_separation_and_conflict_handling():
    # Synthetic TECHNOE BE observation: identity resolves, eligibility is INELIGIBLE_NON_EQ
    be = _make_mapping(
        security_id="SEC_TECHNOE", universe_ticker="TECHNOE",
        historical_symbol="TECHNOE", historical_isin="INE285K01026",
        trading_series="BE", valid_from=date(2024, 6, 7), valid_to=date(2024, 9, 6),
        event_type=EventType.SERIES_CHANGE,
    )
    reg = IdentityRegistry([be])
    res_be = reg.resolve(date(2024, 7, 8), "NSE", "TECHNOE", "INE285K01026", "BE")
    assert res_be.status is ResolutionStatus.RESOLVED
    assert res_be.eligibility is EligibilityStatus.INELIGIBLE_NON_EQ
    assert res_be.security_id == "SEC_TECHNOE"

    # Ticker matching a DIFFERENT ISIN returns CONFLICTING_EVIDENCE (never matches by ticker alone)
    reg_infy = IdentityRegistry([_make_mapping()])
    res_conf = reg_infy.resolve(date(2024, 7, 8), "NSE", "INFY", "INE758T01015", "EQ")
    assert res_conf.status is ResolutionStatus.CONFLICTING_EVIDENCE
    assert res_conf.security_id is None

    # Missing ISIN returns UNRESOLVED
    assert reg_infy.resolve(date(2024, 7, 8), "NSE", "INFY", None, "EQ").status is ResolutionStatus.UNRESOLVED

    # Conflicting / unverified evidence states do NOT resolve
    reg_unv = IdentityRegistry([_make_mapping(evidence_status=EvidenceStatus.OBSERVED_UNVERIFIED, evidence_refs=())])
    assert reg_unv.resolve(date(2024, 7, 8), "NSE", "INFY", "INE009A01021", "EQ").status is ResolutionStatus.UNRESOLVED
    reg_con = IdentityRegistry([_make_mapping(evidence_status=EvidenceStatus.CONFLICTING, evidence_refs=())])
    assert reg_con.resolve(date(2024, 7, 8), "NSE", "INFY", "INE009A01021", "EQ").status is ResolutionStatus.CONFLICTING_EVIDENCE


def test_validation_json_loading_and_immutability(tmp_path: Path):
    # Check-digit validation
    assert validate_isin("INE009A01021") == "INE009A01021"
    with pytest.raises(ValueError, match="check digit"):
        validate_isin("INE009A01022")
    with pytest.raises(ValueError, match="invalid ISIN"):
        validate_isin("BAD")

    # Reject datetime subclass as date
    with pytest.raises(ValueError, match="invalid date type"):
        _make_mapping(valid_from=datetime(2024, 1, 1, 0, 0))  # type: ignore[arg-type]

    # Verified requires evidence_refs
    with pytest.raises(ValueError, match="evidence_ref"):
        _make_mapping(evidence_status=EvidenceStatus.VERIFIED, evidence_refs=())

    # Frozen immutability
    m = _make_mapping()
    with pytest.raises(FrozenInstanceError):
        m.historical_symbol = "OTHER"  # type: ignore[misc]

    # Duplicate JSON key rejected
    dup_json = tmp_path / "dup.json"
    dup_json.write_text('{"schema_version": 1, "schema_version": 1, "mappings": []}', encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate JSON key"):
        IdentityRegistry.from_json_file(dup_json)

    # Unsupported schema version rejected
    bad_ver = tmp_path / "ver.json"
    bad_ver.write_text(json.dumps({"schema_version": 99, "mappings": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported schema_version"):
        IdentityRegistry.from_json_file(bad_ver)

    # Valid round-trip load
    good = tmp_path / "good.json"
    good.write_text(
        json.dumps({
            "schema_version": IDENTITY_SCHEMA_VERSION,
            "mappings": [{
                "security_id": "SEC_0001",
                "universe_ticker": "INFY",
                "exchange": "NSE",
                "historical_symbol": "INFY",
                "historical_isin": "INE009A01021",
                "valid_from": "2021-01-01",
                "valid_to": "2025-12-31",
                "trading_series": "EQ",
                "event_type": "initial_observation",
                "evidence_status": "verified",
                "evidence_refs": [{"source_id": "SYN-1", "description": "Synthetic"}],
                "effective_date": "2021-01-01",
            }],
        }),
        encoding="utf-8",
    )
    reg = IdentityRegistry.from_json_file(good)
    assert len(reg.mappings) == 1
    assert reg.resolve(date(2024, 7, 8), "NSE", "INFY", "INE009A01021", "EQ").status is ResolutionStatus.RESOLVED
