"""Auditable historical NSE Capital Market trading calendar.

Named ``trading_calendar`` so it cannot shadow Python's standard-library
``calendar`` module even if ``research/data_pipeline`` is placed directly on
``sys.path``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from enum import Enum
import json
from pathlib import Path
import re
from typing import Mapping


DEFAULT_CONFIG_PATH = (
    Path(__file__).resolve().parent.parent / "config" / "nse_calendar_2021_2025.json"
)
SUPPORTED_SCHEMA_VERSION = 1
VALID_EVIDENCE_STATUSES = frozenset({
    "verified_circular",
    "verified_nse_list",
    "reported_secondary",
    "provisional",
    "unresolved",
})
_YEAR_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


class SessionType(str, Enum):
    REGULAR_TRADING = "regular_trading"
    SPECIAL_TRADING = "special_trading"
    WEEKEND_CLOSURE = "weekend_closure"
    EXCHANGE_HOLIDAY = "exchange_holiday"
    EXCEPTIONAL_CLOSURE = "exceptional_closure"
    UNKNOWN = "unknown"

    @property
    def is_trading(self) -> bool:
        return self in (SessionType.REGULAR_TRADING, SessionType.SPECIAL_TRADING)

    @property
    def is_non_trading(self) -> bool:
        return self in (
            SessionType.WEEKEND_CLOSURE,
            SessionType.EXCHANGE_HOLIDAY,
            SessionType.EXCEPTIONAL_CLOSURE,
        )


class BhavCopyStatus(str, Enum):
    NOT_CHECKED = "not_checked"
    AVAILABLE = "available"
    MISSING = "missing"
    HTTP_404 = "http_404"
    NETWORK_ERROR = "network_error"
    CORRUPT_ZIP = "corrupt_zip"


_OVERRIDE_TYPES = frozenset({
    SessionType.SPECIAL_TRADING,
    SessionType.EXCHANGE_HOLIDAY,
    SessionType.EXCEPTIONAL_CLOSURE,
    SessionType.UNKNOWN,
})


@dataclass(frozen=True)
class CalendarEntry:
    session_date: date
    classification: SessionType
    description: str
    circular_ref: str | None = None
    publication_date: str | None = None
    source_url: str | None = None
    evidence_status: str = "provisional"


@dataclass(frozen=True)
class CalendarDay:
    session_date: date
    classification: SessionType
    description: str
    evidence_status: str
    circular_ref: str | None = None
    source_url: str | None = None
    bhavcopy_status: BhavCopyStatus = BhavCopyStatus.NOT_CHECKED


@dataclass(frozen=True)
class ReconciliationIssue:
    session_date: date
    issue_type: str
    classification: SessionType
    bhavcopy_status: BhavCopyStatus
    message: str


@dataclass(frozen=True)
class ReconciliationReport:
    start: date
    end: date
    checked_days: int
    expected_sessions: int
    issues: tuple[ReconciliationIssue, ...]

    @property
    def ok(self) -> bool:
        return not self.issues


@dataclass(frozen=True)
class CoverageSummary:
    year: int
    total_days: int
    regular_trading: int
    special_trading: int
    weekend_closure: int
    exchange_holiday: int
    exceptional_closure: int
    unknown: int
    expected_bhavcopy_count: int


def _reject_duplicate_json_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key!r}")
        result[key] = value
    return result


def _parse_iso_date(value: object, label: str = "date") -> date:
    if not isinstance(value, str) or value != value.strip() or not value.isascii():
        raise ValueError(f"Invalid {label}: expected ASCII ISO YYYY-MM-DD string, got {value!r}")
    if len(value) != 10:
        raise ValueError(f"Invalid {label}: expected YYYY-MM-DD, got {value!r}")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"Invalid {label}: {value!r}") from exc


def _validate_provenance_date(value: object, label: str, allow_year_month: bool = False) -> None:
    if value is None:
        return
    if not isinstance(value, str) or value != value.strip() or not value.isascii():
        raise ValueError(f"Invalid {label}: {value!r}")
    if allow_year_month and _YEAR_MONTH_RE.match(value):
        return
    _parse_iso_date(value, label)


def _iter_dates(start: date, end: date):
    current = start
    step = timedelta(days=1)
    while current <= end:
        yield current
        current += step


def _require_strict_date(value: object, label: str = "date") -> date:
    if type(value) is not date:
        raise ValueError(f"Expected datetime.date (not datetime or {type(value).__name__}) for {label}, got {value!r}")
    return value


class TradingCalendar:
    """Deterministic NSE CM trading calendar bounded to verified coverage."""

    def __init__(
        self,
        supported_start: date,
        supported_end: date,
        entries: list[CalendarEntry] | tuple[CalendarEntry, ...],
        segment: str = "CM",
        retrieved_date: str | None = None,
    ) -> None:
        _require_strict_date(supported_start, "supported_start")
        _require_strict_date(supported_end, "supported_end")
        if supported_start > supported_end:
            raise ValueError(
                f"supported_start ({supported_start}) must be <= supported_end ({supported_end})"
            )
        if not isinstance(segment, str) or not segment.strip():
            raise ValueError(f"Invalid segment: {segment!r}")
        _validate_provenance_date(retrieved_date, "retrieved_date", allow_year_month=False)

        self.supported_start = supported_start
        self.supported_end = supported_end
        self.segment = segment.strip()
        self.retrieved_date = retrieved_date
        self._overrides: dict[date, CalendarEntry] = {}

        for entry in entries:
            if not isinstance(entry, CalendarEntry):
                raise ValueError(f"Expected CalendarEntry, got {entry!r}")
            _require_strict_date(entry.session_date, "entry.session_date")
            if not (supported_start <= entry.session_date <= supported_end):
                raise ValueError(
                    f"Entry date {entry.session_date} outside supported range "
                    f"[{supported_start}, {supported_end}]"
                )
            if type(entry.classification) is not SessionType:
                raise ValueError(
                    f"Entry date {entry.session_date}: expected SessionType, got {entry.classification!r}"
                )
            if entry.classification not in _OVERRIDE_TYPES:
                raise ValueError(
                    f"Entry date {entry.session_date} uses non-override classification "
                    f"{entry.classification.value!r}"
                )
            if not isinstance(entry.description, str) or not entry.description.strip():
                raise ValueError(f"Entry date {entry.session_date}: description must be non-empty")
            if entry.evidence_status not in VALID_EVIDENCE_STATUSES:
                raise ValueError(
                    f"Entry date {entry.session_date}: invalid evidence_status "
                    f"{entry.evidence_status!r}"
                )
            _validate_provenance_date(entry.publication_date, "publication_date", allow_year_month=True)
            if entry.session_date in self._overrides:
                existing = self._overrides[entry.session_date]
                if existing.classification != entry.classification:
                    raise ValueError(
                        f"Contradictory calendar entries for {entry.session_date}: "
                        f"{existing.classification.value} vs {entry.classification.value}"
                    )
                raise ValueError(f"Duplicate calendar entry for {entry.session_date}")
            self._overrides[entry.session_date] = entry

    @classmethod
    def from_json(cls, path: Path = DEFAULT_CONFIG_PATH) -> "TradingCalendar":
        raw_text = Path(path).read_text(encoding="utf-8")
        payload = json.loads(raw_text, object_pairs_hook=_reject_duplicate_json_keys)
        if not isinstance(payload, dict):
            raise ValueError("Calendar configuration must be a JSON object")
        version = payload.get("schema_version")
        if type(version) is not int or version != SUPPORTED_SCHEMA_VERSION:
            raise ValueError(
                f"Unsupported schema_version: {version!r} (expected {SUPPORTED_SCHEMA_VERSION})"
            )
        start = _parse_iso_date(payload.get("supported_start"), "supported_start")
        end = _parse_iso_date(payload.get("supported_end"), "supported_end")
        retrieved_date = payload.get("retrieved_date")
        _validate_provenance_date(retrieved_date, "retrieved_date", allow_year_month=False)
        segment = payload.get("segment")
        if not isinstance(segment, str) or not segment.strip():
            raise ValueError(f"Invalid segment: {segment!r}")
        raw_entries = payload.get("entries")
        if not isinstance(raw_entries, list):
            raise ValueError("Calendar configuration 'entries' must be a list")
        entries: list[CalendarEntry] = []
        for idx, item in enumerate(raw_entries):
            if not isinstance(item, dict):
                raise ValueError(f"Entry {idx} must be an object")
            session_date = _parse_iso_date(item.get("date"), f"entries[{idx}].date")
            raw_cls = item.get("classification")
            if not isinstance(raw_cls, str):
                raise ValueError(f"Entry {session_date}: invalid classification {raw_cls!r}")
            try:
                classification = SessionType(raw_cls)
            except ValueError as exc:
                raise ValueError(
                    f"Entry {session_date}: invalid classification {raw_cls!r}"
                ) from exc
            description = item.get("description")
            if not isinstance(description, str) or not description.strip():
                raise ValueError(f"Entry {session_date}: description must be non-empty")
            evidence_status = item.get("evidence_status")
            if not isinstance(evidence_status, str) or evidence_status not in VALID_EVIDENCE_STATUSES:
                raise ValueError(
                    f"Entry {session_date}: missing or invalid evidence_status {evidence_status!r}"
                )
            publication_date = item.get("publication_date")
            _validate_provenance_date(publication_date, f"entries[{idx}].publication_date", allow_year_month=True)
            entries.append(
                CalendarEntry(
                    session_date=session_date,
                    classification=classification,
                    description=description.strip(),
                    circular_ref=item.get("circular_ref"),
                    publication_date=publication_date,
                    source_url=item.get("source_url"),
                    evidence_status=evidence_status,
                )
            )
        return cls(
            supported_start=start,
            supported_end=end,
            entries=entries,
            segment=segment,
            retrieved_date=retrieved_date,
        )

    def _validate_date(self, session_date: date) -> None:
        _require_strict_date(session_date, "session_date")
        if not (self.supported_start <= session_date <= self.supported_end):
            raise ValueError(
                f"Date {session_date} is outside supported calendar coverage "
                f"[{self.supported_start}, {self.supported_end}]"
            )

    def _validate_range(self, start: date, end: date) -> None:
        self._validate_date(start)
        self._validate_date(end)
        if start > end:
            raise ValueError(f"Reversed date range: {start} > {end}")

    def classify(
        self,
        session_date: date,
        bhavcopy_status: BhavCopyStatus = BhavCopyStatus.NOT_CHECKED,
    ) -> CalendarDay:
        self._validate_date(session_date)
        if type(bhavcopy_status) is not BhavCopyStatus:
            raise ValueError(f"Invalid bhavcopy_status: {bhavcopy_status!r}")
        override = self._overrides.get(session_date)
        if override is not None:
            return CalendarDay(
                session_date=session_date,
                classification=override.classification,
                description=override.description,
                evidence_status=override.evidence_status,
                circular_ref=override.circular_ref,
                source_url=override.source_url,
                bhavcopy_status=bhavcopy_status,
            )
        if session_date.weekday() >= 5:
            return CalendarDay(
                session_date=session_date,
                classification=SessionType.WEEKEND_CLOSURE,
                description="Weekend closure",
                evidence_status="calendar_rule",
                bhavcopy_status=bhavcopy_status,
            )
        return CalendarDay(
            session_date=session_date,
            classification=SessionType.REGULAR_TRADING,
            description="Regular weekday trading session",
            evidence_status="default_weekday_no_override",
            bhavcopy_status=bhavcopy_status,
        )

    def expected_trading_sessions(self, start: date, end: date) -> list[date]:
        self._validate_range(start, end)
        return [d for d in _iter_dates(start, end) if self.classify(d).classification.is_trading]

    def non_trading_dates(self, start: date, end: date) -> list[date]:
        self._validate_range(start, end)
        return [d for d in _iter_dates(start, end) if self.classify(d).classification.is_non_trading]

    def unresolved_dates(self, start: date, end: date) -> list[date]:
        self._validate_range(start, end)
        return [
            d
            for d in _iter_dates(start, end)
            if self.classify(d).classification is SessionType.UNKNOWN
        ]

    def previous_trading_session(self, session_date: date) -> date | None:
        self._validate_date(session_date)
        current = session_date - timedelta(days=1)
        while current >= self.supported_start:
            if self.classify(current).classification.is_trading:
                return current
            current -= timedelta(days=1)
        return None

    def next_trading_session(self, session_date: date) -> date | None:
        self._validate_date(session_date)
        current = session_date + timedelta(days=1)
        while current <= self.supported_end:
            if self.classify(current).classification.is_trading:
                return current
            current += timedelta(days=1)
        return None

    def reconcile_bhavcopy(
        self,
        start: date,
        end: date,
        statuses: Mapping[date, BhavCopyStatus],
    ) -> ReconciliationReport:
        """Compare calendar expectations against archive availability.

        A missing archive, HTTP 404, network error, or corrupt ZIP NEVER
        reclassifies an expected trading day into a holiday.
        """
        self._validate_range(start, end)
        if not isinstance(statuses, Mapping):
            raise ValueError(f"Expected Mapping for statuses, got {type(statuses).__name__}")
        for k, v in statuses.items():
            _require_strict_date(k, "statuses key")
            if type(v) is not BhavCopyStatus:
                raise ValueError(f"Invalid BhavCopyStatus for {k}: {v!r}")

        issues: list[ReconciliationIssue] = []
        expected_count = 0
        for d in _iter_dates(start, end):
            status = statuses.get(d, BhavCopyStatus.NOT_CHECKED)
            day = self.classify(d, bhavcopy_status=status)
            cls_type = day.classification
            if cls_type.is_trading:
                expected_count += 1
                if status in (
                    BhavCopyStatus.MISSING,
                    BhavCopyStatus.HTTP_404,
                    BhavCopyStatus.NETWORK_ERROR,
                    BhavCopyStatus.CORRUPT_ZIP,
                ):
                    issues.append(
                        ReconciliationIssue(
                            session_date=d,
                            issue_type="missing_archive",
                            classification=cls_type,
                            bhavcopy_status=status,
                            message=(
                                f"Expected trading session {d} has archive status "
                                f"{status.value}; do not treat as a holiday without circular evidence."
                            ),
                        )
                    )
            elif cls_type.is_non_trading:
                if status is BhavCopyStatus.AVAILABLE:
                    issues.append(
                        ReconciliationIssue(
                            session_date=d,
                            issue_type="unexpected_archive",
                            classification=cls_type,
                            bhavcopy_status=status,
                            message=(
                                f"Non-trading date {d} ({cls_type.value}) has a valid BhavCopy; "
                                "reconcile calendar evidence."
                            ),
                        )
                    )
            elif cls_type is SessionType.UNKNOWN:
                if status is BhavCopyStatus.AVAILABLE:
                    issues.append(
                        ReconciliationIssue(
                            session_date=d,
                            issue_type="unresolved_with_archive",
                            classification=cls_type,
                            bhavcopy_status=status,
                            message=f"Unresolved date {d} has an available BhavCopy.",
                        )
                    )
                elif status is not BhavCopyStatus.NOT_CHECKED:
                    issues.append(
                        ReconciliationIssue(
                            session_date=d,
                            issue_type="unresolved_date",
                            classification=cls_type,
                            bhavcopy_status=status,
                            message=f"Unresolved date {d} requires calendar evidence (archive={status.value}).",
                        )
                    )
        return ReconciliationReport(
            start=start,
            end=end,
            checked_days=(end - start).days + 1,
            expected_sessions=expected_count,
            issues=tuple(issues),
        )

    def coverage_report(
        self,
        start: date | None = None,
        end: date | None = None,
    ) -> dict[int, CoverageSummary]:
        s = self.supported_start if start is None else start
        e = self.supported_end if end is None else end
        self._validate_range(s, e)
        buckets: dict[int, dict[SessionType, int]] = {}
        for d in _iter_dates(s, e):
            year_counts = buckets.setdefault(d.year, {t: 0 for t in SessionType})
            year_counts[self.classify(d).classification] += 1
        report: dict[int, CoverageSummary] = {}
        for year in sorted(buckets):
            c = buckets[year]
            total = sum(c.values())
            report[year] = CoverageSummary(
                year=year,
                total_days=total,
                regular_trading=c[SessionType.REGULAR_TRADING],
                special_trading=c[SessionType.SPECIAL_TRADING],
                weekend_closure=c[SessionType.WEEKEND_CLOSURE],
                exchange_holiday=c[SessionType.EXCHANGE_HOLIDAY],
                exceptional_closure=c[SessionType.EXCEPTIONAL_CLOSURE],
                unknown=c[SessionType.UNKNOWN],
                expected_bhavcopy_count=c[SessionType.REGULAR_TRADING] + c[SessionType.SPECIAL_TRADING],
            )
        return report
