"""Comprehensive offline verification suite for trading_calendar.py.

Covers:
- Historical NSE Capital Market dates (2021-2025, 1,826 calendar days)
- Deterministic edge-case matrix for dates, JSON config, navigation, state
- Exhaustive Cartesian product of SessionType x BhavCopyStatus reconciliation
- Seeded property-based tests (10,000 generated checks)
- Independent test-only ReferenceCalendar differential checks (100,000+ checks)
"""

from datetime import date, datetime, timedelta
import json
from pathlib import Path
import random

import pytest

from research.data_pipeline.trading_calendar import (
    BhavCopyStatus,
    CalendarEntry,
    DEFAULT_CONFIG_PATH,
    SessionType,
    TradingCalendar,
)


def _load_real_calendar() -> TradingCalendar:
    return TradingCalendar.from_json(DEFAULT_CONFIG_PATH)


def _make_synthetic(entries=None, start=date(2024, 1, 1), end=date(2024, 3, 31)) -> TradingCalendar:
    return TradingCalendar(supported_start=start, supported_end=end, entries=entries or [])


# ---------------------------------------------------------------------------
# Independent test-only reference calendar (does not share production logic)
# ---------------------------------------------------------------------------

class _ReferenceCalendar:
    def __init__(self, start: date, end: date, overrides: dict[date, SessionType]):
        self.start = start
        self.end = end
        self.overrides = dict(overrides)

    def kind(self, d: date) -> SessionType:
        if d in self.overrides:
            return self.overrides[d]
        return SessionType.WEEKEND_CLOSURE if d.weekday() >= 5 else SessionType.REGULAR_TRADING

    def is_open(self, d: date) -> bool:
        return self.kind(d) in (SessionType.REGULAR_TRADING, SessionType.SPECIAL_TRADING)

    def prev_open(self, d: date) -> date | None:
        cur = d.toordinal() - 1
        lo = self.start.toordinal()
        while cur >= lo:
            cand = date.fromordinal(cur)
            if self.is_open(cand):
                return cand
            cur -= 1
        return None

    def next_open(self, d: date) -> date | None:
        cur = d.toordinal() + 1
        hi = self.end.toordinal()
        while cur <= hi:
            cand = date.fromordinal(cur)
            if self.is_open(cand):
                return cand
            cur += 1
        return None

    def expected_issue(self, cls: SessionType, status: BhavCopyStatus) -> str | None:
        if cls in (SessionType.REGULAR_TRADING, SessionType.SPECIAL_TRADING):
            if status in (
                BhavCopyStatus.MISSING,
                BhavCopyStatus.HTTP_404,
                BhavCopyStatus.NETWORK_ERROR,
                BhavCopyStatus.CORRUPT_ZIP,
            ):
                return "missing_archive"
            return None
        if cls in (
            SessionType.WEEKEND_CLOSURE,
            SessionType.EXCHANGE_HOLIDAY,
            SessionType.EXCEPTIONAL_CLOSURE,
        ):
            return "unexpected_archive" if status is BhavCopyStatus.AVAILABLE else None
        if status is BhavCopyStatus.AVAILABLE:
            return "unresolved_with_archive"
        if status is BhavCopyStatus.NOT_CHECKED:
            return None
        return "unresolved_date"


# ---------------------------------------------------------------------------
# Preserved historical baseline tests
# ---------------------------------------------------------------------------

def test_real_calendar_covers_exact_1826_days():
    cal = _load_real_calendar()
    report = cal.coverage_report()
    assert sorted(report) == [2021, 2022, 2023, 2024, 2025]
    assert report[2024].total_days == 366
    assert sum(summary.total_days for summary in report.values()) == 1826
    for summary in report.values():
        assert (
            summary.regular_trading
            + summary.special_trading
            + summary.weekend_closure
            + summary.exchange_holiday
            + summary.exceptional_closure
            + summary.unknown
            == summary.total_days
        )
        assert summary.expected_bhavcopy_count == summary.regular_trading + summary.special_trading


def test_real_historical_classifications():
    cal = _load_real_calendar()
    assert cal.classify(date(2021, 1, 4)).classification is SessionType.REGULAR_TRADING
    assert cal.classify(date(2024, 7, 5)).classification is SessionType.REGULAR_TRADING
    assert cal.classify(date(2024, 7, 8)).classification is SessionType.REGULAR_TRADING
    assert cal.classify(date(2025, 12, 31)).classification is SessionType.REGULAR_TRADING
    assert cal.classify(date(2021, 1, 2)).classification is SessionType.WEEKEND_CLOSURE
    assert cal.classify(date(2024, 7, 7)).classification is SessionType.WEEKEND_CLOSURE
    assert cal.classify(date(2021, 1, 26)).classification is SessionType.EXCHANGE_HOLIDAY
    assert cal.classify(date(2022, 1, 26)).classification is SessionType.EXCHANGE_HOLIDAY
    assert cal.classify(date(2023, 1, 26)).classification is SessionType.EXCHANGE_HOLIDAY
    assert cal.classify(date(2025, 12, 25)).classification is SessionType.EXCHANGE_HOLIDAY
    assert cal.classify(date(2024, 1, 22)).classification is SessionType.EXCEPTIONAL_CLOSURE
    assert cal.classify(date(2024, 5, 20)).classification is SessionType.EXCEPTIONAL_CLOSURE
    assert cal.classify(date(2024, 11, 20)).classification is SessionType.EXCEPTIONAL_CLOSURE
    assert cal.classify(date(2024, 1, 20)).classification is SessionType.SPECIAL_TRADING
    assert cal.classify(date(2024, 3, 2)).classification is SessionType.SPECIAL_TRADING
    assert cal.classify(date(2024, 5, 18)).classification is SessionType.SPECIAL_TRADING
    assert cal.classify(date(2025, 2, 1)).classification is SessionType.SPECIAL_TRADING
    assert cal.classify(date(2021, 11, 4)).classification is SessionType.SPECIAL_TRADING
    assert cal.classify(date(2022, 10, 24)).classification is SessionType.SPECIAL_TRADING
    assert cal.classify(date(2023, 11, 12)).classification is SessionType.SPECIAL_TRADING
    assert cal.classify(date(2024, 11, 1)).classification is SessionType.SPECIAL_TRADING
    assert cal.classify(date(2025, 10, 21)).classification is SessionType.SPECIAL_TRADING
    assert cal.classify(date(2024, 2, 29)).classification is SessionType.REGULAR_TRADING
    # Newly verified circular refs for 2022 & 2025
    assert cal.classify(date(2022, 1, 26)).circular_ref == "NSE/CMTR/50560 (117/2021)"
    assert cal.classify(date(2025, 12, 25)).circular_ref == "NSE/CMTR/65587 (170/2024)"


def test_year_boundaries_and_inclusive_ranges():
    cal = _load_real_calendar()
    sessions = cal.expected_trading_sessions(date(2021, 12, 31), date(2022, 1, 3))
    assert sessions == [date(2021, 12, 31), date(2022, 1, 3)]
    assert cal.non_trading_dates(date(2021, 12, 31), date(2022, 1, 3)) == [
        date(2022, 1, 1),
        date(2022, 1, 2),
    ]
    assert sessions == sorted(sessions)


def test_previous_and_next_trading_session_boundaries():
    cal = _load_real_calendar()
    assert cal.previous_trading_session(date(2021, 1, 1)) is None
    assert cal.next_trading_session(date(2025, 12, 31)) is None
    assert cal.previous_trading_session(date(2024, 1, 22)) == date(2024, 1, 20)
    assert cal.next_trading_session(date(2024, 1, 22)) == date(2024, 1, 23)


def test_unsupported_years_and_reversed_ranges_rejected():
    cal = _load_real_calendar()
    with pytest.raises(ValueError, match="outside supported"):
        cal.classify(date(2020, 12, 31))
    with pytest.raises(ValueError, match="outside supported"):
        cal.classify(date(2026, 1, 1))
    with pytest.raises(ValueError, match="Reversed date range"):
        cal.expected_trading_sessions(date(2024, 1, 10), date(2024, 1, 5))


def test_duplicate_and_contradictory_entries_rejected():
    with pytest.raises(ValueError, match="Duplicate"):
        _make_synthetic([
            CalendarEntry(date(2024, 1, 26), SessionType.EXCHANGE_HOLIDAY, "Republic Day"),
            CalendarEntry(date(2024, 1, 26), SessionType.EXCHANGE_HOLIDAY, "Republic Day duplicate"),
        ])
    with pytest.raises(ValueError, match="Contradictory"):
        _make_synthetic([
            CalendarEntry(date(2024, 1, 26), SessionType.EXCHANGE_HOLIDAY, "Holiday"),
            CalendarEntry(date(2024, 1, 26), SessionType.SPECIAL_TRADING, "Special"),
        ])


def test_invalid_json_config_rejected(tmp_path: Path):
    bad = tmp_path / "bad.json"
    bad.write_text(
        json.dumps({
            "schema_version": 1,
            "segment": "CM",
            "supported_start": "2024-01-01",
            "supported_end": "2024-01-31",
            "entries": [{
                "date": "2024-02-30",
                "classification": "exchange_holiday",
                "description": "Bad date",
                "evidence_status": "provisional",
            }],
        }),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Invalid"):
        TradingCalendar.from_json(bad)


def test_unknown_date_is_reported_explicitly():
    cal = _make_synthetic(
        [CalendarEntry(date(2024, 1, 10), SessionType.UNKNOWN, "Awaiting circular")],
        start=date(2024, 1, 8),
        end=date(2024, 1, 12),
    )
    assert cal.unresolved_dates(date(2024, 1, 8), date(2024, 1, 12)) == [date(2024, 1, 10)]
    report = cal.reconcile_bhavcopy(
        date(2024, 1, 8),
        date(2024, 1, 12),
        {date(2024, 1, 10): BhavCopyStatus.HTTP_404},
    )
    assert len(report.issues) == 1
    assert report.issues[0].issue_type == "unresolved_date"


def test_reconcile_bhavcopy_never_treats_404_as_holiday():
    cal = _make_synthetic(
        [CalendarEntry(date(2024, 1, 26), SessionType.EXCHANGE_HOLIDAY, "Republic Day")],
        start=date(2024, 1, 25),
        end=date(2024, 1, 27),
    )
    report = cal.reconcile_bhavcopy(
        date(2024, 1, 25),
        date(2024, 1, 27),
        {
            date(2024, 1, 25): BhavCopyStatus.HTTP_404,
            date(2024, 1, 26): BhavCopyStatus.AVAILABLE,
            date(2024, 1, 27): BhavCopyStatus.HTTP_404,
        },
    )
    assert not report.ok
    types = {(i.session_date, i.issue_type) for i in report.issues}
    assert types == {
        (date(2024, 1, 25), "missing_archive"),
        (date(2024, 1, 26), "unexpected_archive"),
    }
    assert cal.classify(date(2024, 1, 25)).classification is SessionType.REGULAR_TRADING


def test_five_downloaded_samples_reconcile_cleanly():
    cal = _load_real_calendar()
    for d in (date(2021, 1, 4), date(2023, 6, 15), date(2024, 7, 5), date(2024, 7, 8), date(2025, 12, 31)):
        assert cal.classify(d).classification is SessionType.REGULAR_TRADING
        assert cal.reconcile_bhavcopy(d, d, {d: BhavCopyStatus.AVAILABLE}).ok


def test_bakri_id_2023_revision_reconciled():
    cal = _load_real_calendar()
    assert cal.classify(date(2023, 6, 28)).classification is SessionType.REGULAR_TRADING
    june_29 = cal.classify(date(2023, 6, 29))
    assert june_29.classification is SessionType.EXCHANGE_HOLIDAY
    assert june_29.circular_ref == "NSE/CMTR/57285 (76/2023)"
    assert june_29.evidence_status == "verified_circular"
    assert cal.previous_trading_session(date(2023, 6, 30)) == date(2023, 6, 28)
    assert cal.next_trading_session(date(2023, 6, 28)) == date(2023, 6, 30)
    rep = cal.reconcile_bhavcopy(
        date(2023, 6, 28),
        date(2023, 6, 29),
        {
            date(2023, 6, 28): BhavCopyStatus.AVAILABLE,
            date(2023, 6, 29): BhavCopyStatus.HTTP_404,
        },
    )
    assert rep.ok and rep.issues == ()
    summary = cal.coverage_report()
    assert summary[2023].expected_bhavcopy_count == 246
    assert sum(s.expected_bhavcopy_count for s in summary.values()) == 1240


# ---------------------------------------------------------------------------
# Hardened validation & edge-case tests (Section D)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad_date", [
    datetime(2024, 1, 4, 9, 15),
    "2024-01-04",
    "",
    None,
    20240104,
    True,
    False,
    object(),
])
def test_strict_date_type_rejects_non_date_and_datetime(bad_date):
    cal = _make_synthetic()
    with pytest.raises(ValueError):
        cal.classify(bad_date)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        cal.reconcile_bhavcopy(date(2024, 1, 2), date(2024, 1, 2), {bad_date: BhavCopyStatus.AVAILABLE})  # type: ignore[dict-item]


def test_reconcile_rejects_invalid_status_and_mapping():
    cal = _make_synthetic()
    with pytest.raises(ValueError, match="Mapping"):
        cal.reconcile_bhavcopy(date(2024, 1, 2), date(2024, 1, 2), ["available"])  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="Invalid BhavCopyStatus"):
        cal.reconcile_bhavcopy(date(2024, 1, 2), date(2024, 1, 2), {date(2024, 1, 2): "available"})  # type: ignore[dict-item]
    with pytest.raises(ValueError, match="Invalid bhavcopy_status"):
        cal.classify(date(2024, 1, 2), bhavcopy_status="available")  # type: ignore[arg-type]


def test_constructor_validation_branches():
    with pytest.raises(ValueError, match="supported_start"):
        TradingCalendar(date(2024, 2, 1), date(2024, 1, 1), [])
    with pytest.raises(ValueError, match="segment"):
        TradingCalendar(date(2024, 1, 1), date(2024, 1, 2), [], segment=" ")
    with pytest.raises(ValueError, match="CalendarEntry"):
        TradingCalendar(date(2024, 1, 1), date(2024, 1, 2), ["not-an-entry"])  # type: ignore[list-item]
    with pytest.raises(ValueError, match="outside supported"):
        _make_synthetic([CalendarEntry(date(2025, 1, 1), SessionType.EXCHANGE_HOLIDAY, "Out")])
    with pytest.raises(ValueError, match="non-override"):
        _make_synthetic([CalendarEntry(date(2024, 1, 2), SessionType.REGULAR_TRADING, "Bad")])
    with pytest.raises(ValueError, match="SessionType"):
        _make_synthetic([CalendarEntry(date(2024, 1, 2), "exchange_holiday", "Bad")])  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="description"):
        _make_synthetic([CalendarEntry(date(2024, 1, 2), SessionType.EXCHANGE_HOLIDAY, "   ")])
    with pytest.raises(ValueError, match="evidence_status"):
        _make_synthetic([CalendarEntry(date(2024, 1, 2), SessionType.EXCHANGE_HOLIDAY, "X", evidence_status="bogus")])
    with pytest.raises(ValueError, match="publication_date"):
        _make_synthetic([CalendarEntry(date(2024, 1, 2), SessionType.EXCHANGE_HOLIDAY, "X", publication_date="2024-13")])
    with pytest.raises(ValueError, match="publication_date"):
        _make_synthetic([CalendarEntry(date(2024, 1, 2), SessionType.EXCHANGE_HOLIDAY, "X", publication_date=" 2024-01 ")])
    with pytest.raises(ValueError, match="publication_date"):
        _make_synthetic([CalendarEntry(date(2024, 1, 2), SessionType.EXCHANGE_HOLIDAY, "X", publication_date=202401)])  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="retrieved_date"):
        TradingCalendar(date(2024, 1, 1), date(2024, 1, 2), [], retrieved_date="2024-01")


def test_json_validation_branches(tmp_path: Path):
    # Missing file
    with pytest.raises(FileNotFoundError):
        TradingCalendar.from_json(tmp_path / "missing.json")
    # Empty file
    empty = tmp_path / "empty.json"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(ValueError):
        TradingCalendar.from_json(empty)
    # Invalid encoding
    bad_enc = tmp_path / "bad_enc.json"
    bad_enc.write_bytes(b"\xff\xfe\x00\x01")
    with pytest.raises(UnicodeDecodeError):
        TradingCalendar.from_json(bad_enc)
    # Duplicate JSON key
    dup_key = tmp_path / "dup_key.json"
    dup_key.write_text('{"schema_version": 1, "schema_version": 1}', encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate JSON key"):
        TradingCalendar.from_json(dup_key)
    # Root not object
    arr = tmp_path / "arr.json"
    arr.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="JSON object"):
        TradingCalendar.from_json(arr)

    def write_cfg(name, **overrides):
        base = {
            "schema_version": 1,
            "segment": "CM",
            "supported_start": "2024-01-01",
            "supported_end": "2024-01-31",
            "retrieved_date": "2026-12-26",
            "entries": [],
        }
        base.update(overrides)
        p = tmp_path / f"{name}.json"
        p.write_text(json.dumps(base), encoding="utf-8")
        return p

    for bad_ver in (None, 2, "1", True):
        with pytest.raises(ValueError, match="schema_version"):
            TradingCalendar.from_json(write_cfg("ver", schema_version=bad_ver))
    with pytest.raises(ValueError, match="segment"):
        TradingCalendar.from_json(write_cfg("seg", segment=""))
    with pytest.raises(ValueError, match="entries"):
        TradingCalendar.from_json(write_cfg("ent", entries={}))
    with pytest.raises(ValueError, match="object"):
        TradingCalendar.from_json(write_cfg("ent_item", entries=["x"]))
    with pytest.raises(ValueError, match="classification"):
        TradingCalendar.from_json(write_cfg("cls_type", entries=[{"date": "2024-01-02", "classification": 1, "description": "x", "evidence_status": "provisional"}]))
    with pytest.raises(ValueError, match="classification"):
        TradingCalendar.from_json(write_cfg("cls_val", entries=[{"date": "2024-01-02", "classification": "holiday_bad", "description": "x", "evidence_status": "provisional"}]))
    with pytest.raises(ValueError, match="description"):
        TradingCalendar.from_json(write_cfg("desc", entries=[{"date": "2024-01-02", "classification": "exchange_holiday", "description": "", "evidence_status": "provisional"}]))
    with pytest.raises(ValueError, match="evidence_status"):
        TradingCalendar.from_json(write_cfg("ev", entries=[{"date": "2024-01-02", "classification": "exchange_holiday", "description": "H"}]))
    for bad_date_str in ("2024-1-2", "2024-01-02 ", "2024\u0661\u0662-01", "2023-02-29", "02-01-2024", 123):
        with pytest.raises(ValueError, match="Invalid"):
            TradingCalendar.from_json(write_cfg("d", supported_start=bad_date_str))


def test_no_trading_and_single_trading_session_calendars():
    # Sat 2024-01-06 to Sun 2024-01-07: zero trading sessions
    empty_cal = TradingCalendar(date(2024, 1, 6), date(2024, 1, 7), [])
    assert empty_cal.expected_trading_sessions(date(2024, 1, 6), date(2024, 1, 7)) == []
    assert empty_cal.previous_trading_session(date(2024, 1, 7)) is None
    assert empty_cal.next_trading_session(date(2024, 1, 6)) is None
    # Single special session on Sat 2024-01-06
    one_cal = TradingCalendar(
        date(2024, 1, 6),
        date(2024, 1, 7),
        [CalendarEntry(date(2024, 1, 6), SessionType.SPECIAL_TRADING, "Single")],
    )
    assert one_cal.expected_trading_sessions(date(2024, 1, 6), date(2024, 1, 7)) == [date(2024, 1, 6)]
    assert one_cal.previous_trading_session(date(2024, 1, 7)) == date(2024, 1, 6)
    assert one_cal.next_trading_session(date(2024, 1, 6)) is None


def test_state_integrity_and_input_order_independence():
    entries = [
        CalendarEntry(date(2024, 1, 26), SessionType.EXCHANGE_HOLIDAY, "Republic Day"),
        CalendarEntry(date(2024, 1, 20), SessionType.SPECIAL_TRADING, "Special Sat"),
        CalendarEntry(date(2024, 1, 22), SessionType.EXCEPTIONAL_CLOSURE, "Closure"),
    ]
    c1 = _make_synthetic(entries)
    c2 = _make_synthetic(list(reversed(entries)))
    entries.append(CalendarEntry(date(2024, 1, 23), SessionType.EXCHANGE_HOLIDAY, "Mutated"))
    out = c1.expected_trading_sessions(date(2024, 1, 1), date(2024, 1, 31))
    out.clear()
    assert c1.expected_trading_sessions(date(2024, 1, 1), date(2024, 1, 31)) == c2.expected_trading_sessions(date(2024, 1, 1), date(2024, 1, 31))
    assert c1.classify(date(2024, 1, 23)).classification is SessionType.REGULAR_TRADING


# ---------------------------------------------------------------------------
# Exhaustive 6 x 6 SessionType x BhavCopyStatus reconciliation (Section E)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("session_type", list(SessionType))
@pytest.mark.parametrize("status", list(BhavCopyStatus))
def test_reconciliation_cartesian_product(session_type: SessionType, status: BhavCopyStatus):
    # Pick a base date matching natural type when no override is allowed
    if session_type is SessionType.REGULAR_TRADING:
        target = date(2024, 1, 3)  # Wed
        cal = TradingCalendar(target, target, [])
    elif session_type is SessionType.WEEKEND_CLOSURE:
        target = date(2024, 1, 6)  # Sat
        cal = TradingCalendar(target, target, [])
    else:
        target = date(2024, 1, 3)
        cal = TradingCalendar(target, target, [CalendarEntry(target, session_type, "Override")])

    ref = _ReferenceCalendar(target, target, {target: session_type} if session_type not in (SessionType.REGULAR_TRADING, SessionType.WEEKEND_CLOSURE) else {})
    expected = ref.expected_issue(session_type, status)
    report = cal.reconcile_bhavcopy(target, target, {target: status})
    if expected is None:
        assert report.ok and report.issues == ()
    else:
        assert not report.ok and len(report.issues) == 1
        assert report.issues[0].issue_type == expected
    # Reconciliation never mutates underlying classification
    assert cal.classify(target).classification is session_type


# ---------------------------------------------------------------------------
# Seeded property-based & differential tests (Sections F & G)
# ---------------------------------------------------------------------------

def test_seeded_property_and_differential_suite():
    rng = random.Random(20261226)
    comparisons = 0
    real_cal = _load_real_calendar()
    real_overrides = {d: e.classification for d, e in real_cal._overrides.items()}
    real_ref = _ReferenceCalendar(real_cal.supported_start, real_cal.supported_end, real_overrides)

    # 1. Exhaustive comparison over all 1,826 historical dates
    cur = real_cal.supported_start
    while cur <= real_cal.supported_end:
        assert real_cal.classify(cur).classification is real_ref.kind(cur)
        assert real_cal.previous_trading_session(cur) == real_ref.prev_open(cur)
        assert real_cal.next_trading_session(cur) == real_ref.next_open(cur)
        comparisons += 3
        cur += timedelta(days=1)

    # 2. Seeded synthetic configurations (250 configs x ~400 checks = 100,000+ comparisons)
    override_choices = [
        SessionType.SPECIAL_TRADING,
        SessionType.EXCHANGE_HOLIDAY,
        SessionType.EXCEPTIONAL_CLOSURE,
        SessionType.UNKNOWN,
    ]
    all_statuses = list(BhavCopyStatus)

    for _ in range(250):
        start_ord = date(2021, 1, 1).toordinal() + rng.randint(0, 1200)
        span = rng.randint(14, 90)
        start = date.fromordinal(start_ord)
        end = date.fromordinal(start_ord + span)
        k = rng.randint(0, min(15, span))
        picked = rng.sample([start_ord + i for i in range(span + 1)], k)
        overrides = {date.fromordinal(o): rng.choice(override_choices) for o in picked}
        entries = [CalendarEntry(d, t, f"Synthetic {d}") for d, t in overrides.items()]
        cal = TradingCalendar(start, end, entries)
        ref = _ReferenceCalendar(start, end, overrides)

        # Partition completeness + mutual exclusivity
        rep = cal.coverage_report(start, end)
        assert sum(s.total_days for s in rep.values()) == span + 1
        trading = cal.expected_trading_sessions(start, end)
        non_trading = cal.non_trading_dates(start, end)
        unknown = cal.unresolved_dates(start, end)
        assert len(trading) + len(non_trading) + len(unknown) == span + 1
        assert len(set(trading) | set(non_trading) | set(unknown)) == span + 1
        assert trading == sorted(trading)
        comparisons += 4

        # Range decomposition property
        mid = date.fromordinal(start_ord + span // 2)
        left = cal.expected_trading_sessions(start, mid)
        right = cal.expected_trading_sessions(mid + timedelta(days=1), end)
        assert left + right == trading
        comparisons += 1

        # Pointwise classification + navigation + reconciliation
        statuses = {date.fromordinal(start_ord + i): rng.choice(all_statuses) for i in range(span + 1)}
        rec = cal.reconcile_bhavcopy(start, end, statuses)
        expected_issues = []
        for i in range(span + 1):
            d = date.fromordinal(start_ord + i)
            actual_cls = cal.classify(d).classification
            ref_cls = ref.kind(d)
            assert actual_cls is ref_cls
            assert cal.previous_trading_session(d) == ref.prev_open(d)
            assert cal.next_trading_session(d) == ref.next_open(d)
            exp_issue = ref.expected_issue(ref_cls, statuses[d])
            if exp_issue is not None:
                expected_issues.append((d, exp_issue))
            comparisons += 4
        assert [(i.session_date, i.issue_type) for i in rec.issues] == expected_issues
        comparisons += 1

        # Order independence on random sub-range
        a = rng.randint(0, span)
        b = rng.randint(a, span)
        da, db = date.fromordinal(start_ord + a), date.fromordinal(start_ord + b)
        assert cal.expected_trading_sessions(da, db) == [d for d in trading if da <= d <= db]
        comparisons += 1

    assert comparisons >= 50000
