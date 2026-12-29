"""Deterministic, evidence-aware temporal security identity mapping engine.

Separates:
- Immutable internal surrogate identity (``security_id``)
- Fixed selected universe membership (``universe_ticker``)
- Historical exchange symbol & ISIN validity intervals (closed inclusive ``[valid_from, valid_to]``)
- Evidence verification state (``verified`` vs ``observed_unverified`` vs ``unresolved`` vs ``conflicting``)
- Trading eligibility (``EQ`` eligible vs non-``EQ`` ineligible)
- Retrospective reconstruction vs point-in-time ``as_of`` resolution (no future evidence leakage)

Does NOT perform network requests, automatic graph-component merging, name/price
similarity matching, forward-filling, or corporate-action adjustments.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum
import json
from pathlib import Path
import re
from typing import Any


IDENTITY_SCHEMA_VERSION = 1
_ISIN_FORMAT_RE = re.compile(r"\A[A-Z]{2}[A-Z0-9]{9}[0-9]\Z")
_SECURITY_ID_RE = re.compile(r"\A[A-Z][A-Z0-9_]{1,31}\Z")
_ISO_DATE_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}\Z")
_ELIGIBLE_SERIES = "EQ"
_CROSS_ISIN_EVENT_TYPES = frozenset({
    "isin_replacement",
    "merger",
    "demerger",
})


class EvidenceStatus(str, Enum):
    VERIFIED = "verified"
    OBSERVED_UNVERIFIED = "observed_unverified"
    UNRESOLVED = "unresolved"
    CONFLICTING = "conflicting"


class EventType(str, Enum):
    INITIAL_OBSERVATION = "initial_observation"
    LISTING = "listing"
    SYMBOL_RENAME = "symbol_rename"
    ISIN_REPLACEMENT = "isin_replacement"
    MERGER = "merger"
    DEMERGER = "demerger"
    SERIES_CHANGE = "series_change"
    DELISTING = "delisting"
    UNRESOLVED = "unresolved"


class ResolutionStatus(str, Enum):
    RESOLVED = "resolved"
    UNRESOLVED = "unresolved"
    AMBIGUOUS = "ambiguous"
    CONFLICTING_EVIDENCE = "conflicting_evidence"
    OUTSIDE_VALIDITY_INTERVAL = "outside_validity_interval"
    EVIDENCE_UNAVAILABLE = "evidence_unavailable"


class EligibilityStatus(str, Enum):
    ELIGIBLE_EQ = "eligible_eq"
    INELIGIBLE_NON_EQ = "ineligible_non_eq"


def _parse_strict_date(value: Any, field: str, allow_none: bool = False) -> date | None:
    if value is None:
        if allow_none:
            return None
        raise ValueError(f"missing required date field {field!r}")
    if type(value) is date:
        return value
    if type(value) is not str:
        raise ValueError(f"invalid date type for {field!r}: {type(value).__name__}")
    if not _ISO_DATE_RE.match(value):
        raise ValueError(f"invalid ISO date format for {field!r}: {value!r}")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"invalid calendar date for {field!r}: {value!r}") from exc


def validate_isin(isin: Any) -> str:
    """Validate ISO 6166 ISIN format and Luhn check digit."""
    if type(isin) is not str or not _ISIN_FORMAT_RE.match(isin):
        raise ValueError(f"invalid ISIN format: {isin!r}")
    digits = "".join(str(ord(ch) - 55) if "A" <= ch <= "Z" else ch for ch in isin[:11])
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        n = int(ch)
        if idx % 2 == 0:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    expected_check = (10 - (total % 10)) % 10
    if int(isin[11]) != expected_check:
        raise ValueError(f"invalid ISIN check digit for {isin!r}: expected {expected_check}")
    return isin


def _require_non_empty_str(value: Any, field: str) -> str:
    if type(value) is not str:
        raise ValueError(f"invalid type for {field!r}: expected str, got {type(value).__name__}")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"blank value for {field!r}")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        raise ValueError(f"control character not allowed in {field!r}")
    return cleaned


@dataclass(frozen=True)
class EvidenceRef:
    source_id: str
    description: str
    source_type: str = "synthetic"
    url: str | None = None

    def __post_init__(self) -> None:
        _require_non_empty_str(self.source_id, "source_id")
        _require_non_empty_str(self.description, "description")
        _require_non_empty_str(self.source_type, "source_type")
        if self.url is not None:
            _require_non_empty_str(self.url, "url")


@dataclass(frozen=True)
class IdentityMapping:
    security_id: str
    universe_ticker: str
    exchange: str
    historical_symbol: str
    historical_isin: str
    valid_from: date
    valid_to: date | None
    trading_series: str
    event_type: EventType
    evidence_status: EvidenceStatus
    evidence_refs: tuple[EvidenceRef, ...]
    effective_date: date
    announcement_date: date | None = None
    availability_date: date | None = None
    provenance: str = ""

    def __post_init__(self) -> None:
        if type(self.security_id) is not str or not _SECURITY_ID_RE.match(self.security_id):
            raise ValueError(f"invalid security_id: {self.security_id!r}")
        _require_non_empty_str(self.universe_ticker, "universe_ticker")
        _require_non_empty_str(self.exchange, "exchange")
        _require_non_empty_str(self.historical_symbol, "historical_symbol")
        validate_isin(self.historical_isin)
        _parse_strict_date(self.valid_from, "valid_from")
        _parse_strict_date(self.valid_to, "valid_to", allow_none=True)
        _parse_strict_date(self.effective_date, "effective_date")
        _parse_strict_date(self.announcement_date, "announcement_date", allow_none=True)
        _parse_strict_date(self.availability_date, "availability_date", allow_none=True)
        if self.valid_to is not None and self.valid_from > self.valid_to:
            raise ValueError(f"reversed validity interval: {self.valid_from} > {self.valid_to}")
        _require_non_empty_str(self.trading_series, "trading_series")
        if not isinstance(self.event_type, EventType):
            raise ValueError(f"invalid event_type: {self.event_type!r}")
        if not isinstance(self.evidence_status, EvidenceStatus):
            raise ValueError(f"invalid evidence_status: {self.evidence_status!r}")
        if type(self.evidence_refs) is not tuple or any(not isinstance(r, EvidenceRef) for r in self.evidence_refs):
            raise ValueError("evidence_refs must be a tuple of EvidenceRef")
        if self.evidence_status is EvidenceStatus.VERIFIED and len(self.evidence_refs) == 0:
            raise ValueError("verified identity mappings require at least one evidence_ref")

    def covers(self, trading_date: date) -> bool:
        if trading_date < self.valid_from:
            return False
        if self.valid_to is not None and trading_date > self.valid_to:
            return False
        return True

    def is_available_as_of(self, as_of: date) -> bool:
        if self.availability_date is None:
            return False
        return self.availability_date <= as_of


def _intervals_overlap(a: IdentityMapping, b: IdentityMapping) -> bool:
    if a.valid_to is not None and b.valid_from > a.valid_to:
        return False
    if b.valid_to is not None and a.valid_from > b.valid_to:
        return False
    return True


@dataclass(frozen=True)
class IdentityTransition:
    """Explicit transition record linking a predecessor ISIN to a successor ISIN."""

    security_id: str
    predecessor_isin: str
    successor_isin: str
    effective_date: date
    event_type: EventType
    evidence_status: EvidenceStatus
    evidence_refs: tuple[EvidenceRef, ...]
    availability_date: date | None = None

    def __post_init__(self) -> None:
        if type(self.security_id) is not str or not _SECURITY_ID_RE.match(self.security_id):
            raise ValueError(f"invalid security_id: {self.security_id!r}")
        validate_isin(self.predecessor_isin)
        validate_isin(self.successor_isin)
        if self.predecessor_isin == self.successor_isin:
            raise ValueError(f"transition predecessor and successor ISINs must differ: {self.predecessor_isin!r}")
        _parse_strict_date(self.effective_date, "effective_date")
        _parse_strict_date(self.availability_date, "availability_date", allow_none=True)
        if not isinstance(self.event_type, EventType) or self.event_type.value not in _CROSS_ISIN_EVENT_TYPES:
            raise ValueError(f"invalid cross-ISIN transition event_type: {self.event_type!r}")
        if not isinstance(self.evidence_status, EvidenceStatus):
            raise ValueError(f"invalid evidence_status: {self.evidence_status!r}")
        if type(self.evidence_refs) is not tuple or any(not isinstance(r, EvidenceRef) for r in self.evidence_refs):
            raise ValueError("evidence_refs must be a tuple of EvidenceRef")
        if self.evidence_status is EvidenceStatus.VERIFIED and len(self.evidence_refs) == 0:
            raise ValueError("verified identity transitions require at least one evidence_ref")

    def is_available_as_of(self, as_of: date) -> bool:
        if self.availability_date is None:
            return False
        return self.availability_date <= as_of


@dataclass(frozen=True)
class IdentityResolution:
    status: ResolutionStatus
    eligibility: EligibilityStatus
    trading_date: date
    exchange: str
    historical_symbol: str
    historical_isin: str | None
    trading_series: str
    security_id: str | None
    universe_ticker: str | None
    matched_mapping: IdentityMapping | None
    candidate_security_ids: tuple[str, ...]
    as_of: date | None
    reason: str


def _no_dup_pairs_hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, val in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key!r}")
        result[key] = val
    return result


class IdentityRegistry:
    """Immutable, strictly validated temporal identity mapping registry."""

    def __init__(
        self,
        mappings: list[IdentityMapping] | tuple[IdentityMapping, ...],
        transitions: list[IdentityTransition] | tuple[IdentityTransition, ...] = (),
    ) -> None:
        ordered = tuple(
            sorted(
                mappings,
                key=lambda m: (
                    m.exchange,
                    m.historical_symbol,
                    m.historical_isin,
                    m.trading_series,
                    m.valid_from,
                    m.valid_to or date.max,
                    m.security_id,
                    m.evidence_status.value,
                ),
            )
        )
        # Reject duplicate exact keys and incompatible overlapping intervals
        seen_exact: set[tuple[str, str, str, str, date, date | None, str]] = set()
        by_hist_key: dict[tuple[str, str, str, str], list[IdentityMapping]] = {}
        by_ex_isin: dict[tuple[str, str], list[IdentityMapping]] = {}
        isins_by_sec: dict[str, list[IdentityMapping]] = {}

        for m in ordered:
            exact = (m.exchange, m.historical_symbol, m.historical_isin, m.trading_series, m.valid_from, m.valid_to, m.security_id)
            if exact in seen_exact:
                raise ValueError(f"duplicate mapping record: {exact!r}")
            seen_exact.add(exact)

            hk = (m.exchange, m.historical_symbol, m.historical_isin, m.trading_series)
            for prev in by_hist_key.get(hk, ()):
                if _intervals_overlap(prev, m):
                    raise ValueError(
                        f"overlapping mappings for {hk}: "
                        f"{prev.security_id}[{prev.valid_from}..{prev.valid_to}] vs "
                        f"{m.security_id}[{m.valid_from}..{m.valid_to}]"
                    )
            by_hist_key.setdefault(hk, []).append(m)

            # Reject contradictory ownership: two different security_ids claiming same (exchange, isin) on overlapping dates.
            ei = (m.exchange, m.historical_isin)
            for prev in by_ex_isin.get(ei, ()):
                if prev.security_id != m.security_id and _intervals_overlap(prev, m):
                    raise ValueError(
                        f"conflicting ISIN ownership for {ei}: "
                        f"{prev.security_id}[{prev.valid_from}..{prev.valid_to}] vs "
                        f"{m.security_id}[{m.valid_from}..{m.valid_to}]"
                    )
            by_ex_isin.setdefault(ei, []).append(m)
            isins_by_sec.setdefault(m.security_id, []).append(m)

        # Cross-ISIN continuity guard: require verified evidence AND explicit transition event_type
        # for every non-initial ISIN linked under the same security_id. When explicit transitions are
        # supplied, validate predecessor->successor connectivity, effective dates, and acyclicity.
        ordered_transitions = tuple(
            sorted(
                transitions,
                key=lambda t: (t.security_id, t.effective_date, t.predecessor_isin, t.successor_isin),
            )
        )
        trans_by_sec: dict[str, list[IdentityTransition]] = {}
        for tr in ordered_transitions:
            trans_by_sec.setdefault(tr.security_id, []).append(tr)

        for sec_id, trs in trans_by_sec.items():
            # Reject contradictory or cyclic transition edges on the same security_id
            adj: dict[str, list[str]] = {}
            seen_succ: dict[str, str] = {}
            for tr in trs:
                if tr.successor_isin in seen_succ and seen_succ[tr.successor_isin] != tr.predecessor_isin:
                    raise ValueError(f"contradictory transition edges for {sec_id} successor {tr.successor_isin}")
                seen_succ[tr.successor_isin] = tr.predecessor_isin
                adj.setdefault(tr.predecessor_isin, []).append(tr.successor_isin)
            # Iterative cycle detection (Kahn's topological sort; avoids RecursionError on deep chains)
            in_deg: dict[str, int] = {}
            for node, nbrs in adj.items():
                in_deg.setdefault(node, 0)
                for nxt in nbrs:
                    in_deg[nxt] = in_deg.get(nxt, 0) + 1
            queue = [node for node, deg in in_deg.items() if deg == 0]
            visited_count = 0
            while queue:
                node = queue.pop()
                visited_count += 1
                for nxt in adj.get(node, ()):
                    in_deg[nxt] -= 1
                    if in_deg[nxt] == 0:
                        queue.append(nxt)
            if visited_count != len(in_deg):
                raise ValueError(f"cyclic transition chain for {sec_id}")

        for sec_id, recs in isins_by_sec.items():
            distinct_isins = {r.historical_isin for r in recs}
            if len(distinct_isins) > 1:
                unverified = [r for r in recs if r.evidence_status is not EvidenceStatus.VERIFIED]
                if unverified:
                    raise ValueError(
                        f"unverified cross-ISIN continuity forbidden for {sec_id}: "
                        f"ISINs={sorted(distinct_isins)}"
                    )
                earliest_by_isin = {
                    isin: min(r.valid_from for r in recs if r.historical_isin == isin)
                    for isin in distinct_isins
                }
                initial_isin = min(earliest_by_isin, key=lambda k: (earliest_by_isin[k], k))
                for isin in distinct_isins:
                    if isin == initial_isin:
                        continue
                    has_transition = any(
                        r.historical_isin == isin and r.event_type.value in _CROSS_ISIN_EVENT_TYPES
                        for r in recs
                    )
                    if not has_transition:
                        raise ValueError(
                            f"cross-ISIN continuity for {sec_id} missing explicit transition event_type "
                            f"on ISIN {isin}"
                        )
                # MANDATORY: every non-initial ISIN under a security_id MUST be reachable from
                # initial_isin via verified IdentityTransition records with matching effective_date.
                sec_trs = trans_by_sec.get(sec_id, [])
                if not sec_trs:
                    raise ValueError(
                        f"cross-ISIN continuity for {sec_id} requires explicit IdentityTransition records "
                        f"for ISINs={sorted(distinct_isins)}"
                    )
                for tr in sec_trs:
                    if tr.predecessor_isin not in distinct_isins or tr.successor_isin not in distinct_isins:
                        raise ValueError(
                            f"transition references ISIN outside {sec_id} mappings: "
                            f"{tr.predecessor_isin}->{tr.successor_isin}"
                        )
                verified_edges: dict[str, list[IdentityTransition]] = {}
                for tr in sec_trs:
                    if tr.evidence_status is EvidenceStatus.VERIFIED:
                        verified_edges.setdefault(tr.predecessor_isin, []).append(tr)
                reachable: set[str] = {initial_isin}
                stack = [initial_isin]
                while stack:
                    cur = stack.pop()
                    for tr in verified_edges.get(cur, ()):
                        if tr.successor_isin in earliest_by_isin and tr.effective_date != earliest_by_isin[tr.successor_isin]:
                            raise ValueError(
                                f"transition effective_date mismatch for {sec_id}: "
                                f"{tr.predecessor_isin}->{tr.successor_isin} {tr.effective_date} != {earliest_by_isin[tr.successor_isin]}"
                            )
                        if tr.successor_isin not in reachable:
                            reachable.add(tr.successor_isin)
                            stack.append(tr.successor_isin)
                missing_links = distinct_isins - reachable
                if missing_links:
                    raise ValueError(
                        f"disconnected cross-ISIN transition chain for {sec_id}: "
                        f"unreachable ISINs={sorted(missing_links)}"
                    )

        self._mappings: tuple[IdentityMapping, ...] = ordered
        self._transitions: tuple[IdentityTransition, ...] = ordered_transitions

    @property
    def mappings(self) -> tuple[IdentityMapping, ...]:
        return self._mappings

    @property
    def transitions(self) -> tuple[IdentityTransition, ...]:
        return self._transitions

    @classmethod
    def from_json_dict(cls, payload: Any) -> "IdentityRegistry":
        if type(payload) is not dict:
            raise ValueError("identity configuration root must be a JSON object")
        version = payload.get("schema_version")
        if type(version) is not int or version != IDENTITY_SCHEMA_VERSION:
            raise ValueError(f"unsupported schema_version: {version!r}")
        raw_mappings = payload.get("mappings")
        if type(raw_mappings) is not list:
            raise ValueError("'mappings' must be a list")
        parsed: list[IdentityMapping] = []
        for idx, item in enumerate(raw_mappings):
            if type(item) is not dict:
                raise ValueError(f"mapping[{idx}] must be an object")
            try:
                raw_refs = item.get("evidence_refs", [])
                if type(raw_refs) is not list:
                    raise ValueError("evidence_refs must be a list")
                refs = tuple(
                    EvidenceRef(
                        source_id=r["source_id"],
                        description=r["description"],
                        source_type=r.get("source_type", "synthetic"),
                        url=r.get("url"),
                    )
                    for r in raw_refs
                )
                parsed.append(
                    IdentityMapping(
                        security_id=item["security_id"],
                        universe_ticker=item["universe_ticker"],
                        exchange=item["exchange"],
                        historical_symbol=item["historical_symbol"],
                        historical_isin=item["historical_isin"],
                        valid_from=_parse_strict_date(item.get("valid_from"), "valid_from"),  # type: ignore[arg-type]
                        valid_to=_parse_strict_date(item.get("valid_to"), "valid_to", allow_none=True),
                        trading_series=item["trading_series"],
                        event_type=EventType(item["event_type"]),
                        evidence_status=EvidenceStatus(item["evidence_status"]),
                        evidence_refs=refs,
                        effective_date=_parse_strict_date(item.get("effective_date"), "effective_date"),  # type: ignore[arg-type]
                        announcement_date=_parse_strict_date(item.get("announcement_date"), "announcement_date", allow_none=True),
                        availability_date=_parse_strict_date(item.get("availability_date"), "availability_date", allow_none=True),
                        provenance=item.get("provenance", ""),
                    )
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"invalid mapping[{idx}]: {exc}") from exc

        raw_transitions = payload.get("transitions", [])
        if type(raw_transitions) is not list:
            raise ValueError("'transitions' must be a list")
        parsed_transitions: list[IdentityTransition] = []
        for idx, item in enumerate(raw_transitions):
            if type(item) is not dict:
                raise ValueError(f"transition[{idx}] must be an object")
            try:
                raw_refs = item.get("evidence_refs", [])
                if type(raw_refs) is not list:
                    raise ValueError("evidence_refs must be a list")
                refs = tuple(
                    EvidenceRef(
                        source_id=r["source_id"],
                        description=r["description"],
                        source_type=r.get("source_type", "synthetic"),
                        url=r.get("url"),
                    )
                    for r in raw_refs
                )
                parsed_transitions.append(
                    IdentityTransition(
                        security_id=item["security_id"],
                        predecessor_isin=item["predecessor_isin"],
                        successor_isin=item["successor_isin"],
                        effective_date=_parse_strict_date(item.get("effective_date"), "effective_date"),  # type: ignore[arg-type]
                        event_type=EventType(item["event_type"]),
                        evidence_status=EvidenceStatus(item["evidence_status"]),
                        evidence_refs=refs,
                        availability_date=_parse_strict_date(item.get("availability_date"), "availability_date", allow_none=True),
                    )
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"invalid transition[{idx}]: {exc}") from exc
        return cls(parsed, transitions=parsed_transitions)

    @classmethod
    def from_json_file(cls, path: Path) -> "IdentityRegistry":
        raw = Path(path).read_text(encoding="utf-8")
        try:
            payload = json.loads(raw, object_pairs_hook=_no_dup_pairs_hook)
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid identity JSON: {exc}") from exc
        return cls.from_json_dict(payload)

    def resolve(
        self,
        trading_date: date,
        exchange: str,
        historical_symbol: str,
        historical_isin: str | None,
        trading_series: str,
        as_of: date | None = None,
        strict_pit: bool = True,
    ) -> IdentityResolution:
        """Resolve one historical observation strictly without guessing or leaking future evidence.

        When ``as_of`` is provided and ``strict_pit=True`` (the safe default), future observations
        (``trading_date > as_of``) and unavailable mappings/transitions are excluded so adding
        future evidence cannot alter ANY field of the returned ``IdentityResolution``.
        Pass ``strict_pit=False`` explicitly to request diagnostic ``EVIDENCE_UNAVAILABLE`` output.
        """
        _parse_strict_date(trading_date, "trading_date")
        _parse_strict_date(as_of, "as_of", allow_none=True)
        ex = _require_non_empty_str(exchange, "exchange")
        sym = _require_non_empty_str(historical_symbol, "historical_symbol")
        srs = _require_non_empty_str(trading_series, "trading_series")
        elig = EligibilityStatus.ELIGIBLE_EQ if srs == _ELIGIBLE_SERIES else EligibilityStatus.INELIGIBLE_NON_EQ

        if strict_pit and as_of is not None and trading_date > as_of:
            return IdentityResolution(
                status=ResolutionStatus.UNRESOLVED,
                eligibility=elig,
                trading_date=trading_date,
                exchange=ex,
                historical_symbol=sym,
                historical_isin=historical_isin.strip() if isinstance(historical_isin, str) and historical_isin.strip() else None,
                trading_series=srs,
                security_id=None,
                universe_ticker=None,
                matched_mapping=None,
                candidate_security_ids=(),
                as_of=as_of,
                reason="future_observation_after_as_of",
            )

        if historical_isin is None or not str(historical_isin).strip():
            return IdentityResolution(
                status=ResolutionStatus.UNRESOLVED,
                eligibility=elig,
                trading_date=trading_date,
                exchange=ex,
                historical_symbol=sym,
                historical_isin=None,
                trading_series=srs,
                security_id=None,
                universe_ticker=None,
                matched_mapping=None,
                candidate_security_ids=(),
                as_of=as_of,
                reason="missing_isin",
            )
        isin = validate_isin(historical_isin.strip())

        pool = (
            [m for m in self._mappings if m.is_available_as_of(as_of)]
            if (strict_pit and as_of is not None)
            else list(self._mappings)
        )

        exact_key_all = [
            m for m in pool
            if m.exchange == ex
            and m.historical_symbol == sym
            and m.historical_isin == isin
            and m.trading_series == srs
        ]
        if not exact_key_all:
            # Check if ticker exists with a DIFFERENT ISIN (conflict / unverified ISIN change).
            # In point-in-time mode, filter out future/unavailable mappings to prevent leakage.
            sym_other_isin = sorted({
                m.security_id for m in pool
                if m.exchange == ex
                and m.historical_symbol == sym
                and m.trading_series == srs
                and m.covers(trading_date)
                and (as_of is None or m.is_available_as_of(as_of))
            })
            if sym_other_isin:
                return IdentityResolution(
                    status=ResolutionStatus.CONFLICTING_EVIDENCE,
                    eligibility=elig,
                    trading_date=trading_date,
                    exchange=ex,
                    historical_symbol=sym,
                    historical_isin=isin,
                    trading_series=srs,
                    security_id=None,
                    universe_ticker=None,
                    matched_mapping=None,
                    candidate_security_ids=tuple(sym_other_isin),
                    as_of=as_of,
                    reason="symbol_matches_different_isin",
                )
            return IdentityResolution(
                status=ResolutionStatus.UNRESOLVED,
                eligibility=elig,
                trading_date=trading_date,
                exchange=ex,
                historical_symbol=sym,
                historical_isin=isin,
                trading_series=srs,
                security_id=None,
                universe_ticker=None,
                matched_mapping=None,
                candidate_security_ids=(),
                as_of=as_of,
                reason="no_mapping_found",
            )

        in_window = [m for m in exact_key_all if m.covers(trading_date)]
        if not in_window:
            cands = (
                tuple(sorted({m.security_id for m in exact_key_all}))
                if as_of is None
                else tuple(sorted({m.security_id for m in exact_key_all if m.is_available_as_of(as_of)}))
            )
            return IdentityResolution(
                status=ResolutionStatus.OUTSIDE_VALIDITY_INTERVAL,
                eligibility=elig,
                trading_date=trading_date,
                exchange=ex,
                historical_symbol=sym,
                historical_isin=isin,
                trading_series=srs,
                security_id=None,
                universe_ticker=None,
                matched_mapping=None,
                candidate_security_ids=cands,
                as_of=as_of,
                reason="outside_validity_interval",
            )

        if as_of is not None:
            available = [m for m in in_window if m.is_available_as_of(as_of)]
            if not available:
                # Never leak unavailable/future security_ids in point-in-time mode.
                return IdentityResolution(
                    status=ResolutionStatus.EVIDENCE_UNAVAILABLE,
                    eligibility=elig,
                    trading_date=trading_date,
                    exchange=ex,
                    historical_symbol=sym,
                    historical_isin=isin,
                    trading_series=srs,
                    security_id=None,
                    universe_ticker=None,
                    matched_mapping=None,
                    candidate_security_ids=(),
                    as_of=as_of,
                    reason="evidence_not_available_as_of_date",
                )
            in_window = available

        if len(in_window) > 1:
            return IdentityResolution(
                status=ResolutionStatus.AMBIGUOUS,
                eligibility=elig,
                trading_date=trading_date,
                exchange=ex,
                historical_symbol=sym,
                historical_isin=isin,
                trading_series=srs,
                security_id=None,
                universe_ticker=None,
                matched_mapping=None,
                candidate_security_ids=tuple(sorted({m.security_id for m in in_window})),
                as_of=as_of,
                reason="multiple_candidates",
            )

        match = in_window[0]
        if match.evidence_status is EvidenceStatus.CONFLICTING:
            return IdentityResolution(
                status=ResolutionStatus.CONFLICTING_EVIDENCE,
                eligibility=elig,
                trading_date=trading_date,
                exchange=ex,
                historical_symbol=sym,
                historical_isin=isin,
                trading_series=srs,
                security_id=None,
                universe_ticker=None,
                matched_mapping=match,
                candidate_security_ids=(match.security_id,),
                as_of=as_of,
                reason="conflicting_evidence",
            )
        if match.evidence_status is not EvidenceStatus.VERIFIED:
            return IdentityResolution(
                status=ResolutionStatus.UNRESOLVED,
                eligibility=elig,
                trading_date=trading_date,
                exchange=ex,
                historical_symbol=sym,
                historical_isin=isin,
                trading_series=srs,
                security_id=None,
                universe_ticker=None,
                matched_mapping=match,
                candidate_security_ids=(match.security_id,),
                as_of=as_of,
                reason=f"evidence_status_{match.evidence_status.value}",
            )

        # Transition-level PIT check: if this security_id has >1 ISIN and as_of is given,
        # require every transition link on the path from initial_isin to match.historical_isin
        # to be available as_of (prevents leaking retrospective continuity before announcement).
        if as_of is not None:
            sec_recs = [m for m in self._mappings if m.security_id == match.security_id]
            distinct_isins = {r.historical_isin for r in sec_recs}
            if len(distinct_isins) > 1:
                earliest_by_isin = {
                    i: min(r.valid_from for r in sec_recs if r.historical_isin == i)
                    for i in distinct_isins
                }
                initial_isin = min(earliest_by_isin, key=lambda k: (earliest_by_isin[k], k))
                if match.historical_isin != initial_isin:
                    avail_edges: dict[str, list[str]] = {}
                    for tr in self._transitions:
                        if tr.security_id == match.security_id and tr.evidence_status is EvidenceStatus.VERIFIED and tr.is_available_as_of(as_of):
                            avail_edges.setdefault(tr.predecessor_isin, []).append(tr.successor_isin)
                    seen_i: set[str] = {initial_isin}
                    stk = [initial_isin]
                    while stk:
                        cur = stk.pop()
                        for nxt in avail_edges.get(cur, ()):
                            if nxt not in seen_i:
                                seen_i.add(nxt)
                                stk.append(nxt)
                    if match.historical_isin not in seen_i:
                        return IdentityResolution(
                            status=ResolutionStatus.EVIDENCE_UNAVAILABLE if not strict_pit else ResolutionStatus.UNRESOLVED,
                            eligibility=elig,
                            trading_date=trading_date,
                            exchange=ex,
                            historical_symbol=sym,
                            historical_isin=isin,
                            trading_series=srs,
                            security_id=None,
                            universe_ticker=None,
                            matched_mapping=None,
                            candidate_security_ids=(),
                            as_of=as_of,
                            reason="transition_evidence_unavailable_as_of_date",
                        )

        return IdentityResolution(
            status=ResolutionStatus.RESOLVED,
            eligibility=elig,
            trading_date=trading_date,
            exchange=ex,
            historical_symbol=sym,
            historical_isin=isin,
            trading_series=srs,
            security_id=match.security_id,
            universe_ticker=match.universe_ticker,
            matched_mapping=match,
            candidate_security_ids=(match.security_id,),
            as_of=as_of,
            reason="verified_match",
        )
