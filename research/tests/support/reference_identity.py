"""Independent stdlib-only reference model for research/data_pipeline/identity.py.

Uses linear scans and plain dicts/tuples. Imports ZERO code from ``research.data_pipeline``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class RefMapping:
    security_id: str
    universe_ticker: str
    exchange: str
    historical_symbol: str
    historical_isin: str
    valid_from: date
    valid_to: date | None
    trading_series: str
    evidence_status: str
    availability_date: date | None


@dataclass(frozen=True)
class RefResolution:
    status: str
    eligibility: str
    security_id: str | None
    universe_ticker: str | None
    candidate_security_ids: tuple[str, ...]


def _in_interval(d: date, start: date, end: date | None) -> bool:
    if d < start:
        return False
    return end is None or d <= end


def _available(avail: date | None, as_of: date) -> bool:
    return avail is not None and avail <= as_of


def ref_resolve(
    mappings: list[RefMapping],
    trading_date: date,
    exchange: str,
    symbol: str,
    isin: str | None,
    series: str,
    as_of: date | None = None,
    strict_pit: bool = True,
) -> RefResolution:
    elig = "eligible_eq" if series == "EQ" else "ineligible_non_eq"
    if strict_pit and as_of is not None and trading_date > as_of:
        return RefResolution("unresolved", elig, None, None, ())
    if not isin or not isin.strip():
        return RefResolution("unresolved", elig, None, None, ())
    clean_isin = isin.strip()

    pool = [m for m in mappings if _available(m.availability_date, as_of)] if (strict_pit and as_of is not None) else list(mappings)
    exact = [
        m for m in pool
        if m.exchange == exchange
        and m.historical_symbol == symbol
        and m.historical_isin == clean_isin
        and m.trading_series == series
    ]
    if not exact:
        other = sorted({
            m.security_id for m in pool
            if m.exchange == exchange
            and m.historical_symbol == symbol
            and m.trading_series == series
            and _in_interval(trading_date, m.valid_from, m.valid_to)
            and (as_of is None or _available(m.availability_date, as_of))
        })
        if other:
            return RefResolution("conflicting_evidence", elig, None, None, tuple(other))
        return RefResolution("unresolved", elig, None, None, ())

    in_win = [m for m in exact if _in_interval(trading_date, m.valid_from, m.valid_to)]
    if not in_win:
        cands = (
            sorted({m.security_id for m in exact})
            if as_of is None
            else sorted({m.security_id for m in exact if _available(m.availability_date, as_of)})
        )
        return RefResolution("outside_validity_interval", elig, None, None, tuple(cands))

    if as_of is not None:
        avail = [m for m in in_win if _available(m.availability_date, as_of)]
        if not avail:
            return RefResolution("evidence_unavailable", elig, None, None, ())
        in_win = avail

    if len(in_win) > 1:
        return RefResolution("ambiguous", elig, None, None, tuple(sorted({m.security_id for m in in_win})))

    hit = in_win[0]
    if hit.evidence_status == "conflicting":
        return RefResolution("conflicting_evidence", elig, None, None, (hit.security_id,))
    if hit.evidence_status != "verified":
        return RefResolution("unresolved", elig, None, None, (hit.security_id,))
    return RefResolution("resolved", elig, hit.security_id, hit.universe_ticker, (hit.security_id,))
