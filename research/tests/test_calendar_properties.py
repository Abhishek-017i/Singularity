"""Reproducible Hypothesis property tests and 100k+ differential checks.

Runs completely offline with deterministic seeds (derandomize=True).
Requires dev-only dependency: ``python -m pip install hypothesis``.
"""

from datetime import date, timedelta
import random

from hypothesis import HealthCheck, given, settings, strategies as st

from research.data_pipeline.trading_calendar import (
    BhavCopyStatus,
    CalendarEntry,
    DEFAULT_CONFIG_PATH,
    SessionType,
    TradingCalendar,
)


_OVERRIDE_TYPES = (
    SessionType.SPECIAL_TRADING,
    SessionType.EXCHANGE_HOLIDAY,
    SessionType.EXCEPTIONAL_CLOSURE,
    SessionType.UNKNOWN,
)
_ALL_STATUSES = tuple(BhavCopyStatus)

_DATE_STRAT = st.dates(min_value=date(2021, 1, 1), max_value=date(2025, 12, 31))
_STATUS_STRAT = st.sampled_from(_ALL_STATUSES)
_OVERRIDE_STRAT = st.sampled_from(_OVERRIDE_TYPES)


@st.composite
def _calendar_bundle(draw):
    start = draw(st.dates(min_value=date(2021, 1, 1), max_value=date(2025, 11, 1)))
    span = draw(st.integers(min_value=0, max_value=45))
    end = start + timedelta(days=span)
    raw_pairs = draw(
        st.lists(
            st.tuples(
                st.dates(min_value=start, max_value=end),
                _OVERRIDE_STRAT,
            ),
            max_size=min(10, span + 1),
            unique_by=lambda p: p[0],
        )
    )
    entries = [CalendarEntry(d, t, f"Hyp {d}") for d, t in raw_pairs]
    return start, end, entries, dict(raw_pairs)


_HYP_SETTINGS = settings(
    max_examples=2000,
    derandomize=True,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)


@_HYP_SETTINGS
@given(bundle=_calendar_bundle())
def test_hyp_partition_completeness_and_exclusivity(bundle):
    start, end, entries, _ = bundle
    cal = TradingCalendar(start, end, entries)
    trading = cal.expected_trading_sessions(start, end)
    non_trading = cal.non_trading_dates(start, end)
    unknown = cal.unresolved_dates(start, end)
    expected_len = (end - start).days + 1
    assert len(trading) + len(non_trading) + len(unknown) == expected_len
    assert len(set(trading) | set(non_trading) | set(unknown)) == expected_len
    assert trading == sorted(trading)
    assert non_trading == sorted(non_trading)
    assert unknown == sorted(unknown)


@_HYP_SETTINGS
@given(bundle=_calendar_bundle(), data=st.data())
def test_hyp_override_precedence_and_order_independence(bundle, data):
    start, end, entries, overrides = bundle
    shuffled = data.draw(st.permutations(entries))
    c1 = TradingCalendar(start, end, entries)
    c2 = TradingCalendar(start, end, shuffled)
    probe = data.draw(st.dates(min_value=start, max_value=end))
    r1 = c1.classify(probe)
    r2 = c2.classify(probe)
    assert r1 == r2
    if probe in overrides:
        assert r1.classification is overrides[probe]
    elif probe.weekday() >= 5:
        assert r1.classification is SessionType.WEEKEND_CLOSURE
    else:
        assert r1.classification is SessionType.REGULAR_TRADING


@_HYP_SETTINGS
@given(bundle=_calendar_bundle(), data=st.data())
def test_hyp_range_decomposition_equivalence(bundle, data):
    start, end, entries, _ = bundle
    cal = TradingCalendar(start, end, entries)
    split = data.draw(st.dates(min_value=start, max_value=end))
    full = cal.expected_trading_sessions(start, end)
    left = cal.expected_trading_sessions(start, split)
    if split < end:
        right = cal.expected_trading_sessions(split + timedelta(days=1), end)
        assert left + right == full
    else:
        assert left == full


@_HYP_SETTINGS
@given(bundle=_calendar_bundle(), data=st.data())
def test_hyp_navigation_consistency(bundle, data):
    start, end, entries, _ = bundle
    cal = TradingCalendar(start, end, entries)
    probe = data.draw(st.dates(min_value=start, max_value=end))
    prev_d = cal.previous_trading_session(probe)
    next_d = cal.next_trading_session(probe)
    if prev_d is not None:
        assert start <= prev_d < probe
        assert cal.classify(prev_d).classification.is_trading
        if prev_d + timedelta(days=1) <= probe - timedelta(days=1):
            assert cal.expected_trading_sessions(prev_d + timedelta(days=1), probe - timedelta(days=1)) == []
    if next_d is not None:
        assert probe < next_d <= end
        assert cal.classify(next_d).classification.is_trading
        if probe + timedelta(days=1) <= next_d - timedelta(days=1):
            assert cal.expected_trading_sessions(probe + timedelta(days=1), next_d - timedelta(days=1)) == []


@_HYP_SETTINGS
@given(bundle=_calendar_bundle(), status=_STATUS_STRAT, data=st.data())
def test_hyp_reconciliation_immutability(bundle, status, data):
    start, end, entries, _ = bundle
    cal = TradingCalendar(start, end, entries)
    probe = data.draw(st.dates(min_value=start, max_value=end))
    before = cal.classify(probe)
    cal.reconcile_bhavcopy(start, end, {probe: status})
    after = cal.classify(probe)
    assert before == after


def test_differential_100k_comparisons():
    """Verify >= 100,000 algorithmic comparisons against an independent oracle."""
    rng = random.Random(20261226)
    comparisons = 0

    def oracle_kind(d: date, overrides: dict[date, SessionType]) -> SessionType:
        if d in overrides:
            return overrides[d]
        return SessionType.WEEKEND_CLOSURE if d.weekday() >= 5 else SessionType.REGULAR_TRADING

    def oracle_prev(d: date, lo: date, overrides: dict[date, SessionType]) -> date | None:
        cur = d.toordinal() - 1
        lo_o = lo.toordinal()
        while cur >= lo_o:
            cand = date.fromordinal(cur)
            if oracle_kind(cand, overrides) in (SessionType.REGULAR_TRADING, SessionType.SPECIAL_TRADING):
                return cand
            cur -= 1
        return None

    def oracle_next(d: date, hi: date, overrides: dict[date, SessionType]) -> date | None:
        cur = d.toordinal() + 1
        hi_o = hi.toordinal()
        while cur <= hi_o:
            cand = date.fromordinal(cur)
            if oracle_kind(cand, overrides) in (SessionType.REGULAR_TRADING, SessionType.SPECIAL_TRADING):
                return cand
            cur += 1
        return None

    # 1. All 1,826 historical dates (algorithmic consistency, not historical fact proof)
    real_cal = TradingCalendar.from_json(DEFAULT_CONFIG_PATH)
    real_ov = {d: e.classification for d, e in real_cal._overrides.items()}
    cur = real_cal.supported_start
    while cur <= real_cal.supported_end:
        assert real_cal.classify(cur).classification is oracle_kind(cur, real_ov)
        assert real_cal.previous_trading_session(cur) == oracle_prev(cur, real_cal.supported_start, real_ov)
        assert real_cal.next_trading_session(cur) == oracle_next(cur, real_cal.supported_end, real_ov)
        comparisons += 3
        cur += timedelta(days=1)

    # 2. 600 seeded synthetic calendars x ~60 days x 3 checks = 100,000+ comparisons
    for _ in range(600):
        start_ord = date(2021, 1, 1).toordinal() + rng.randint(0, 1200)
        span = rng.randint(45, 75)
        start = date.fromordinal(start_ord)
        end = date.fromordinal(start_ord + span)
        k = rng.randint(0, 12)
        picked = rng.sample([start_ord + i for i in range(span + 1)], k)
        overrides = {date.fromordinal(o): rng.choice(_OVERRIDE_TYPES) for o in picked}
        cal = TradingCalendar(start, end, [CalendarEntry(d, t, f"D {d}") for d, t in overrides.items()])
        for i in range(span + 1):
            d = date.fromordinal(start_ord + i)
            assert cal.classify(d).classification is oracle_kind(d, overrides)
            assert cal.previous_trading_session(d) == oracle_prev(d, start, overrides)
            assert cal.next_trading_session(d) == oracle_next(d, end, overrides)
            comparisons += 3

    assert comparisons >= 100_000, f"Expected >= 100,000 comparisons, got {comparisons}"
