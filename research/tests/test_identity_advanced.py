"""Adversarial, cross-ISIN, point-in-time noninterference, and coverage-closure tests for identity.py."""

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
    _parse_strict_date,
)


def _ref(sid: str = "SYN-1", desc: str = "Synthetic", stype: str = "synthetic", url: str | None = None) -> tuple[EvidenceRef, ...]:
    return (EvidenceRef(source_id=sid, description=desc, source_type=stype, url=url),)


def _m(**kw) -> IdentityMapping:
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
        evidence_refs=_ref(),
        effective_date=date(2021, 1, 1),
        announcement_date=date(2020, 12, 15),
        availability_date=date(2021, 1, 1),
        provenance="synthetic",
    )
    base.update(kw)
    return IdentityMapping(**base)


def test_cross_isin_requires_explicit_transition_event_type():
    # Two verified mappings with DIFFERENT ISINs and event_type=INITIAL_OBSERVATION must be rejected!
    a = _m(security_id="SEC_X", historical_isin="INE009A01021", valid_from=date(2021, 1, 1), valid_to=date(2022, 12, 31))
    b = _m(security_id="SEC_X", historical_isin="INE758T01015", valid_from=date(2023, 1, 1), valid_to=date(2025, 12, 31))
    with pytest.raises(ValueError, match="missing explicit transition event_type"):
        IdentityRegistry([a, b])

    # With explicit ISIN_REPLACEMENT + IdentityTransition on the successor ISIN, it succeeds.
    b_ok = _m(
        security_id="SEC_X", historical_isin="INE758T01015",
        valid_from=date(2023, 1, 1), valid_to=date(2025, 12, 31),
        event_type=EventType.ISIN_REPLACEMENT,
    )
    tr_ok = IdentityTransition("SEC_X", "INE009A01021", "INE758T01015", date(2023, 1, 1), EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _ref("SYN-TR"), date(2023, 1, 1))
    with pytest.raises(ValueError, match="requires explicit IdentityTransition"):
        IdentityRegistry([a, b_ok])
    reg = IdentityRegistry([a, b_ok], transitions=[tr_ok])
    assert reg.resolve(date(2023, 6, 1), "NSE", "INFY", "INE758T01015", "EQ").security_id == "SEC_X"


def test_conflicting_isin_ownership_across_symbols_or_series_rejected():
    # Same (exchange, ISIN) overlapping under TWO DIFFERENT security_ids even with different symbol/series!
    a = _m(security_id="SEC_A", historical_symbol="SYM1", trading_series="EQ", valid_from=date(2021, 1, 1), valid_to=date(2023, 6, 30))
    b = _m(security_id="SEC_B", historical_symbol="SYM2", trading_series="BE", valid_from=date(2023, 6, 1), valid_to=date(2024, 12, 31))
    with pytest.raises(ValueError, match="conflicting ISIN ownership"):
        IdentityRegistry([a, b])

    # Same security_id MAY legitimately hold concurrent EQ and BE series for same ISIN.
    b_same = _m(security_id="SEC_A", historical_symbol="SYM1", trading_series="BE", valid_from=date(2023, 6, 1), valid_to=date(2024, 12, 31))
    reg = IdentityRegistry([a, b_same])
    assert reg.resolve(date(2023, 6, 15), "NSE", "SYM1", "INE009A01021", "EQ").eligibility is EligibilityStatus.ELIGIBLE_EQ
    assert reg.resolve(date(2023, 6, 15), "NSE", "SYM1", "INE009A01021", "BE").eligibility is EligibilityStatus.INELIGIBLE_NON_EQ

    # Different exchanges do NOT conflict.
    b_bse = _m(security_id="SEC_B", exchange="BSE", historical_symbol="SYM1", trading_series="EQ", valid_from=date(2021, 1, 1), valid_to=date(2023, 6, 30))
    reg_ex = IdentityRegistry([a, b_bse])
    assert reg_ex.resolve(date(2022, 1, 1), "NSE", "SYM1", "INE009A01021", "EQ").security_id == "SEC_A"
    assert reg_ex.resolve(date(2022, 1, 1), "BSE", "SYM1", "INE009A01021", "EQ").security_id == "SEC_B"


def test_point_in_time_future_evidence_noninterference():
    base_m = _m(security_id="SEC_A", valid_from=date(2021, 1, 1), valid_to=date(2024, 12, 31), availability_date=date(2021, 1, 1))
    future_rename = _m(
        security_id="SEC_A", historical_symbol="INFY_NEW",
        valid_from=date(2025, 1, 1), valid_to=date(2025, 12, 31),
        event_type=EventType.SYMBOL_RENAME, availability_date=date(2025, 1, 2),
    )
    future_conflict = _m(
        security_id="SEC_C", historical_symbol="OTHR", historical_isin="INE758T01015",
        valid_from=date(2024, 1, 1), valid_to=date(2024, 12, 31),
        availability_date=date(2025, 6, 1),
    )
    reg_hist = IdentityRegistry([base_m])
    reg_full = IdentityRegistry([base_m, future_rename, future_conflict])

    as_of = date(2024, 6, 15)
    for query in (
        (date(2024, 6, 1), "NSE", "INFY", "INE009A01021", "EQ"),
        (date(2024, 6, 1), "NSE", "OTHR", "INE009A01021", "EQ"),
        (date(2025, 2, 1), "NSE", "INFY_NEW", "INE009A01021", "EQ"),
    ):
        r1 = reg_hist.resolve(*query, as_of=as_of)
        r2 = reg_full.resolve(*query, as_of=as_of)
        # Future security_id must NEVER leak into candidate_security_ids (both strict & diagnostic modes)
        assert "SEC_C" not in r2.candidate_security_ids
        assert "SEC_C" not in reg_full.resolve(*query, as_of=as_of, strict_pit=False).candidate_security_ids
        assert r1.security_id == r2.security_id
        if query[2] == "INFY_NEW":
            r2_diag = reg_full.resolve(*query, as_of=as_of, strict_pit=False)
            assert r2_diag.status is ResolutionStatus.EVIDENCE_UNAVAILABLE
            assert r2_diag.candidate_security_ids == ()
            assert r2.status is ResolutionStatus.UNRESOLVED
            assert r2.candidate_security_ids == ()


def test_strict_validation_and_coverage_closure(tmp_path: Path):
    # _parse_strict_date edge cases
    assert _parse_strict_date(None, "x", allow_none=True) is None
    with pytest.raises(ValueError, match="missing required date"):
        _parse_strict_date(None, "x")
    with pytest.raises(ValueError, match="invalid ISO date format"):
        _parse_strict_date("2024/01/01", "x")
    with pytest.raises(ValueError, match="invalid calendar date"):
        _parse_strict_date("2023-02-29", "x")

    # _require_non_empty_str edge cases (type, blank, control char)
    with pytest.raises(ValueError, match="expected str"):
        EvidenceRef(source_id=123, description="d")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="blank value"):
        EvidenceRef(source_id="   ", description="d")
    with pytest.raises(ValueError, match="control character"):
        EvidenceRef(source_id="BAD\x00ID", description="d")
    assert EvidenceRef(source_id="S1", description="d", url="https://example.com").url == "https://example.com"

    # IdentityMapping constructor guards
    with pytest.raises(ValueError, match="invalid security_id"):
        _m(security_id="bad")
    with pytest.raises(ValueError, match="invalid event_type"):
        _m(event_type="listing")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="invalid evidence_status"):
        _m(evidence_status="verified")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="tuple of EvidenceRef"):
        _m(evidence_refs=[])  # type: ignore[arg-type]

    # IdentityRegistry JSON loader guards
    with pytest.raises(ValueError, match="JSON object"):
        IdentityRegistry.from_json_dict([])
    with pytest.raises(ValueError, match="must be a list"):
        IdentityRegistry.from_json_dict({"schema_version": IDENTITY_SCHEMA_VERSION, "mappings": {}})
    with pytest.raises(ValueError, match="must be an object"):
        IdentityRegistry.from_json_dict({"schema_version": IDENTITY_SCHEMA_VERSION, "mappings": ["bad"]})
    with pytest.raises(ValueError, match="evidence_refs must be a list"):
        IdentityRegistry.from_json_dict({"schema_version": IDENTITY_SCHEMA_VERSION, "mappings": [{"evidence_refs": "bad"}]})
    with pytest.raises(ValueError, match="invalid mapping"):
        IdentityRegistry.from_json_dict({"schema_version": IDENTITY_SCHEMA_VERSION, "mappings": [{}]})

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not-json", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid identity JSON"):
        IdentityRegistry.from_json_file(bad_json)

    # Disjoint before-date overlap check + unknown symbol resolution + immutability
    m1 = _m(valid_from=date(2021, 1, 1), valid_to=date(2021, 12, 31))
    m2 = _m(valid_from=date(2023, 1, 1), valid_to=date(2023, 12, 31))
    src_list = [m2, m1]
    reg = IdentityRegistry(src_list)
    assert reg.mappings == IdentityRegistry([m1, m2]).mappings
    src_list.clear()  # Mutating original list cannot affect registry!
    assert len(reg.mappings) == 2
    assert reg.resolve(date(2022, 6, 1), "NSE", "NOPE", "INE758T01015", "EQ").status is ResolutionStatus.UNRESOLVED
    assert reg.resolve(date(2022, 6, 1), "NSE", "INFY", "INE009A01021", "EQ").status is ResolutionStatus.OUTSIDE_VALIDITY_INTERVAL
    with pytest.raises(FrozenInstanceError):
        m1.effective_date = date(2022, 1, 1)  # type: ignore[misc]


def test_identity_transition_validation_guards():
    with pytest.raises(ValueError, match="invalid security_id"):
        IdentityTransition("bad", "INE009A01021", "INE758T01015", date(2023, 1, 1), EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _ref())
    with pytest.raises(ValueError, match="must differ"):
        IdentityTransition("SEC_X", "INE009A01021", "INE009A01021", date(2023, 1, 1), EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _ref())
    with pytest.raises(ValueError, match="invalid cross-ISIN transition event_type"):
        IdentityTransition("SEC_X", "INE009A01021", "INE758T01015", date(2023, 1, 1), EventType.SYMBOL_RENAME, EvidenceStatus.VERIFIED, _ref())
    with pytest.raises(ValueError, match="invalid evidence_status"):
        IdentityTransition("SEC_X", "INE009A01021", "INE758T01015", date(2023, 1, 1), EventType.ISIN_REPLACEMENT, "verified", _ref())  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="tuple of EvidenceRef"):
        IdentityTransition("SEC_X", "INE009A01021", "INE758T01015", date(2023, 1, 1), EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, [])  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="require at least one evidence_ref"):
        IdentityTransition("SEC_X", "INE009A01021", "INE758T01015", date(2023, 1, 1), EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, ())
    tr_none = IdentityTransition("SEC_X", "INE009A01021", "INE758T01015", date(2023, 1, 1), EventType.ISIN_REPLACEMENT, EvidenceStatus.OBSERVED_UNVERIFIED, (), None)
    assert tr_none.is_available_as_of(date(2025, 1, 1)) is False
    tr_ok = IdentityTransition("SEC_X", "INE009A01021", "INE758T01015", date(2023, 1, 1), EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _ref(), date(2023, 1, 2))
    assert tr_ok.is_available_as_of(date(2023, 1, 1)) is False
    assert tr_ok.is_available_as_of(date(2023, 1, 2)) is True


def test_transition_level_pit_and_future_observation():
    """Both mappings available historically, but connecting transition available later."""
    m1 = _m(security_id="SEC_P", historical_symbol="VBL", historical_isin="INE009A01021", valid_from=date(2021, 1, 1), valid_to=date(2022, 12, 31), availability_date=date(2021, 1, 1))
    m2 = _m(security_id="SEC_P", historical_symbol="VBL", historical_isin="INE758T01015", valid_from=date(2023, 1, 1), valid_to=date(2023, 12, 31), event_type=EventType.ISIN_REPLACEMENT, availability_date=date(2023, 1, 1))
    m3 = _m(security_id="SEC_P", historical_symbol="VBL", historical_isin="INE214T01019", valid_from=date(2024, 1, 1), valid_to=date(2025, 12, 31), event_type=EventType.ISIN_REPLACEMENT, availability_date=date(2024, 1, 1))
    t12 = IdentityTransition("SEC_P", "INE009A01021", "INE758T01015", date(2023, 1, 1), EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _ref("T12"), date(2023, 2, 1))
    t23 = IdentityTransition("SEC_P", "INE758T01015", "INE214T01019", date(2024, 1, 1), EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _ref("T23"), date(2024, 1, 5))
    reg = IdentityRegistry([m1, m2, m3], transitions=[t12, t23])

    # Before t12 availability: m2 does NOT expose shared SEC_P continuity!
    r_before = reg.resolve(date(2023, 1, 15), "NSE", "VBL", "INE758T01015", "EQ", as_of=date(2023, 1, 31))
    assert r_before.status is ResolutionStatus.UNRESOLVED and r_before.security_id is None and r_before.candidate_security_ids == ()
    # On t12 availability: m2 resolves!
    r_on = reg.resolve(date(2023, 1, 15), "NSE", "VBL", "INE758T01015", "EQ", as_of=date(2023, 2, 1))
    assert r_on.status is ResolutionStatus.RESOLVED and r_on.security_id == "SEC_P"
    # Diagnostic mode returns EVIDENCE_UNAVAILABLE
    r_diag = reg.resolve(date(2023, 1, 15), "NSE", "VBL", "INE758T01015", "EQ", as_of=date(2023, 1, 31), strict_pit=False)
    assert r_diag.status is ResolutionStatus.EVIDENCE_UNAVAILABLE and r_diag.candidate_security_ids == ()
    # Future observation (trading_date > as_of) fails closed in default strict PIT mode
    r_fut = reg.resolve(date(2024, 6, 1), "NSE", "VBL", "INE214T01019", "EQ", as_of=date(2024, 1, 10))
    assert r_fut.status is ResolutionStatus.UNRESOLVED and r_fut.reason == "future_observation_after_as_of"
