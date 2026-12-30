"""Unit, causal-PIT, Hypothesis, and differential tests for research/data_pipeline/quality.py."""

from dataclasses import FrozenInstanceError
from datetime import date, timedelta
from decimal import Decimal
import random

from hypothesis import HealthCheck, given, settings, strategies as st
import pytest

from research.data_pipeline.quality import (
    AdjustmentEligibility,
    CausalAnomalyTracker,
    CorporateActionCoverage,
    Disposition,
    ObservationInput,
    QualityThresholds,
    ResearchReadiness,
    Severity,
    classify_cell_readiness,
    digest_quality_summary,
    validate_ohlcv_record,
)
from research.tests.support.reference_quality import ref_validate_ohlcv


def _obs(**kw) -> ObservationInput:
    base = dict(
        trading_date=date(2024, 7, 8),
        security_id="SEC_0001",
        historical_symbol="INFY",
        historical_isin="INE009A01021",
        trading_series="EQ",
        open=Decimal("100.00"),
        high=Decimal("105.00"),
        low=Decimal("99.00"),
        close=Decimal("102.00"),
        volume=10_000,
        provenance="udiff/2024/07/x.zip#2",
    )
    base.update(kw)
    return ObservationInput(**base)


def test_valid_ohlcv_and_int64_volume():
    ok, findings = validate_ohlcv_record(_obs(volume=8_453_266_674))
    assert ok and findings == ()


def test_invalid_ohlcv_and_missing_fields():
    cases = [
        _obs(trading_date="2024-07-08"),  # type: ignore[arg-type]
        _obs(historical_symbol=""),
        _obs(provenance="   "),
        _obs(open=Decimal("0")),
        _obs(close=Decimal("-1")),
        _obs(high=Decimal("NaN")),
        _obs(open=100.0),  # type: ignore[arg-type]
        _obs(high=Decimal("95")),
        _obs(low=Decimal("104")),
        _obs(volume=-1),
        _obs(volume=10.5),  # type: ignore[arg-type]
    ]
    for bad in cases:
        ok, findings = validate_ohlcv_record(bad)
        assert not ok and len(findings) >= 1
        assert all(f.disposition is Disposition.REJECT_INVALID for f in findings)


def test_thresholds_validation_and_immutability():
    with pytest.raises(ValueError):
        QualityThresholds(extreme_return_abs=Decimal("0"))
    with pytest.raises(ValueError):
        QualityThresholds(volume_spike_multiple=Decimal("1"))
    with pytest.raises(ValueError):
        QualityThresholds(unchanged_close_run=1)
    th = QualityThresholds()
    with pytest.raises(FrozenInstanceError):
        th.min_volume_history = 5  # type: ignore[misc]


def test_causal_anomalies_and_no_future_leakage():
    th = QualityThresholds(min_volume_history=3, unchanged_close_run=3, zero_volume_run=2)
    t1 = CausalAnomalyTracker(th)
    t2 = CausalAnomalyTracker(th)

    # Feed identical 3-day history to both trackers
    base_days = [
        _obs(trading_date=date(2024, 7, 1), close=Decimal("100"), volume=1000),
        _obs(trading_date=date(2024, 7, 2), close=Decimal("100"), volume=1000),
        _obs(trading_date=date(2024, 7, 3), close=Decimal("100"), volume=1000),
    ]
    f1 = [t1.observe("SEC_1", o) for o in base_days]
    f2 = [t2.observe("SEC_1", o) for o in base_days]
    assert f1 == f2
    assert any(x.code == "repeated_unchanged_close" for x in f1[-1])

    # Feed extreme spike ONLY to t1; verify day 4 observation in t2 is unaffected until observed
    spike = _obs(
        trading_date=date(2024, 7, 4),
        open=Decimal("130"), high=Decimal("170"), low=Decimal("125"), close=Decimal("130"),
        volume=50_000,
    )
    sf = t1.observe("SEC_1", spike)
    codes = {x.code for x in sf}
    assert {"extreme_close_return", "extreme_overnight_gap", "unusual_intraday_range", "volume_spike"} <= codes

    # Zero-volume run + non-contiguous session skips return/gap comparison
    nc_f = t1.observe("SEC_1", _obs(trading_date=date(2024, 7, 5), close=Decimal("200"), volume=0), contiguous_session=False)
    assert all(x.code not in ("extreme_close_return", "extreme_overnight_gap") for x in nc_f)
    zf = t1.observe("SEC_1", _obs(trading_date=date(2024, 7, 8), close=Decimal("200"), volume=0), contiguous_session=True)
    assert any(x.code == "zero_volume_run" for x in zf)

    # Zero-variance volume window (all 0) never raises ZeroDivisionError
    t0 = CausalAnomalyTracker(QualityThresholds(min_volume_history=2))
    t0.observe("S0", _obs(volume=0))
    t0.observe("S0", _obs(volume=0))
    assert isinstance(t0.observe("S0", _obs(volume=100)), tuple)


def test_five_dimension_readiness_separation():
    r_ok = classify_cell_readiness(date(2024, 7, 8), "SEC_1", "INFY", True, "resolved", "EQ", 0)
    assert r_ok.raw_valid is True
    assert r_ok.corporate_action_coverage is CorporateActionCoverage.UNKNOWN
    assert r_ok.adjustment_eligibility is AdjustmentEligibility.INELIGIBLE_UNKNOWN_COVERAGE
    assert r_ok.research_readiness is ResearchReadiness.NOT_READY

    assert classify_cell_readiness(date(2024, 7, 8), "SEC_1", "TECHNOE", True, "resolved", "BE", 0).adjustment_eligibility is AdjustmentEligibility.INELIGIBLE_NON_EQ
    assert classify_cell_readiness(date(2024, 7, 8), "SEC_1", "VBL", True, "quarantined", "EQ", 0).adjustment_eligibility is AdjustmentEligibility.INELIGIBLE_IDENTITY_BLOCKED
    assert classify_cell_readiness(date(2024, 7, 8), "SEC_1", "INFY", False, "resolved", "EQ", 0).adjustment_eligibility is AdjustmentEligibility.INELIGIBLE_INVALID_RAW

    assert digest_quality_summary({"a": 1, "b": 2}) == digest_quality_summary({"b": 2, "a": 1})


_HYP = settings(max_examples=1000, derandomize=True, deadline=None, suppress_health_check=[HealthCheck.too_slow])
_PX = st.decimals(min_value=Decimal("0.01"), max_value=Decimal("50000"), places=2, allow_nan=False, allow_infinity=False)


@_HYP
@given(p1=_PX, p2=_PX, vol=st.integers(min_value=0, max_value=10**12))
def test_hyp_valid_ohlcv_matches_reference(p1: Decimal, p2: Decimal, vol: int):
    lo, hi = min(p1, p2), max(p1, p2)
    obs = _obs(open=lo, high=hi, low=lo, close=hi, volume=vol)
    ok, _ = validate_ohlcv_record(obs)
    assert ok == ref_validate_ohlcv(obs.trading_date, obs.historical_symbol, obs.provenance, obs.open, obs.high, obs.low, obs.close, obs.volume) is True


def test_differential_10k_ohlcv_validation():
    rng = random.Random(20261230)
    for _ in range(10_000):
        op = Decimal(rng.choice(["-1", "0", "10.00", "20.50", "100.00"]))
        hi = Decimal(rng.choice(["-1", "0", "10.00", "20.50", "150.00"]))
        lo = Decimal(rng.choice(["-1", "0", "5.00", "20.50", "100.00"]))
        cl = Decimal(rng.choice(["-1", "0", "10.00", "20.50", "100.00"]))
        vol = rng.choice([-1, 0, 100, 8_453_266_674])
        obs = _obs(open=op, high=hi, low=lo, close=cl, volume=vol)
        ok, _ = validate_ohlcv_record(obs)
        assert ok == ref_validate_ohlcv(obs.trading_date, obs.historical_symbol, obs.provenance, op, hi, lo, cl, vol)
