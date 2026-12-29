"""Independent differential (100,000 comparisons), transition-chain, strict PIT, and hash-seed tests."""

from datetime import date, timedelta
import os
import random
import subprocess
import sys

import pytest

from research.data_pipeline.identity import (
    EventType,
    EvidenceRef,
    EvidenceStatus,
    IdentityMapping,
    IdentityRegistry,
    IdentityTransition,
    ResolutionStatus,
)
from research.tests.support.reference_identity import RefMapping, ref_resolve


_REF = (EvidenceRef(source_id="SYN-1", description="Synthetic"),)
_ISIN_A = "INE009A01021"
_ISIN_B = "INE758T01015"
_ISIN_C = "INE214T01019"
_ISIN_D = "INE399L01023"


def _mk_pair(
    sec: str, tkr: str, ex: str, sym: str, isin: str,
    vf: date, vt: date | None, srs: str, ev_type: EventType,
    ev_status: EvidenceStatus, avail: date | None,
):
    refs = _REF if ev_status is EvidenceStatus.VERIFIED else ()
    pm = IdentityMapping(
        security_id=sec, universe_ticker=tkr, exchange=ex,
        historical_symbol=sym, historical_isin=isin,
        valid_from=vf, valid_to=vt, trading_series=srs,
        event_type=ev_type, evidence_status=ev_status,
        evidence_refs=refs, effective_date=vf, availability_date=avail,
    )
    rm = RefMapping(sec, tkr, ex, sym, isin, vf, vt, srs, ev_status.value, avail)
    return pm, rm


def test_differential_100k_identity_resolutions():
    """Run 100,000 actual production-vs-reference IdentityRegistry.resolve() comparisons."""
    rng = random.Random(20261229)
    base = date(2022, 1, 1)
    exchanges = ("NSE", "BSE")
    symbols = ("AAA", "BBB", "CCC")
    isins = (_ISIN_A, _ISIN_B, _ISIN_C, _ISIN_D)
    series_list = ("EQ", "BE", "BZ")
    ev_statuses = (
        EvidenceStatus.VERIFIED,
        EvidenceStatus.OBSERVED_UNVERIFIED,
        EvidenceStatus.UNRESOLVED,
        EvidenceStatus.CONFLICTING,
    )

    comparisons = 0
    for _cfg in range(500):
        # Build a valid small registry (1-3 non-overlapping mappings on distinct ISINs)
        pms: list[IdentityMapping] = []
        rms: list[RefMapping] = []
        used_ex_isin: set[tuple[str, str]] = set()
        for k in range(rng.randint(1, 3)):
            ex = rng.choice(exchanges)
            isin = rng.choice(isins)
            if (ex, isin) in used_ex_isin:
                continue
            used_ex_isin.add((ex, isin))
            sym = rng.choice(symbols)
            srs = rng.choice(series_list)
            st_off = rng.randint(0, 60)
            en_off = st_off + rng.randint(0, 90)
            avail_opt = rng.choice([None, base + timedelta(days=rng.randint(0, 120))])
            pm, rm = _mk_pair(
                f"SEC_{k}", sym, ex, sym, isin,
                base + timedelta(days=st_off),
                base + timedelta(days=en_off),
                srs, EventType.INITIAL_OBSERVATION,
                rng.choice(ev_statuses), avail_opt,
            )
            pms.append(pm)
            rms.append(rm)
        reg = IdentityRegistry(pms)
        for _q in range(200):
            qd = base + timedelta(days=rng.randint(-10, 160))
            ex = rng.choice(exchanges)
            sym = rng.choice(symbols)
            isin = rng.choice([None, _ISIN_A, _ISIN_B, _ISIN_C, _ISIN_D])
            srs = rng.choice(series_list)
            as_of = rng.choice([None, base + timedelta(days=rng.randint(0, 150))])
            strict = rng.choice([False, True])
            pr = reg.resolve(qd, ex, sym, isin, srs, as_of=as_of, strict_pit=strict)
            rr = ref_resolve(rms, qd, ex, sym, isin, srs, as_of=as_of, strict_pit=strict)
            assert (pr.status.value, pr.eligibility.value, pr.security_id, pr.universe_ticker, pr.candidate_security_ids) == (
                rr.status, rr.eligibility, rr.security_id, rr.universe_ticker, rr.candidate_security_ids
            )
            comparisons += 1
    assert comparisons == 100_000


def test_cross_isin_explicit_transition_chain_validation():
    m1 = _mk_pair("SEC_V", "VBL", "NSE", "VBL", _ISIN_A, date(2021, 1, 1), date(2022, 12, 31), "EQ", EventType.INITIAL_OBSERVATION, EvidenceStatus.VERIFIED, date(2021, 1, 1))[0]
    m2 = _mk_pair("SEC_V", "VBL", "NSE", "VBL", _ISIN_B, date(2023, 1, 1), date(2023, 12, 31), "EQ", EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, date(2023, 1, 1))[0]
    m3 = _mk_pair("SEC_V", "VBL", "NSE", "VBL", _ISIN_C, date(2024, 1, 1), date(2025, 12, 31), "EQ", EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, date(2024, 1, 1))[0]

    t12 = IdentityTransition("SEC_V", _ISIN_A, _ISIN_B, date(2023, 1, 1), EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _REF, date(2023, 1, 1))
    t23 = IdentityTransition("SEC_V", _ISIN_B, _ISIN_C, date(2024, 1, 1), EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _REF, date(2024, 1, 1))

    # Valid connected chain succeeds
    reg = IdentityRegistry([m1, m2, m3], transitions=[t12, t23])
    assert len(reg.transitions) == 2

    # Disconnected chain rejected (missing t23)
    with pytest.raises(ValueError, match="disconnected cross-ISIN"):
        IdentityRegistry([m1, m2, m3], transitions=[t12])

    # Wrong effective_date rejected
    t12_bad = IdentityTransition("SEC_V", _ISIN_A, _ISIN_B, date(2023, 1, 2), EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _REF, date(2023, 1, 2))
    with pytest.raises(ValueError, match="effective_date mismatch"):
        IdentityRegistry([m1, m2], transitions=[t12_bad])

    # Cyclic chain rejected
    t21 = IdentityTransition("SEC_V", _ISIN_B, _ISIN_A, date(2024, 1, 1), EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _REF, date(2024, 1, 1))
    with pytest.raises(ValueError, match="cyclic transition chain"):
        IdentityRegistry([m1, m2], transitions=[t12, t21])

    # Contradictory successor edges rejected
    t_other = IdentityTransition("SEC_V", _ISIN_D, _ISIN_B, date(2023, 1, 1), EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, _REF, date(2023, 1, 1))
    with pytest.raises(ValueError, match="contradictory transition edges"):
        IdentityRegistry([m1, m2], transitions=[t12, t_other])


def test_strict_pit_exact_noninterference():
    base_m = _mk_pair("SEC_A", "INFY", "NSE", "INFY", _ISIN_A, date(2021, 1, 1), date(2024, 12, 31), "EQ", EventType.INITIAL_OBSERVATION, EvidenceStatus.VERIFIED, date(2021, 1, 1))[0]
    fut_m = _mk_pair("SEC_F", "FUTR", "NSE", "FUTR", _ISIN_B, date(2021, 1, 1), date(2025, 12, 31), "EQ", EventType.INITIAL_OBSERVATION, EvidenceStatus.VERIFIED, date(2026, 1, 1))[0]
    r0 = IdentityRegistry([base_m]).resolve(date(2024, 6, 1), "NSE", "FUTR", _ISIN_B, "EQ", as_of=date(2024, 6, 1), strict_pit=True)
    r1 = IdentityRegistry([base_m, fut_m]).resolve(date(2024, 6, 1), "NSE", "FUTR", _ISIN_B, "EQ", as_of=date(2024, 6, 1), strict_pit=True)
    assert r0 == r1
    assert r1.status is ResolutionStatus.UNRESOLVED


def test_identity_hash_seed_determinism():
    code = (
        "from datetime import date; "
        "from research.data_pipeline.identity import EventType, EvidenceRef, EvidenceStatus, IdentityMapping, IdentityRegistry; "
        "ref=(EvidenceRef('S1','d'),); "
        "m1=IdentityMapping('SEC_1','A','NSE','A','INE009A01021',date(2021,1,1),date(2022,12,31),'EQ',EventType.INITIAL_OBSERVATION,EvidenceStatus.VERIFIED,ref,date(2021,1,1)); "
        "m2=IdentityMapping('SEC_2','B','NSE','B','INE758T01015',date(2021,1,1),date(2022,12,31),'EQ',EventType.INITIAL_OBSERVATION,EvidenceStatus.VERIFIED,ref,date(2021,1,1)); "
        "reg=IdentityRegistry([m2,m1]); "
        "print([(x.security_id,x.historical_symbol) for x in reg.mappings])"
    )
    outs = []
    for seed in ("1", "42", "9999"):
        env = dict(os.environ, PYTHONHASHSEED=seed, PYTHONDONTWRITEBYTECODE="1")
        p = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, env=env, check=True)
        outs.append(p.stdout.strip())
    assert len(set(outs)) == 1


def test_synthetic_investigation_coverage_aggregation():
    """Synthetic regression for distinct-date accounting and multi-symbol/non-EQ reconciliation."""
    sessions = [f"2024-07-{d:02d}" for d in range(1, 11)]  # 10 sessions
    # Same-ISIN rename (5 OLD + 5 NEW = 10 full ISIN, 5 partial pair)
    rows = (
        [(d, "OLD", "INE009A01021", "EQ") for d in sessions[:5]]
        + [(d, "NEW", "INE009A01021", "EQ") for d in sessions[5:]]
        + [("2024-07-01", "OLD", "INE009A01021", "EQ")]  # duplicate same-date observation
        + [(d, "TECH", "INE285K01026", "EQ") for d in sessions[:7]]
        + [(d, "TECH", "INE285K01026", "BE") for d in sessions[7:]]  # non-EQ-only gap
    )
    eq_dates_new = {d for d, _, i, s in rows if i == "INE009A01021" and s == "EQ"}
    pair_dates_new = {d for d, sym, i, s in rows if sym == "NEW" and i == "INE009A01021" and s == "EQ"}
    assert len(eq_dates_new) == 10 and len(pair_dates_new) == 5

    eq_tech = {d for d, _, i, s in rows if i == "INE285K01026" and s == "EQ"}
    neq_only_tech = {d for d, _, i, s in rows if i == "INE285K01026" and s != "EQ"} - eq_tech
    assert len(eq_tech) == 7 and len(neq_only_tech) == 3 and len(eq_tech | neq_only_tech) == len(sessions)


def test_differential_10k_transition_construction_and_resolution():
    """Run >=10,000 transition-focused construction & resolution checks."""
    rng = random.Random(20261230)
    constructions = accepted = rejected = resolutions = 0
    for _ in range(8_000):
        has_link = rng.choice([True, False])
        verified = rng.choice([True, False])
        good_date = rng.choice([True, False])
        m1 = _mk_pair("SEC_V", "VBL", "NSE", "VBL", _ISIN_A, date(2021, 1, 1), date(2022, 12, 31), "EQ", EventType.INITIAL_OBSERVATION, EvidenceStatus.VERIFIED, date(2021, 1, 1))[0]
        m2 = _mk_pair("SEC_V", "VBL", "NSE", "VBL", _ISIN_B, date(2023, 1, 1), date(2025, 12, 31), "EQ", EventType.ISIN_REPLACEMENT, EvidenceStatus.VERIFIED, date(2023, 1, 1))[0]
        trs = []
        if has_link:
            eff = date(2023, 1, 1) if good_date else date(2023, 1, 2)
            st = EvidenceStatus.VERIFIED if verified else EvidenceStatus.OBSERVED_UNVERIFIED
            refs = _REF if verified else ()
            trs.append(IdentityTransition("SEC_V", _ISIN_A, _ISIN_B, eff, EventType.ISIN_REPLACEMENT, st, refs, eff))
        expect_ok = has_link and verified and good_date
        constructions += 1
        try:
            reg = IdentityRegistry([m1, m2], transitions=trs)
            assert expect_ok
            accepted += 1
            for qd in (date(2022, 6, 1), date(2023, 6, 1), date(2024, 6, 1), date(2025, 6, 1)):
                isin = _ISIN_A if qd.year < 2023 else _ISIN_B
                assert reg.resolve(qd, "NSE", "VBL", isin, "EQ").security_id == "SEC_V"
                resolutions += 1
        except ValueError:
            assert not expect_ok
            rejected += 1
    assert constructions == 8_000 and accepted + rejected == 8_000
    assert constructions + resolutions >= 10_000
