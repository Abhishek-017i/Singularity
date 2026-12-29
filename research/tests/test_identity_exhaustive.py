"""Bounded exhaustive verification profiles A-E for research/data_pipeline/identity.py."""

from datetime import date
import itertools

from research.data_pipeline.identity import (
    EventType,
    EvidenceRef,
    EvidenceStatus,
    IdentityMapping,
    IdentityRegistry,
    IdentityTransition,
)
from research.tests.support.reference_identity import RefMapping, ref_resolve


_REF = (EvidenceRef(source_id="EXH-1", description="Synthetic exhaustive"),)
_ISIN_A = "INE009A01021"
_ISIN_B = "INE758T01015"


def test_profile_a_temporal_interval_membership():
    dates = (date(2024, 1, 1), date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4))
    checked = 0
    for vf, vt in itertools.product(dates, dates):
        if vf > vt:
            continue
        m = IdentityMapping("SEC_1", "INFY", "NSE", "INFY", _ISIN_A, vf, vt, "EQ", EventType.INITIAL_OBSERVATION, EvidenceStatus.VERIFIED, _REF, vf)
        reg = IdentityRegistry([m])
        rm = [RefMapping("SEC_1", "INFY", "NSE", "INFY", _ISIN_A, vf, vt, "EQ", "verified", None)]
        for q in dates:
            pr = reg.resolve(q, "NSE", "INFY", _ISIN_A, "EQ")
            rr = ref_resolve(rm, q, "NSE", "INFY", _ISIN_A, "EQ")
            assert (pr.status.value, pr.security_id) == (rr.status, rr.security_id)
            checked += 1
    assert checked == 10 * 4


def test_profile_b_security_ownership_matrix():
    secs = ("SEC_1", "SEC_2")
    syms = ("S1", "S2")
    series = ("EQ", "BE")
    exchanges = ("NSE", "BSE")
    checked = 0
    for s2, sym2, srs2, ex2 in itertools.product(secs, syms, series, exchanges):
        m1 = IdentityMapping("SEC_1", "S1", "NSE", "S1", _ISIN_A, date(2024, 1, 1), date(2024, 1, 10), "EQ", EventType.INITIAL_OBSERVATION, EvidenceStatus.VERIFIED, _REF, date(2024, 1, 1))
        m2 = IdentityMapping(s2, sym2, ex2, sym2, _ISIN_A, date(2024, 1, 5), date(2024, 1, 15), srs2, EventType.INITIAL_OBSERVATION, EvidenceStatus.VERIFIED, _REF, date(2024, 1, 5))
        should_fail = (ex2 == "NSE") and ((s2 != "SEC_1") or (sym2 == "S1" and srs2 == "EQ"))
        try:
            IdentityRegistry([m1, m2])
            assert not should_fail
        except ValueError:
            assert should_fail
        checked += 1
    assert checked == 2 * 2 * 2 * 2


def test_profile_c_evidence_status_and_availability():
    statuses = tuple(EvidenceStatus)
    avails = (None, date(2024, 1, 1), date(2024, 1, 5), date(2024, 1, 10))
    as_ofs = (None, date(2024, 1, 1), date(2024, 1, 4), date(2024, 1, 5), date(2024, 1, 10))
    strict_flags = (False, True)
    checked = 0
    for st_val, avail, as_of, strict in itertools.product(statuses, avails, as_ofs, strict_flags):
        refs = _REF if st_val is EvidenceStatus.VERIFIED else ()
        m = IdentityMapping("SEC_1", "INFY", "NSE", "INFY", _ISIN_A, date(2024, 1, 1), date(2024, 1, 10), "EQ", EventType.INITIAL_OBSERVATION, st_val, refs, date(2024, 1, 1), availability_date=avail)
        rm = [RefMapping("SEC_1", "INFY", "NSE", "INFY", _ISIN_A, date(2024, 1, 1), date(2024, 1, 10), "EQ", st_val.value, avail)]
        pr = IdentityRegistry([m]).resolve(date(2024, 1, 5), "NSE", "INFY", _ISIN_A, "EQ", as_of=as_of, strict_pit=strict)
        rr = ref_resolve(rm, date(2024, 1, 5), "NSE", "INFY", _ISIN_A, "EQ", as_of=as_of, strict_pit=strict)
        assert (pr.status.value, pr.security_id, pr.candidate_security_ids) == (rr.status, rr.security_id, rr.candidate_security_ids)
        checked += 1
    assert checked == len(statuses) * len(avails) * len(as_ofs) * 2


def test_profile_e_resolution_precedence():
    m = IdentityMapping("SEC_1", "INFY", "NSE", "INFY", _ISIN_A, date(2024, 1, 5), date(2024, 1, 10), "EQ", EventType.INITIAL_OBSERVATION, EvidenceStatus.VERIFIED, _REF, date(2024, 1, 5), availability_date=date(2024, 1, 5))
    reg = IdentityRegistry([m])
    rm = [RefMapping("SEC_1", "INFY", "NSE", "INFY", _ISIN_A, date(2024, 1, 5), date(2024, 1, 10), "EQ", "verified", date(2024, 1, 5))]
    checked = 0
    for q, ex, sym, isin, srs in itertools.product(
        (date(2024, 1, 4), date(2024, 1, 6)),
        ("NSE", "BSE"),
        ("INFY", "OTHER"),
        (None, _ISIN_A, _ISIN_B),
        ("EQ", "BE"),
    ):
        pr = reg.resolve(q, ex, sym, isin, srs)
        rr = ref_resolve(rm, q, ex, sym, isin, srs)
        assert (pr.status.value, pr.eligibility.value, pr.security_id, pr.candidate_security_ids) == (
            rr.status, rr.eligibility, rr.security_id, rr.candidate_security_ids
        )
        checked += 1
    assert checked == 2 * 2 * 2 * 3 * 2


def test_profile_d_transition_continuity():
    """Bounded exhaustive transition graph cases for 2-ISIN and 3-ISIN histories."""
    _ISIN_C = "INE214T01019"
    m1 = IdentityMapping("SEC_T", "T", "NSE", "T", _ISIN_A, date(2021, 1, 1), date(2022, 12, 31), "EQ", EventType.INITIAL_OBSERVATION, EvidenceStatus.VERIFIED, _REF, date(2021, 1, 1))
    m2 = IdentityMapping("SEC_T", "T", "NSE", "T", _ISIN_B, date(2023, 1, 1), date(2023, 12, 31), "EQ", EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _REF, date(2023, 1, 1))
    m3 = IdentityMapping("SEC_T", "T", "NSE", "T", _ISIN_C, date(2024, 1, 1), date(2025, 12, 31), "EQ", EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _REF, date(2024, 1, 1))

    t12 = IdentityTransition("SEC_T", _ISIN_A, _ISIN_B, date(2023, 1, 1), EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _REF, date(2023, 1, 1))
    t23 = IdentityTransition("SEC_T", _ISIN_B, _ISIN_C, date(2024, 1, 1), EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _REF, date(2024, 1, 1))
    t21 = IdentityTransition("SEC_T", _ISIN_B, _ISIN_A, date(2024, 1, 1), EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _REF, date(2024, 1, 1))
    t13_wrong_date = IdentityTransition("SEC_T", _ISIN_A, _ISIN_C, date(2024, 1, 2), EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _REF, date(2024, 1, 2))
    t_unv = IdentityTransition("SEC_T", _ISIN_A, _ISIN_B, date(2023, 1, 1), EventType.ISIN_REPLACEMENT, EvidenceStatus.OBSERVED_UNVERIFIED, (), None)
    t_bad_isin = IdentityTransition("SEC_T", _ISIN_A, "INE399L01023", date(2023, 1, 1), EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _REF, date(2023, 1, 1))

    cases = [
        ([m1, m2], [], False),                   # empty transitions on multi-ISIN -> reject
        ([m1, m2], [t12], True),                 # valid 2-ISIN linear chain -> accept
        ([m1, m2], [t_unv], False),              # unverified transition -> reject
        ([m1, m2], [t21], False),                # reversed transition -> reject
        ([m1, m2], [t12, t21], False),           # cycle -> reject
        ([m1, m2], [t_bad_isin], False),         # ISIN outside security_id -> reject
        ([m1, m2], [t12, t_bad_isin], False),    # valid link + foreign ISIN transition -> reject
        ([m1, m2, m3], [t12, t23], True),        # valid 3-ISIN linear chain -> accept
        ([m1, m2, m3], [t12], False),            # disconnected 3-ISIN chain -> reject
        ([m1, m2, m3], [t12, t13_wrong_date], False),  # wrong effective_date -> reject
        ([m1], [], True),                        # single-ISIN needs no transitions -> accept
    ]
    for maps, trs, expect_ok in cases:
        try:
            reg = IdentityRegistry(maps, transitions=trs)
            assert expect_ok, f"Expected failure for {trs}"
            assert reg.resolve(date(2021, 6, 1), "NSE", "T", _ISIN_A, "EQ").security_id == "SEC_T"
        except ValueError:
            assert not expect_ok, f"Unexpected failure for {trs}"


def test_profile_d_all_2isin_and_3isin_edge_subsets():
    """Enumerate ALL 4 directed edge subsets (2 ISINs) and ALL 64 directed edge subsets (3 ISINs)."""
    _ISIN_C = "INE214T01019"
    m2_list = [
        IdentityMapping("SEC_G", "G", "NSE", "G", _ISIN_A, date(2021, 1, 1), date(2022, 12, 31), "EQ", EventType.INITIAL_OBSERVATION, EvidenceStatus.VERIFIED, _REF, date(2021, 1, 1)),
        IdentityMapping("SEC_G", "G", "NSE", "G", _ISIN_B, date(2023, 1, 1), date(2025, 12, 31), "EQ", EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _REF, date(2023, 1, 1)),
    ]
    eff2 = {_ISIN_A: date(2021, 1, 1), _ISIN_B: date(2023, 1, 1)}
    edges2 = [(_ISIN_A, _ISIN_B), (_ISIN_B, _ISIN_A)]
    cnt2 = 0
    for mask in range(1 << len(edges2)):
        chosen = [edges2[i] for i in range(len(edges2)) if mask & (1 << i)]
        trs = [IdentityTransition("SEC_G", u, v, eff2[v], EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _REF, eff2[v]) for u, v in chosen]
        expect_ok = chosen == [(_ISIN_A, _ISIN_B)]
        try:
            IdentityRegistry(m2_list, transitions=trs)
            assert expect_ok, f"2-ISIN should fail: {chosen}"
        except ValueError:
            assert not expect_ok, f"2-ISIN should pass: {chosen}"
        cnt2 += 1
    assert cnt2 == 4

    m3_list = [
        IdentityMapping("SEC_G", "G", "NSE", "G", _ISIN_A, date(2021, 1, 1), date(2022, 12, 31), "EQ", EventType.INITIAL_OBSERVATION, EvidenceStatus.VERIFIED, _REF, date(2021, 1, 1)),
        IdentityMapping("SEC_G", "G", "NSE", "G", _ISIN_B, date(2023, 1, 1), date(2023, 12, 31), "EQ", EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _REF, date(2023, 1, 1)),
        IdentityMapping("SEC_G", "G", "NSE", "G", _ISIN_C, date(2024, 1, 1), date(2025, 12, 31), "EQ", EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _REF, date(2024, 1, 1)),
    ]
    eff3 = {_ISIN_A: date(2021, 1, 1), _ISIN_B: date(2023, 1, 1), _ISIN_C: date(2024, 1, 1)}
    nodes3 = (_ISIN_A, _ISIN_B, _ISIN_C)
    edges3 = [(u, v) for u in nodes3 for v in nodes3 if u != v]
    cnt3 = 0
    for mask in range(1 << len(edges3)):
        chosen = [edges3[i] for i in range(len(edges3)) if mask & (1 << i)]
        trs = [IdentityTransition("SEC_G", u, v, eff3[v], EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _REF, eff3[v]) for u, v in chosen]
        # Valid iff exact arborescence rooted at _ISIN_A: in-deg(_ISIN_A)==0, in-deg(B)==1, in-deg(C)==1, and acyclic
        indeg = {n: sum(1 for _, v in chosen if v == n) for n in nodes3}
        no_cycle = not (
            (_ISIN_B, _ISIN_C) in chosen and (_ISIN_C, _ISIN_B) in chosen
        )
        expect_ok = indeg[_ISIN_A] == 0 and indeg[_ISIN_B] == 1 and indeg[_ISIN_C] == 1 and no_cycle
        try:
            IdentityRegistry(m3_list, transitions=trs)
            assert expect_ok, f"3-ISIN should fail: {chosen}"
        except ValueError:
            assert not expect_ok, f"3-ISIN should pass: {chosen}"
        cnt3 += 1
    assert cnt3 == 64
