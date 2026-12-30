"""Lossless corporate-action diagnostics. No acquisition, price or position updates."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone, timedelta
from decimal import Decimal
from enum import Enum
from fractions import Fraction
from types import MappingProxyType
from typing import Iterable, Mapping

from research.data_pipeline import corporate_action_sources as intake
from research.data_pipeline.identity import IdentityRegistry, ResolutionStatus
from research.data_pipeline.trading_calendar import TradingCalendar


class Category(str, Enum):
    SPLIT = "split"
    CONSOLIDATION = "consolidation"
    BONUS = "bonus"
    DIVIDEND = "cash_dividend"
    SPECIAL = "special_dividend"
    RIGHTS = "rights"
    DEMERGER = "demerger"
    MERGER = "merger"
    REDUCTION = "capital_reduction"
    MEETING = "meeting"
    OTHER = "other"
    UNKNOWN = "unknown"
    COMPOUND = "compound_or_ambiguous"


class Revision(str, Enum):
    ORIGINAL = "original"
    REVISED = "revised"
    CANCELLED = "cancelled"
    UNCLEAR = "unclear"


class Status(str, Enum):
    VALID = "validated"
    REVIEW = "review"
    QUARANTINE = "quarantined"
    CANCELLED = "cancelled"
    CONFLICT = "conflict"
    SUPERSEDED = "superseded"
    DUPLICATE = "duplicate"


SHARE_ACTIONS = {Category.SPLIT, Category.CONSOLIDATION, Category.BONUS}
LABELS = (
    (Category.CONSOLIDATION, r"reverse (?:stock )?split|consolidation"),
    (Category.SPLIT, r"stock split|face value split|sub[- ]?division|split"),
    (Category.BONUS, r"bonus"),
    (Category.SPECIAL, r"special (?:cash )?dividend"),
    (Category.DIVIDEND, r"(?:cash |interim |final )?dividend"),
    (Category.RIGHTS, r"rights? issue|rights entitlement|rights"),
    (Category.DEMERGER, r"de[- ]?merger|spin[- ]?off"),
    (Category.MERGER, r"merger|amalgamation"),
    (Category.REDUCTION, r"(?:share )?capital reduction|reduction of (?:share )?capital"),
    (Category.MEETING, r"annual general meeting|extraordinary general meeting|board meeting|agm|egm"),
    (Category.OTHER, r"buy[- ]?back|delisting|interest payment|redemption|change of name"),
)
ACTION_PATTERN = re.compile("|".join(
    rf"(?P<{category.name}>\b(?:{pattern})\b)" for category, pattern in LABELS
))
WHOLE = r"[0-9]{1,6}"
AMOUNT = rf"{WHOLE}(?:\.[0-9]{{1,4}})?"
RUPEE = r"(?:rs\.?|inr|re\.?|\u20b9)\s*"
VALUE = rf"(?:{RUPEE})?({AMOUNT})(?:/-)?(?: per share)?"
FACE = re.compile(
    rf"(?:face value split(?: \(sub-division\))?|stock split|sub-division|consolidation)"
    rf"\s*(?:-\s*)?from {VALUE} (?:to|into) {VALUE}"
)
BONUS = re.compile(rf"bonus(?: issue)?\s*({WHOLE})\s*:\s*({WHOLE})")
DIRECT = re.compile(
    rf"(stock split|split|reverse split|consolidation)\s*({WHOLE})\s*:\s*({WHOLE})"
    r"(?:\s*\(?(new\s*:\s*old|old\s*:\s*new)\)?)?"
)
WORDS = "one two three four five six seven eight nine ten".split()
COUNT = "(?:" + WHOLE + "|" + "|".join(WORDS) + ")"
EXCHANGE = re.compile(
    rf"(?:consolidation|reverse split|stock split) (?:from )?({COUNT}) old shares? "
    rf"(?:into|to) ({COUNT}) new shares?"
)
MAX_TERM = 999999
IST = timezone(timedelta(hours=5, minutes=30))


@dataclass(frozen=True)
class Terms:
    category: Category
    ratio: Fraction | None = None  # total new shares per original share
    reason: str | None = None
    components: tuple[Category, ...] = ()

    def __post_init__(self):
        if not isinstance(self.category, Category) or type(self.components) is not tuple:
            raise ValueError("Invalid classification")
        if any(not isinstance(part, Category) for part in self.components):
            raise ValueError("Malformed component")
        if self.ratio is not None:
            if (type(self.ratio) is not Fraction or self.category not in SHARE_ACTIONS or self.reason
                    or self.components or max(self.ratio.numerator, self.ratio.denominator) > MAX_TERM * 10000):
                raise ValueError("Invalid directed ratio")
            if self.category == Category.CONSOLIDATION and not 0 < self.ratio < 1:
                raise ValueError("Consolidation must reduce units")
            if self.category != Category.CONSOLIDATION and self.ratio <= 1:
                raise ValueError("Expected increased units")
        elif self.category in SHARE_ACTIONS and not self.reason:
            raise ValueError("Missing ratio explanation")


def _number(token):
    if token in WORDS:
        return Fraction(WORDS.index(token) + 1)
    return Fraction(Decimal(token))


def classify(subject: str, orientation: str | None = None) -> Terms:
    """Anchored English grammars. Bare split ratios need reviewed direction."""
    if type(subject) is not str:
        raise ValueError("Expected a subject string")
    if len(subject) > 2048:
        return Terms(Category.UNKNOWN, reason="subject_too_long")
    text = " ".join(subject.lower().split()).removesuffix(".")
    text = text.replace("face-value", "face value")
    text = text.replace("face value split (sub-division)", "face value split")
    match = FACE.fullmatch(text)
    if match:
        old, new = map(_number, match.groups())
        category = Category.CONSOLIDATION if text.startswith("consolidation") else Category.SPLIT
    elif (match := BONUS.fullmatch(text)):
        extra, old = map(_number, match.groups())
        category = Category.BONUS
        if extra <= 0:
            return Terms(category, reason="nonpositive_terms")
        new = old + extra
    elif (match := EXCHANGE.fullmatch(text)):
        old, new = map(_number, match.groups())
        category = Category.SPLIT if text.startswith("stock split") else Category.CONSOLIDATION
    elif (match := DIRECT.fullmatch(text)):
        label, a, b, direction = match.groups()
        category = Category.CONSOLIDATION if label in ("consolidation", "reverse split") else Category.SPLIT
        if text.count("(") != text.count(")"):
            return Terms(category, reason="unbalanced_orientation")
        explicit = direction.replace(" ", "") if direction else None
        if explicit and orientation and explicit != orientation:
            return Terms(category, reason="conflicting_orientation")
        order = explicit or orientation
        if order not in ("new:old", "old:new"):
            return Terms(category, reason="unknown_orientation")
        new, old = map(_number, (a, b) if order == "new:old" else (b, a))
    else:
        parts = tuple(Category[m.lastgroup] for m in ACTION_PATTERN.finditer(text))
        if len(parts) > 1 or re.search(r"[;&+]|\band\b|(?<!-)/(?!-)", text):
            return Terms(Category.COMPOUND, reason="multiple_or_ambiguous_clauses", components=parts)
        if not parts:
            return Terms(Category.UNKNOWN, reason="unknown_description")
        kind = parts[0]
        reason = "unparsed_terms" if kind in SHARE_ACTIONS else "manual_category"
        return Terms(kind, reason=reason)
    if max(old, new) > MAX_TERM:
        return Terms(category, reason="oversized_terms")
    if min(old, new) <= 0:
        return Terms(category, reason="nonpositive_terms")
    # A nominal-value change is the inverse of the change in share count.
    ratio = old / new if match.re is FACE else new / old
    if ratio == 1 or (ratio < 1) != (category == Category.CONSOLIDATION):
        return Terms(category, reason="contradictory_direction")
    return Terms(category, ratio)


@dataclass(frozen=True)
class Evidence:
    """Explicit review inputs. No date or authorization inferred from the file clock."""
    refs: tuple[str, ...]
    available_on: date | None = None
    boundary: date | None = None
    orientation: str | None = None
    confirmed: bool = False
    predecessor_id: str | None = None

    def __post_init__(self):
        if type(self.refs) is not tuple or not self.refs or any(
                type(ref) is not str or not ref.strip() for ref in self.refs):
            raise ValueError("Evidence references required")
        if any(d is not None and type(d) is not date for d in (self.available_on, self.boundary)):
            raise ValueError("Review dates must be calendar dates")
        if type(self.confirmed) is not bool or self.orientation not in (None, "old:new", "new:old"):
            raise ValueError("Invalid review decision")
        if self.predecessor_id is not None and (
                type(self.predecessor_id) is not str or not self.predecessor_id.strip()):
            raise ValueError("Invalid original notice reference")


def _freeze(value):
    if isinstance(value, Mapping):
        if any(type(k) is not str for k in value):
            raise ValueError("Non-text source key")
        return MappingProxyType({k: _freeze(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(map(_freeze, value))
    if value is None or type(value) in (str, int, bool, Decimal):
        return value
    raise ValueError("Unsupported raw field type")


@dataclass(frozen=True)
class Event:
    event_id: str
    version_id: str
    source: str
    source_record_id: str | None
    source_checksum: str
    receipt_id: str
    ordinal: int
    raw: Mapping
    symbol: str | None
    isin: str | None
    security_id: str | None
    series: str | None
    subject: str
    terms: Terms
    announcement: date | None
    publication: date | None
    broadcast: date | None
    ex_date: date | None
    record_date: date | None
    effective_boundary: date | None
    availability: date | None
    evidence_refs: tuple[str, ...]
    revision: Revision
    predecessor_id: str | None
    status: Status
    reasons: tuple[str, ...]

    def __post_init__(self):
        for identifier in (self.source_checksum, self.event_id, self.version_id, self.receipt_id):
            if type(identifier) is not str or not re.fullmatch("[a-f0-9]{64}", identifier):
                raise ValueError("Invalid SHA-256 reference")
        if type(self.ordinal) is not int or self.ordinal < 1 or type(self.source) is not str or not self.source.strip():
            raise ValueError("Invalid observation coordinate")
        if not isinstance(self.raw, Mapping) or not isinstance(self.terms, Terms):
            raise ValueError("Malformed event")
        object.__setattr__(self, "raw", _freeze(dict(self.raw)))
        if not isinstance(self.status, Status) or not isinstance(self.revision, Revision):
            raise ValueError("Invalid event state")
        if (type(self.reasons) is not tuple or type(self.evidence_refs) is not tuple
                or not self.evidence_refs or any(type(v) is not str or not v.strip()
                                                  for v in self.reasons + self.evidence_refs)):
            raise ValueError("Invalid references or diagnostics")
        for d in (self.announcement, self.publication, self.broadcast, self.record_date,
                  self.ex_date, self.effective_boundary, self.availability):
            if d is not None and type(d) is not date:
                raise ValueError("Invalid event date")
        if self.status == Status.VALID:
            if (not self.security_id or not self.symbol or not self.isin or self.reasons or self.terms.ratio is None or
                    self.series != "EQ" or not self.effective_boundary or self.effective_boundary != self.ex_date or
                    self.revision not in (Revision.ORIGINAL, Revision.REVISED)):
                raise ValueError("Unsafe candidate")
        elif not self.reasons:
            raise ValueError("Non-valid event needs an explanation")

    @property
    def category(self):
        return self.terms.category

    @property
    def ratio(self):
        return self.terms.ratio


def _fingerprint(value):
    """Type tags keep decimals and strings distinct, independent of dict order."""
    if isinstance(value, Mapping):
        return ["object", [(k, _fingerprint(v)) for k, v in sorted(value.items())]]
    if isinstance(value, (list, tuple)):
        return ["array", [_fingerprint(v) for v in value]]
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("Invalid extension number")
        return ["decimal", str(value)]
    return value


def _notice_date(text):
    if text is None:
        return None
    if "T" in text and re.match(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T", text):
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
                            r"(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})", text):
            raise ValueError("Timestamp requires explicit offset")
        return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(IST).date()
    return date.fromisoformat(intake.day(text))


def _lifecycle(subject, fields):
    """Recognize explicit whole-notice verbs only. A cancelled date is not a void event."""
    label = (fields.get("status") or "").lower()
    prefix = re.match(r"^(revised|corrected|cancelled|canceled|withdrawn)\s*[:\-]\s*", subject, re.I)
    states = {
        "revised": Revision.REVISED, "corrected": Revision.REVISED,
        "withdrawn": Revision.CANCELLED, "cancelled": Revision.CANCELLED,
        "canceled": Revision.CANCELLED, "original": Revision.ORIGINAL, "confirmed": Revision.ORIGINAL,
    }
    tags = [states.get(label, Revision.UNCLEAR)] if label else []
    if prefix:
        tags.append(states[prefix[1].lower()])
        subject = subject[prefix.end():]
    if (len(set(tags)) > 1 or re.search(
            r"\b(?:revise[ds]?|cancel\w*|withdraw\w*|proposed|conditional|subject to|corrigendum)\b",
            subject, re.I) or (fields.get("revision") and not tags)):
        return Revision.UNCLEAR, subject
    return tags[0] if tags else Revision.ORIGINAL, subject


NOTICE_FIELDS = {"sourcerecordid": "id", "eventid": "id", "noticeid": "id", "id": "id",
                 "status": "status", "revision": "revision", "revises": "parent",
                 "supersedes": "parent", "cancels": "parent", "originalid": "parent"}


def _notice_fields(row, errors):
    fields = {}
    for key, value in row.items():
        name = NOTICE_FIELDS.get(re.sub("[^a-z0-9]", "", key.lower()))
        if name and value is not None:
            # Rectangular CSV exports pad unused parent aliases with empty cells.
            if type(value) is str and value.strip() in ("", "-"):
                continue
            if name in fields or type(value) not in (str, int):
                errors.append("ambiguous_" + name)
            else:
                fields[name] = str(value).strip()
    return fields


class ActionParser:
    """Parse one evidence vintage at a time. No implicit publication or successor lookup."""

    def __init__(self, config=intake.CONFIG):
        self.registry = IdentityRegistry.from_json_file(config)
        self.scope = intake.HistoricalScope(config)
        self.calendar = TradingCalendar.from_json()

    def _identity(self, fields, session, cutoff, errors):
        if not session:
            return None
        hits = self.scope.diagnose(dict(fields, ex=session.isoformat()))
        if any(hit["quarantined"] for hit in hits.values()):
            errors.append("isolated_history")
            return None
        if len(hits) > 1:
            errors.append("ambiguous_identity")
            return None
        if not fields.get("symbol") or not fields.get("isin"):
            errors.append("incomplete_identity")
            return None
        if fields.get("series") != "EQ":
            errors.append("missing_or_ineligible_series")
            return None
        try:
            result = self.registry.resolve(session, "NSE", fields["symbol"], fields["isin"], "EQ",
                                           as_of=cutoff, strict_pit=True)
        except ValueError:
            errors.append("invalid_isin")
            return None
        if result.status != ResolutionStatus.RESOLVED:
            errors.append("identity_" + result.status.value)
            return None
        if not hits or result.security_id not in hits:
            errors.append("outside_selection")
            return None
        return result.security_id

    def parse(self, raw: dict, *, source: str, checksum: str, ordinal: int,
              receipt_id: str | None = None, column_map=None, evidence: Evidence | None = None,
              as_of: date | None = None) -> Event | None:
        """Strict mode returns no observation for an unknown or future knowledge date."""
        if type(source) is not str or not source.strip() or not isinstance(raw, dict):
            raise ValueError("Invalid source or row")
        if as_of is not None and type(as_of) is not date:
            raise ValueError("Invalid cutoff")
        if evidence is not None and type(evidence) is not Evidence:
            raise ValueError("Invalid evidence")
        proof = evidence if evidence else Evidence((f"{source}#{checksum}:{ordinal}",))
        if as_of and (not proof.available_on or proof.available_on > as_of):
            return None
        columns = column_map or {}
        # A missing date in a direct observation is a review case. Intake still
        # rejects entire deliveries without an ex-date column.
        row = dict(raw)
        keys = {columns.get(k, intake.ALIASES.get(re.sub("[^a-z0-9]", "", k.lower()))) for k in row}
        if "ex" not in keys:
            row["exDate"] = None
        fields = intake.project(row, columns)
        errors = []
        dates = {}
        for name in intake.DATES:
            try:
                dates[name] = _notice_date(fields.get(name))
            except (ValueError, OverflowError):
                dates[name] = None
                errors.append("invalid_" + name)
        if as_of and (errors or any(dates[k] and dates[k] > as_of
                                    for k in ("announcement", "publication", "broadcast"))):
            return None
        ex = dates["ex"]
        boundary = proof.boundary
        if as_of and any(d and d > as_of for d in (ex, boundary)):
            return None
        if ex is None:
            errors.append("missing_ex")
        if boundary and ex and boundary != ex:
            errors.append("boundary_disagreement")
        session = boundary or ex
        if session:
            try:
                if not self.calendar.classify(session).classification.is_trading:
                    errors.append("non_session")
            except ValueError:
                errors.append("outside_calendar")
        availability = proof.available_on
        if any(availability and dates[k] and dates[k] > availability
               for k in ("publication", "broadcast")):
            errors.append("availability_precedes_evidence")
            availability = None
        if dates["announcement"] and availability and dates["announcement"] > availability:
            errors.append("announcement_after_availability")
            availability = None
        if ex and dates["record"] and dates["record"] < ex:
            errors.append("record_before_ex")
        sid = self._identity(fields, session, as_of, errors)
        notice = _notice_fields(raw, errors)
        revision, text = _lifecycle(fields["subject"], notice)
        parent = proof.predecessor_id or notice.get("parent")
        if proof.predecessor_id and notice.get("parent", parent) != parent:
            errors.append("conflicting_parent")
        if revision == Revision.UNCLEAR or (parent and revision == Revision.ORIGINAL):
            errors.append("unclear_revision")
        terms = classify(text, proof.orientation)
        if terms.category in SHARE_ACTIONS and any(
                re.sub("[^a-z0-9]", "", k.lower()) in {
                    "ratio", "splitratio", "bonusratiotext", "bonusratio", "actionratio", "shareratio"
                } and v not in (None, "", "-") for k, v in raw.items()):
            errors.append("unreconciled_ratio_field")
        record_id = notice.get("id")
        # A predecessor reference is a root notice ID, never an implied date link.
        anchor = parent or record_id
        version = intake.digest(intake.canonical([source, _fingerprint(raw)]))
        event = intake.digest(intake.canonical([source, "notice", anchor] if anchor else
                                               [source, "provisional", version]))
        review = []
        if terms.reason:
            review.append(terms.reason)
        if not proof.confirmed:
            review.append("unconfirmed")
        if not boundary:
            review.append("no_verified_boundary")
        if revision != Revision.ORIGINAL and not parent and not record_id:
            errors.append("unlinked_revision")
        if errors or (terms.category in SHARE_ACTIONS and not terms.ratio):
            status = Status.QUARANTINE
        elif revision == Revision.CANCELLED:
            status = Status.CANCELLED
            review.append("cancelled")
        elif review:
            status = Status.REVIEW
        else:
            status = Status.VALID
        if revision != Revision.ORIGINAL and not availability:
            errors.append("unknown_revision_order")
            status = Status.QUARANTINE
        return Event(
            event_id=event, version_id=version, source=source, source_record_id=record_id,
            source_checksum=checksum, receipt_id=checksum if receipt_id is None else receipt_id,
            ordinal=ordinal, raw=raw, symbol=fields["symbol"], isin=fields.get("isin"),
            security_id=sid, series=fields.get("series"), subject=_original_subject(raw, column_map or {}),
            terms=terms, announcement=dates["announcement"], publication=dates["publication"],
            broadcast=dates["broadcast"], ex_date=ex, record_date=dates["record"],
            effective_boundary=boundary, availability=availability, evidence_refs=proof.refs,
            revision=revision, predecessor_id=parent, status=status, reasons=tuple(errors + review))

    def replay(self, root=intake.STORE, *, reviews=None, as_of=None):
        """Read a complete ledger, or a reconciled PIT snapshot when given a cutoff."""
        originals = self._observations(root, reviews)
        if as_of is None:
            yield from originals
        else:
            yield from snapshot(originals, as_of, self)

    def _observations(self, root, reviews):
        """Read verified local receipts. External decisions are keyed by receipt and ordinal."""
        entries = intake.verify(root)
        for key, number, row, _ in intake.observations(root):
            item = entries[key]
            meta = item["metadata"]
            event = self.parse(row, source=meta["source"], checksum=item["sha256"],
                               receipt_id=key, ordinal=number, column_map=meta.get("column_map"),
                               evidence=(reviews or {}).get((key, number)))
            yield event


def _original_subject(row, columns):
    return next(v for k, v in row.items() if columns.get(
        k, intake.ALIASES.get(re.sub("[^a-z0-9]", "", k.lower()))) == "subject")



def _mark(item: Event, state: Status, reason: str):
    return replace(item, status=state, reasons=item.reasons + (reason,))


def _order(item):
    return (item.event_id, item.version_id, item.receipt_id, item.ordinal, item.evidence_refs,
            item.availability or date.min, item.effective_boundary or date.min,
            item.predecessor_id or "", item.status.value, item.reasons)


def _resolve_family(family):
    """Return every observation. Supersession requires a known, strictly ordered chain."""
    if len(family) == 1:
        item = family[0]
        if item.revision != Revision.ORIGINAL and item.status != Status.QUARANTINE:
            return [_mark(item, Status.REVIEW, "missing_original")]
        return family
    if any(item.availability is None for item in family):
        return [_mark(item, Status.CONFLICT, "unknown_order") for item in family]
    ordered = sorted(family, key=lambda item: item.availability)
    unique_dates = len({item.availability for item in ordered}) == len(ordered)
    if (not unique_dates or ordered[0].revision != Revision.ORIGINAL
            or any(item.revision != Revision.REVISED for item in ordered[1:-1])
            or ordered[-1].revision not in (Revision.REVISED, Revision.CANCELLED)
            or len({item.security_id for item in ordered}) != 1
            or any(item.status in (Status.QUARANTINE, Status.CONFLICT) for item in ordered)):
        return [_mark(item, Status.CONFLICT, "conflicting_versions") for item in family]
    return [_mark(item, Status.SUPERSEDED, "explicit_successor") for item in ordered[:-1]] + [ordered[-1]]


def reconcile(events: Iterable[Event]) -> tuple[Event, ...]:
    """Reconcile a single visibility snapshot, retaining every supplied occurrence."""
    copies = defaultdict(list)
    families = defaultdict(list)
    result = []
    for item in sorted(events, key=_order):
        copies[item.version_id].append(item)
    for group in copies.values():
        first = group[0]
        if any((item.availability, item.predecessor_id, item.effective_boundary,
                item.terms, item.status, item.security_id, item.reasons) != (
                first.availability, first.predecessor_id, first.effective_boundary,
                first.terms, first.status, first.security_id, first.reasons) for item in group):
            for item in group:
                families[item.event_id].append(_mark(item, Status.CONFLICT, "review_disagreement"))
            continue
        families[first.event_id].append(first)
        result.extend(_mark(item, Status.DUPLICATE, "duplicate_observation") for item in group[1:])
    # The supported reference form targets the root. Never guess that a
    # reference to an intermediate revision starts an unrelated event.
    owners = defaultdict(set)
    for key, family in families.items():
        for item in family:
            if item.source_record_id:
                owners[item.source, item.source_record_id].add(key)
    disputed = set()
    for key, family in families.items():
        for item in family:
            if item.predecessor_id:
                roots = owners[item.source, item.predecessor_id]
                if roots - {key}:
                    disputed.update(roots | {key})
    for key, family in families.items():
        if key in disputed:
            result.extend(_mark(item, Status.CONFLICT, "indirect_reference") for item in family)
        else:
            result.extend(_resolve_family(family))

    # Separate notice roots do not prove that simultaneous share changes stack.
    slots = defaultdict(list)
    for i, item in enumerate(result):
        share_related = item.category in SHARE_ACTIONS or SHARE_ACTIONS.intersection(item.terms.components)
        if item.security_id and item.ex_date and share_related and item.status not in (
                Status.DUPLICATE, Status.SUPERSEDED, Status.CANCELLED):
            slots[item.security_id, item.ex_date].append(i)
    for indices in slots.values():
        if len(indices) > 1:
            for i in indices:
                result[i] = _mark(result[i], Status.CONFLICT, "unresolved_same_day_relationship")
    return tuple(sorted(result, key=_order))


def snapshot(events: Iterable[Event], as_of: date, parser: ActionParser) -> tuple[Event, ...]:
    """Rebind known versions with strict PIT before resolving relationships."""
    if type(as_of) is not date:
        raise ValueError("Explicit as-of date required")
    visible = []
    for item in events:
        if (item.status in (Status.SUPERSEDED, Status.CONFLICT, Status.DUPLICATE)
                or "missing_original" in item.reasons):
            raise ValueError("Use unreconciled observations for PIT replay")
        if item.availability is None or item.availability > as_of:
            continue
        if any(d and d > as_of for d in (item.announcement, item.publication, item.broadcast)):
            continue
        if any(d and d > as_of for d in (item.ex_date, item.effective_boundary)):
            # A known postponement blocks its predecessor even before the new boundary.
            if item.revision != Revision.ORIGINAL:
                visible.append(replace(item, security_id=None, status=Status.QUARANTINE,
                                       reasons=("future_boundary",)))
            continue
        errors = []
        fields = dict(symbol=item.symbol, isin=item.isin, series=item.series)
        sid = parser._identity(fields, item.effective_boundary or item.ex_date, as_of, errors)
        if not sid or sid != item.security_id:
            if item.revision != Revision.ORIGINAL:
                visible.append(replace(item, security_id=None, status=Status.QUARANTINE,
                                       reasons=("unavailable_identity",)))
            continue
        visible.append(item)
    return tuple(e for e in reconcile(visible)
                 if not {"future_boundary", "unavailable_identity"}.intersection(e.reasons))


def candidates(events: Iterable[Event], *, as_of: date, parser: ActionParser) -> tuple[Event, ...]:
    """Strict, share-only validation candidates. No authorization to execute."""
    return tuple(e for e in snapshot(events, as_of, parser) if e.status == Status.VALID)
