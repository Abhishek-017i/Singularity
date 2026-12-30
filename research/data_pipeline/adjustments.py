"""Exact, evidence-gated research views. This module never writes or fetches data."""
from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Context, Decimal, InvalidOperation, Overflow
from enum import Enum
from fractions import Fraction
import re
from typing import Iterable, Iterator, NamedTuple

from research.data_pipeline import corporate_actions as ca
from research.data_pipeline.identity import ResolutionStatus

MAX_RECORDS = 4096
MAX_FACTOR_BITS = 512
MAX_INPUT_BITS = 256
ONE = Fraction(1)


class ResourceLimit(ValueError):
    """The entire view fails if a requested factor cannot be represented safely."""


class Mode(str, Enum):
    RETROSPECTIVE = "retrospective"
    PIT = "strict_pit"


class Coverage(str, Enum):
    UNKNOWN = "unknown"
    VERIFIED = "verified_complete"


class State(str, Enum):
    BLOCKED = "identity_blocked"
    PARTIAL = "unresolved_actions"
    UNVERIFIED = "unverified_coverage"
    ADJUSTED = "adjusted"
    NO_ACTION = "verified_no_applicable_action"


def _strings(*values):
    if any(type(v) is not str or not v.strip() for v in values):
        raise ValueError("Expected non-empty text")


def _dates(*values):
    if any(type(v) is not date for v in values):
        raise ValueError("Calendar dates required")


def _bounded(value, bits):
    if max(value.numerator.bit_length(), value.denominator.bit_length()) > bits:
        raise ResourceLimit("Exact rational exceeds bit budget")
    return value


def _exact(value):
    if type(value) is Decimal:
        if not value.is_finite():
            raise ValueError("Non-finite observation")
        parts = value.as_tuple()
        if abs(parts.exponent) > 70 or len(parts.digits) > 70:
            raise ResourceLimit("Decimal input too large")
    elif type(value) not in (int, Fraction):
        raise ValueError("Expected exact units, not a float")
    return _bounded(Fraction(value), MAX_INPUT_BITS)


@dataclass(frozen=True)
class Provenance:
    archive: str
    sha256: str
    row: int
    evidence: tuple[str, ...]

    def __post_init__(self):
        _strings(self.archive, self.sha256)
        if not re.fullmatch("[0-9a-f]{64}", self.sha256) or type(self.row) is not int or self.row < 1:
            raise ValueError("Invalid raw provenance")
        if type(self.evidence) is not tuple or not self.evidence:
            raise ValueError("Identity references required")
        _strings(*self.evidence)


@dataclass(frozen=True)
class RawBar:
    security_id: str
    historical_symbol: str
    historical_isin: str
    universe_ticker: str
    trading_date: date
    ohlcv: tuple
    provenance: Provenance
    series: str = "EQ"

    def __post_init__(self):
        _strings(self.security_id, self.historical_symbol, self.historical_isin, self.universe_ticker)
        _dates(self.trading_date)
        if type(self.series) is not str or self.series != "EQ":
            raise ValueError("Only raw EQ bars are eligible")
        if type(self.provenance) is not Provenance or type(self.ohlcv) is not tuple or len(self.ohlcv) != 5:
            raise ValueError("Expected a raw EQ observation with provenance")
        opening, high, low, close, volume = map(_exact, self.ohlcv)
        if (not 0 < low <= min(opening, close) <= max(opening, close) <= high
                or volume < 0 or volume.denominator != 1):
            raise ValueError("Invalid OHLC ordering or non-integral raw volume")

    @classmethod
    def from_cell(cls, cell, *, mode: Mode):
        """Read one approved audit slot. A cell label alone never authorizes an EQ bar."""
        if type(mode) is not Mode or cell["pit" if mode == Mode.PIT else "retro"] != "resolved":
            raise ValueError("Unapproved source cell")
        eq = [o for o in cell["observations"] if o["series"] == "EQ"]
        if len(eq) != 1:
            raise ValueError("Require one EQ observation")
        obs = eq[0]
        refs = tuple(r["source_id"] for r in obs["evidence"])
        source = Provenance(obs["archive"], obs["sha256"], obs["row"], refs)
        *prices, count = obs["ohlcv"]
        if len(prices) != 4 or any(type(v) is not str or len(v) > 150 for v in prices):
            raise ValueError("Invalid raw price representation")
        try:
            values = tuple(Decimal(v, context=Context(traps=[InvalidOperation])) for v in prices)
        except InvalidOperation as exc:
            raise ValueError("Invalid decimal") from exc
        return cls(cell["security_id"], obs["symbol"], obs["isin"], cell["universe_ticker"],
                   date.fromisoformat(cell["date"]), (*values, count), source)


def display(value: Fraction, *, precision: int, rounding: str) -> Decimal:
    """Explicit significant-digit presentation only. No ambient precision or traps."""
    if type(value) is not Fraction or type(precision) is not int or not 1 <= precision <= 100:
        raise ValueError("Expected a rational and a precision in 1..100")
    _strings(rounding)
    _bounded(value, MAX_FACTOR_BITS + MAX_INPUT_BITS)
    ctx = Context(prec=precision, rounding=rounding, Emin=-999, Emax=999,
                  traps=[InvalidOperation, Overflow])
    return ctx.divide(Decimal(value.numerator), Decimal(value.denominator))


@dataclass(frozen=True)
class CoverageProof:
    """Fixture-only interval attestation. No production inventory authority yet."""
    security_id: str
    start: date
    end: date
    available_on: date
    reference: str

    def __post_init__(self):
        _strings(self.security_id, self.reference)
        _dates(self.start, self.end, self.available_on)
        if self.start > self.end or self.available_on < self.end:
            raise ValueError("Invalid inventory review period")


@dataclass(frozen=True)
class SameDayReview:
    """Ordered, independently confirmed changes, each stated on the preceding basis."""
    security_id: str
    boundary: date
    available_on: date
    ordered_legs: tuple[tuple[str, str, Fraction], ...]
    reference: str

    def __post_init__(self):
        _strings(self.security_id, self.reference)
        _dates(self.boundary, self.available_on)
        if type(self.ordered_legs) is not tuple or not 2 <= len(self.ordered_legs) <= 16:
            raise ValueError("Expected two to sixteen simultaneous components")
        roots = set()
        for leg in self.ordered_legs:
            if type(leg) is not tuple or len(leg) != 3:
                raise ValueError("Invalid component")
            root, version, ratio = leg
            _strings(root, version)
            if type(ratio) is not Fraction or ratio <= 0 or root in roots:
                raise ValueError("Invalid or repeated component")
            roots.add(root)


@dataclass(frozen=True)
class Applied:
    """One reviewed change in units, in ascending effective order."""
    event_id: str
    version_id: str
    boundary: date
    ratio: Fraction
    evidence: tuple[str, ...]
    source_checksum: str
    receipt_id: str
    ordinal: int
    relationship_ref: str | None
    availability: date | None
    category: ca.Category


@dataclass(frozen=True)
class Finding:
    event_id: str
    version_id: str
    category: ca.Category
    reasons: tuple[str, ...]
    evidence: tuple[str, ...]


class ResearchValues(NamedTuple):
    """Distinct from a plain raw input tuple, including for integral results."""

    open: Fraction
    high: Fraction
    low: Fraction
    close: Fraction
    volume: Fraction


@dataclass(frozen=True)
class ResearchBar:
    raw: RawBar
    adjusted_ohlcv: ResearchValues | None
    price_factor: Fraction | None
    volume_factor: Fraction | None
    applied: tuple[Applied, ...]
    mode: Mode
    horizon: date
    as_of: date | None
    status: State
    coverage: Coverage
    coverage_refs: tuple[str, ...]
    issues: tuple[Finding, ...]
    reasons: tuple[str, ...]

    @property
    def event_ids(self):
        return tuple(action.event_id for action in self.applied)


@dataclass(frozen=True)
class _Index:
    days: tuple[date, ...]
    actions: tuple[Applied, ...]
    suffix: tuple[Fraction, ...]


def _index(actions):
    if len({a.event_id for a in actions}) != len(actions):
        raise ValueError("Duplicate economic root")
    units = ONE
    products = [units]
    for action in reversed(actions):
        units = _bounded(units * action.ratio, MAX_FACTOR_BITS)
        products.append(units)
    return _Index(tuple(a.boundary for a in actions), tuple(actions), tuple(reversed(products)))


def _limited(records):
    for count, record in enumerate(records, 1):
        if count > MAX_RECORDS:
            raise ResourceLimit("Too many observations for one research vintage")
        yield record


def _joint(slot, events, reviews, families, select):
    """Resolve only the parser's isolated same-day objection, using original families."""
    claims = reviews.get(slot, set())
    if len(claims) != 1 or any(e.reasons != ("unresolved_same_day_relationship",) for e in events):
        return ()
    proof, = claims
    by_leg = {(e.event_id, e.version_id, e.ratio): e for e in events}
    if len(by_leg) != len(events) or set(proof.ordered_legs) != by_leg.keys():
        return ()
    confirmed = []
    for leg in proof.ordered_legs:
        hit = by_leg[leg]
        if hit.availability is None or proof.available_on < hit.availability:
            return ()
        isolated = select(families[hit.event_id])
        valid = [e for e in isolated if e.status == ca.Status.VALID]
        if len(valid) != 1 or valid[0].version_id != hit.version_id:
            return ()
        confirmed.append((valid[0], proof.reference))
    return confirmed


def _admissible(event, parser, cutoff):
    """Check the winning observation against the same frozen exchange registry."""
    boundary = event.effective_boundary
    if (event.status != ca.Status.VALID or event.category not in ca.SHARE_ACTIONS
            or not boundary or boundary != event.ex_date or event.series != "EQ"
            or not parser.calendar.classify(boundary).classification.is_trading):
        return False
    hit = parser.registry.resolve(boundary, "NSE", event.symbol, event.isin, event.series,
                                  as_of=cutoff, strict_pit=True)
    return hit.status == ResolutionStatus.RESOLVED and hit.security_id == event.security_id


def _applicable(event, horizon):
    # Undated diagnostics remain open. A record date is never a trading boundary.
    return all(d is None or d <= horizon for d in (event.effective_boundary, event.ex_date))


class AdjustmentBook:
    """Build one capped event index per vintage. Consume raw observations lazily."""

    def __init__(self, events: Iterable[ca.Event], *, mode: Mode, horizon: date,
                 as_of: date | None, coverage: Iterable[CoverageProof] = (),
                 reviews: Iterable[SameDayReview] = ()):
        if type(mode) is not Mode:
            raise ValueError("Explicit mode required")
        _dates(horizon)
        if mode == Mode.PIT:
            _dates(as_of)
            if horizon > as_of:
                raise ValueError("PIT horizon later than cutoff")
        elif as_of is not None:
            raise ValueError("Retrospective mode has no PIT cutoff")
        self._parser = ca.ActionParser()
        self._require_session(horizon)
        self._policy = (mode, horizon, as_of)
        self._coverage = {}
        for proof in _limited(coverage):
            if type(proof) is not CoverageProof or proof.security_id not in self._parser.scope.slots:
                raise ValueError("Invalid scope proof")
            if as_of and proof.available_on > as_of:
                continue
            if proof.security_id in self._coverage:
                raise ValueError("Supply one consolidated proof per selection slot")
            self._coverage[proof.security_id] = proof
        approved = defaultdict(set)
        for review in _limited(reviews):
            if type(review) is not SameDayReview:
                raise ValueError("Invalid simultaneous action review")
            if not as_of or review.available_on <= as_of:
                approved[review.security_id, review.boundary].add(review)
        self._plans, self._warnings = self._compile(events, approved)

    def _require_session(self, day):
        if not self._parser.calendar.classify(day).classification.is_trading:
            raise ValueError("Non-trading date: no automatic calendar roll")

    def _compile(self, events, approved):
        _, horizon, cutoff = self._policy
        families = defaultdict(list)
        for event in _limited(events):
            if type(event) is not ca.Event or event.status in (
                    ca.Status.CONFLICT, ca.Status.DUPLICATE, ca.Status.SUPERSEDED):
                raise ValueError("Original parser observations required")
            families[event.event_id].append(event)

        def select(items):
            if cutoff is None:
                return ca.reconcile(items)
            return ca.snapshot(items, cutoff, self._parser)

        pending = defaultdict(list)
        issues = defaultdict(list)
        actions = defaultdict(list)

        def flag(item, *diagnostics):
            # Candidate slots can receive a warning, never a multiplier.
            fields = dict(symbol=item.symbol, isin=item.isin,
                          ex=item.ex_date.isoformat() if item.ex_date else None)
            targets = self._parser.scope.diagnose(fields)
            finding = Finding(item.event_id, item.version_id, item.category,
                              item.reasons + diagnostics, item.evidence_refs)
            for sid in targets or {None}:
                issues[sid].append(finding)

        def accept(item, reference=None):
            if not _admissible(item, self._parser, cutoff):
                flag(item, "unapproved_binding_or_boundary")
                return
            actions[item.security_id].append(Applied(
                item.event_id, item.version_id, item.effective_boundary, item.ratio, item.evidence_refs,
                item.source_checksum, item.receipt_id, item.ordinal, reference,
                item.availability, item.category))

        original = [event for group in families.values() for event in group]
        for item in select(original):
            if item.status in (ca.Status.DUPLICATE, ca.Status.SUPERSEDED, ca.Status.CANCELLED):
                continue
            if not _applicable(item, horizon):
                continue
            if item.status == ca.Status.VALID:
                accept(item)
            elif "unresolved_same_day_relationship" in item.reasons:
                pending[item.security_id, item.ex_date].append(item)
            else:
                flag(item)
        for slot, group in pending.items():
            confirmed = _joint(slot, group, approved, families, select)
            if confirmed and all(_admissible(e, self._parser, cutoff) for e, _ in confirmed):
                for item, reference in confirmed:
                    accept(item, reference)
            else:
                for item in group:
                    flag(item, "joint_review_required")
        indices = {}
        for sid, legs in actions.items():
            legs.sort(key=lambda leg: leg.boundary)  # stable: preserves reviewed order within a session
            indices[sid] = _index(legs)
        return indices, {k: tuple(v) for k, v in issues.items()}

    @property
    def unassigned(self):
        return self._warnings.get(None, ())

    def adjust(self, raw: RawBar) -> ResearchBar:
        """Return a new exact view on the declared research basis."""
        if type(raw) is not RawBar:
            raise TypeError("Only immutable raw EQ input is accepted")
        mode, horizon, cutoff = self._policy
        day, sid = raw.trading_date, raw.security_id
        if day > horizon:
            raise ValueError("Observation after basis")
        self._require_session(day)
        reasons = []
        scope = self._parser.scope
        if sid in scope.blocked:
            reasons.append("quarantined_history")
        elif scope.slots.get(sid) != raw.universe_ticker:
            reasons.append("selection_mismatch")
        else:
            try:
                resolved = self._parser.registry.resolve(day, "NSE", raw.historical_symbol,
                                                         raw.historical_isin, raw.series, as_of=cutoff,
                                                         strict_pit=True)
            except ValueError:
                reasons.append("invalid_identifier")
            else:
                if (resolved.status != ResolutionStatus.RESOLVED or resolved.security_id != sid
                        or resolved.universe_ticker != raw.universe_ticker):
                    reasons.append("unresolved_or_conflicting_identity")
        if reasons:
            return ResearchBar(raw, None, None, None, (), mode, horizon, cutoff, State.BLOCKED,
                               Coverage.UNKNOWN, (), (), tuple(reasons))

        proof = self._coverage.get(sid)
        # No authorized complete historical inventory exists. Synthetic inventory
        # assertions can qualify only explicitly labelled synthetic inputs.
        namespace = ("fixture:", "synthetic:")
        refs = ()
        if (proof and proof.start <= day and horizon <= proof.end
                and proof.reference.startswith(namespace)
                and all(ref.startswith(namespace) for ref in raw.provenance.evidence)):
            refs = (proof.reference,)
        coverage = Coverage.VERIFIED if refs else Coverage.UNKNOWN
        issues = self._warnings.get(sid, ()) + self.unassigned
        plan = self._plans.get(sid)
        offset = bisect_right(plan.days, day) if plan else 0
        volume = plan.suffix[offset] if plan else ONE
        applied = plan.actions[offset:] if plan else ()
        price = ONE / volume
        *ohlc, qty = map(Fraction, raw.ohlcv)
        adjusted = ResearchValues(*(v * price for v in ohlc), qty * volume)
        if not refs:
            reasons.append("unknown_coverage")
        if issues:
            reasons.append("unresolved_action_history")
            state = State.PARTIAL
        elif not refs:
            state = State.UNVERIFIED
        elif applied:
            state = State.ADJUSTED
        else:
            state = State.NO_ACTION
        return ResearchBar(raw, adjusted, price, volume, applied, mode, horizon, cutoff,
                           state, coverage, refs, issues, tuple(reasons))

    def stream(self, observations: Iterable[RawBar]) -> Iterator[ResearchBar]:
        """Single pass. Rows beyond the declared vintage fail closed."""
        for raw in observations:
            yield self.adjust(raw)
