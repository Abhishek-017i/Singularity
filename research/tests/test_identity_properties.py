"""Hypothesis property-based tests for research/data_pipeline/identity.py.

Runs 10 properties x 1,000 examples = 10,000 deterministic generated examples.
"""

from datetime import date, timedelta

from hypothesis import HealthCheck, given, settings, strategies as st
import pytest

from research.data_pipeline.identity import (
    EligibilityStatus,
    EventType,
    EvidenceRef,
    EvidenceStatus,
    IdentityMapping,
    IdentityRegistry,
    ResolutionStatus,
    validate_isin,
)


_HYP = settings(max_examples=1000, derandomize=True, deadline=None, suppress_health_check=[HealthCheck.too_slow])
_BASE_REF = (EvidenceRef(source_id="HYP-1", description="Synthetic property test"),)
_DATES = st.dates(min_value=date(2021, 1, 1), max_value=date(2025, 12, 31))
_SERIES = st.sampled_from(["EQ", "BE", "BZ", "BL", "GS"])


def _ref_isin_check_digit(body11: str) -> int:
    expanded = []
    for ch in body11:
        if "A" <= ch <= "Z":
            expanded.append(str(ord(ch) - ord("A") + 10))
        else:
            expanded.append(ch)
    s = "".join(expanded)
    total = 0
    for i, ch in enumerate(reversed(s)):
        d = int(ch)
        if i % 2 == 0:
            d *= 2
            d = d - 9 if d >= 10 else d
        total += d
    return (10 - (total % 10)) % 10


def _mk_mapping(valid_from: date, valid_to: date | None, avail: date | None = date(2021, 1, 1), series: str = "EQ") -> IdentityMapping:
    return IdentityMapping(
        security_id="SEC_PROP",
        universe_ticker="INFY",
        exchange="NSE",
        historical_symbol="INFY",
        historical_isin="INE009A01021",
        valid_from=valid_from,
        valid_to=valid_to,
        trading_series=series,
        event_type=EventType.INITIAL_OBSERVATION,
        evidence_status=EvidenceStatus.VERIFIED,
        evidence_refs=_BASE_REF,
        effective_date=valid_from,
        availability_date=avail,
    )


@_HYP
@given(body=st.from_regex(r"[A-Z]{2}[A-Z0-9]{9}", fullmatch=True))
def test_hyp_isin_check_digit_matches_independent_oracle(body: str):
    chk = _ref_isin_check_digit(body)
    valid = f"{body}{chk}"
    assert validate_isin(valid) == valid
    bad = f"{body}{(chk + 1) % 10}"
    with pytest.raises(ValueError, match="check digit"):
        validate_isin(bad)


@_HYP
@given(d1=_DATES, span=st.integers(min_value=0, max_value=365), q=_DATES)
def test_hyp_interval_membership_closed_inclusive(d1: date, span: int, q: date):
    d2 = d1 + timedelta(days=span)
    m = _mk_mapping(d1, d2)
    assert m.covers(q) == (d1 <= q <= d2)


@_HYP
@given(d1=_DATES, span=st.integers(min_value=0, max_value=365))
def test_hyp_exact_match_resolves_deterministically(d1: date, span: int):
    d2 = d1 + timedelta(days=span)
    reg = IdentityRegistry([_mk_mapping(d1, d2)])
    r1 = reg.resolve(d1, "NSE", "INFY", "INE009A01021", "EQ")
    r2 = reg.resolve(d1, "NSE", "INFY", "INE009A01021", "EQ")
    assert r1 == r2
    assert r1.status is ResolutionStatus.RESOLVED
    assert r1.security_id == "SEC_PROP"


@_HYP
@given(d1=_DATES, span=st.integers(min_value=0, max_value=180), series=_SERIES)
def test_hyp_eligibility_independent_of_identity_resolution(d1: date, span: int, series: str):
    d2 = d1 + timedelta(days=span)
    reg = IdentityRegistry([_mk_mapping(d1, d2, series=series)])
    res = reg.resolve(d1, "NSE", "INFY", "INE009A01021", series)
    assert res.status is ResolutionStatus.RESOLVED
    expected_elig = EligibilityStatus.ELIGIBLE_EQ if series == "EQ" else EligibilityStatus.INELIGIBLE_NON_EQ
    assert res.eligibility is expected_elig


@_HYP
@given(avail=_DATES, as_of=_DATES, q=_DATES)
def test_hyp_point_in_time_availability_boundary(avail: date, as_of: date, q: date):
    m = _mk_mapping(date(2021, 1, 1), date(2025, 12, 31), avail=avail)
    reg = IdentityRegistry([m])
    res = reg.resolve(q, "NSE", "INFY", "INE009A01021", "EQ", as_of=as_of, strict_pit=False)
    if as_of < avail:
        assert res.status is ResolutionStatus.EVIDENCE_UNAVAILABLE
        assert res.candidate_security_ids == ()
    else:
        assert res.status is ResolutionStatus.RESOLVED


@_HYP
@given(d1=_DATES, gap=st.integers(min_value=1, max_value=100))
def test_hyp_configuration_permutation_invariance(d1: date, gap: int):
    m1 = _mk_mapping(d1, d1)
    m2 = _mk_mapping(d1 + timedelta(days=gap), d1 + timedelta(days=gap + 10))
    reg_a = IdentityRegistry([m1, m2])
    reg_b = IdentityRegistry([m2, m1])
    assert reg_a.mappings == reg_b.mappings


@_HYP
@given(d1=_DATES, extra=st.integers(min_value=1, max_value=365))
def test_hyp_reversed_interval_always_rejected(d1: date, extra: int):
    with pytest.raises(ValueError, match="reversed validity interval"):
        _mk_mapping(d1 + timedelta(days=extra), d1)


@_HYP
@given(d1=_DATES, status=st.sampled_from([EvidenceStatus.OBSERVED_UNVERIFIED, EvidenceStatus.UNRESOLVED, EvidenceStatus.CONFLICTING]))
def test_hyp_non_verified_evidence_never_resolves(d1: date, status: EvidenceStatus):
    m = IdentityMapping(
        security_id="SEC_PROP", universe_ticker="INFY", exchange="NSE",
        historical_symbol="INFY", historical_isin="INE009A01021",
        valid_from=d1, valid_to=d1, trading_series="EQ",
        event_type=EventType.INITIAL_OBSERVATION, evidence_status=status,
        evidence_refs=(), effective_date=d1, availability_date=d1,
    )
    res = IdentityRegistry([m]).resolve(d1, "NSE", "INFY", "INE009A01021", "EQ")
    assert res.status is not ResolutionStatus.RESOLVED
    assert res.security_id is None


@_HYP
@given(q=_DATES, as_of=_DATES)
def test_hyp_unknown_availability_never_resolves_pit(q: date, as_of: date):
    m = _mk_mapping(date(2021, 1, 1), date(2025, 12, 31), avail=None)
    res = IdentityRegistry([m]).resolve(q, "NSE", "INFY", "INE009A01021", "EQ", as_of=as_of, strict_pit=False)
    assert res.status is ResolutionStatus.EVIDENCE_UNAVAILABLE
    assert res.candidate_security_ids == ()


@_HYP
@given(q=_DATES)
def test_hyp_future_mapping_never_leaks_candidate_id(q: date):
    reg_empty = IdentityRegistry([])
    reg_future = IdentityRegistry([
        IdentityMapping(
            security_id="SEC_FUT", universe_ticker="INFY", exchange="NSE",
            historical_symbol="INFY", historical_isin="INE009A01021",
            valid_from=date(2021, 1, 1), valid_to=date(2025, 12, 31),
            trading_series="EQ", event_type=EventType.INITIAL_OBSERVATION,
            evidence_status=EvidenceStatus.VERIFIED, evidence_refs=_BASE_REF,
            effective_date=date(2021, 1, 1), availability_date=date(2026, 1, 1),
        )
    ])
    r0 = reg_empty.resolve(q, "NSE", "INFY", "INE009A01021", "EQ", as_of=date(2025, 12, 31))
    r1 = reg_future.resolve(q, "NSE", "INFY", "INE009A01021", "EQ", as_of=date(2025, 12, 31))
    assert r0.security_id == r1.security_id is None
    assert r1.candidate_security_ids == ()
