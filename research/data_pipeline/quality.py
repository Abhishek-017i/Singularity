"""Deterministic historical data quality validation engine (Phase 1C.5).

Preserves five strictly separate status dimensions per stock-session cell:
1. Raw observation validity (structural + exact OHLCV checks)
2. Historical identity validity (approved temporal IdentityRegistry + quarantine)
3. Corporate-action coverage (``unknown`` while accepted historical receipts == 0)
4. Adjustment eligibility (blocked whenever coverage is unknown or identity is blocked)
5. Research dataset readiness (``not_ready`` until all upstream gates pass)

Statistical anomaly checks are strictly causal (trailing windows only; zero
future leakage). Outliers are flagged for review and NEVER silently altered,
winsorized, dropped, or forward-filled.
"""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import Enum
import hashlib
import json
from pathlib import Path
from statistics import median
from typing import Iterable


QUALITY_SCHEMA_VERSION = 1
QUARANTINED_TICKERS = frozenset({"AFFLE", "NAVA", "VBL"})


class Severity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class Disposition(str, Enum):
    ACCEPT_RAW = "accept_raw"
    EXCLUDE_NON_EQ = "exclude_non_eq"
    QUARANTINE_IDENTITY = "quarantine_identity"
    BLOCK_PIT_UNAVAILABLE = "block_pit_unavailable"
    REVIEW_ANOMALY = "review_anomaly"
    REJECT_INVALID = "reject_invalid"
    BLOCK_ADJUSTED = "block_adjusted"


class CorporateActionCoverage(str, Enum):
    UNKNOWN = "unknown"


class AdjustmentEligibility(str, Enum):
    INELIGIBLE_UNKNOWN_COVERAGE = "ineligible_unknown_coverage"
    INELIGIBLE_IDENTITY_BLOCKED = "ineligible_identity_blocked"
    INELIGIBLE_NON_EQ = "ineligible_non_eq"
    INELIGIBLE_INVALID_RAW = "ineligible_invalid_raw"


class ResearchReadiness(str, Enum):
    NOT_READY = "not_ready"


@dataclass(frozen=True)
class QualityThresholds:
    """Configurable diagnostic thresholds (not universal market rules)."""

    extreme_return_abs: Decimal = Decimal("0.20")
    extreme_gap_abs: Decimal = Decimal("0.15")
    unusual_range_ratio: Decimal = Decimal("0.25")
    volume_spike_multiple: Decimal = Decimal("10")
    min_volume_history: int = 20
    unchanged_close_run: int = 5
    zero_volume_run: int = 3

    def __post_init__(self) -> None:
        if self.extreme_return_abs <= 0 or self.extreme_gap_abs <= 0 or self.unusual_range_ratio <= 0:
            raise ValueError("price thresholds must be positive")
        if self.volume_spike_multiple <= 1:
            raise ValueError("volume_spike_multiple must be > 1")
        if self.min_volume_history < 1 or self.unchanged_close_run < 2 or self.zero_volume_run < 1:
            raise ValueError("window/run thresholds must be positive (>= 2 for unchanged_close_run)")


@dataclass(frozen=True)
class QualityFinding:
    code: str
    severity: Severity
    disposition: Disposition
    security_id: str | None
    historical_symbol: str | None
    historical_isin: str | None
    trading_date: date
    field: str
    observed_value: str
    expected_constraint: str
    provenance: str
    explanation: str


@dataclass(frozen=True)
class CellReadiness:
    trading_date: date
    security_id: str
    universe_ticker: str
    raw_valid: bool
    identity_status: str
    corporate_action_coverage: CorporateActionCoverage
    adjustment_eligibility: AdjustmentEligibility
    research_readiness: ResearchReadiness


@dataclass(frozen=True)
class ObservationInput:
    """Minimal immutable input contract for record-level quality validation."""

    trading_date: date
    security_id: str | None
    historical_symbol: str
    historical_isin: str | None
    trading_series: str
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int
    provenance: str


def validate_ohlcv_record(obs: ObservationInput) -> tuple[bool, tuple[QualityFinding, ...]]:
    """Validate structural, type, exact OHLCV, and provenance invariants."""
    findings: list[QualityFinding] = []

    def add(code: str, sev: Severity, field: str, val: str, exp: str, msg: str) -> None:
        findings.append(
            QualityFinding(
                code=code,
                severity=sev,
                disposition=Disposition.REJECT_INVALID,
                security_id=obs.security_id,
                historical_symbol=obs.historical_symbol or None,
                historical_isin=obs.historical_isin,
                trading_date=obs.trading_date,
                field=field,
                observed_value=val,
                expected_constraint=exp,
                provenance=obs.provenance,
                explanation=msg,
            )
        )

    if type(obs.trading_date) is not date:
        add("invalid_date_type", Severity.CRITICAL, "trading_date", repr(obs.trading_date), "datetime.date", "Non-date trading_date")
    if not isinstance(obs.historical_symbol, str) or not obs.historical_symbol.strip():
        add("missing_symbol", Severity.ERROR, "historical_symbol", repr(obs.historical_symbol), "non-empty str", "Missing historical symbol")
    if not isinstance(obs.provenance, str) or not obs.provenance.strip():
        add("missing_provenance", Severity.ERROR, "provenance", repr(obs.provenance), "non-empty str", "Missing source provenance")

    prices = (("open", obs.open), ("high", obs.high), ("low", obs.low), ("close", obs.close))
    all_dec_ok = True
    for fname, px in prices:
        if type(px) is not Decimal or not px.is_finite():
            add("invalid_price_type", Severity.CRITICAL, fname, repr(px), "finite Decimal", f"{fname} must be finite Decimal")
            all_dec_ok = False
        elif px <= 0:
            add("non_positive_price", Severity.ERROR, fname, str(px), "> 0", f"{fname} must be strictly positive")
            all_dec_ok = False

    if all_dec_ok:
        if obs.high < obs.low or obs.high < obs.open or obs.high < obs.close:
            add("invalid_ohlc_high", Severity.ERROR, "high", f"O={obs.open},H={obs.high},L={obs.low},C={obs.close}", "H >= max(O,L,C)", "High violates OHLC bound")
        if obs.low > obs.open or obs.low > obs.close:
            add("invalid_ohlc_low", Severity.ERROR, "low", f"O={obs.open},H={obs.high},L={obs.low},C={obs.close}", "L <= min(O,C)", "Low violates OHLC bound")

    if type(obs.volume) is not int or obs.volume < 0:
        add("invalid_volume", Severity.ERROR, "volume", repr(obs.volume), "int >= 0", "Volume must be a non-negative integer")

    has_error = any(f.severity in (Severity.ERROR, Severity.CRITICAL) for f in findings)
    return (not has_error), tuple(findings)


class CausalAnomalyTracker:
    """Strictly causal (trailing-only) anomaly detector per security_id.

    Never inspects future observations, never modifies raw OHLCV values, and
    safely handles zero-variance or insufficient-history windows.
    """

    def __init__(self, thresholds: QualityThresholds | None = None) -> None:
        self._th = thresholds or QualityThresholds()
        self._prev_close: dict[str, Decimal] = {}
        self._prev_date: dict[str, date] = {}
        self._vol_hist: dict[str, deque[int]] = defaultdict(lambda: deque(maxlen=self._th.min_volume_history))
        self._unchanged_run: dict[str, int] = defaultdict(int)
        self._zero_vol_run: dict[str, int] = defaultdict(int)

    def observe(
        self,
        security_id: str,
        obs: ObservationInput,
        contiguous_session: bool = True,
    ) -> tuple[QualityFinding, ...]:
        findings: list[QualityFinding] = []
        th = self._th

        def flag(code: str, sev: Severity, field: str, val: str, exp: str, msg: str) -> None:
            findings.append(
                QualityFinding(
                    code=code,
                    severity=sev,
                    disposition=Disposition.REVIEW_ANOMALY,
                    security_id=security_id,
                    historical_symbol=obs.historical_symbol,
                    historical_isin=obs.historical_isin,
                    trading_date=obs.trading_date,
                    field=field,
                    observed_value=val,
                    expected_constraint=exp,
                    provenance=obs.provenance,
                    explanation=msg,
                )
            )

        prev_c = self._prev_close.get(security_id)
        if prev_c is not None and contiguous_session and prev_c > 0:
            ret = (obs.close - prev_c) / prev_c
            if abs(ret) >= th.extreme_return_abs:
                flag("extreme_close_return", Severity.WARNING, "close", f"{ret:.6f}", f"|r| < {th.extreme_return_abs}", "Extreme close-to-close return (may be legitimate move or corporate action)")
            gap = (obs.open - prev_c) / prev_c
            if abs(gap) >= th.extreme_gap_abs:
                flag("extreme_overnight_gap", Severity.WARNING, "open", f"{gap:.6f}", f"|gap| < {th.extreme_gap_abs}", "Extreme overnight gap relative to prior close")

        if obs.open > 0:
            rng_ratio = (obs.high - obs.low) / obs.open
            if rng_ratio >= th.unusual_range_ratio:
                flag("unusual_intraday_range", Severity.WARNING, "high_low", f"{rng_ratio:.6f}", f"(H-L)/O < {th.unusual_range_ratio}", "Unusual intraday range ratio")

        vh = self._vol_hist[security_id]
        if len(vh) >= th.min_volume_history:
            med = Decimal(str(median(vh)))
            if med > 0 and Decimal(obs.volume) >= med * th.volume_spike_multiple:
                flag("volume_spike", Severity.INFO, "volume", str(obs.volume), f"< {th.volume_spike_multiple}x trailing median ({med})", "Volume spike vs causal trailing median")
        vh.append(obs.volume)

        if prev_c is not None and obs.close == prev_c:
            self._unchanged_run[security_id] += 1
            if self._unchanged_run[security_id] >= th.unchanged_close_run:
                flag("repeated_unchanged_close", Severity.INFO, "close", str(obs.close), f"run < {th.unchanged_close_run}", "Repeated unchanged close price")
        else:
            self._unchanged_run[security_id] = 1

        if obs.volume == 0:
            self._zero_vol_run[security_id] += 1
            if self._zero_vol_run[security_id] >= th.zero_volume_run:
                flag("zero_volume_run", Severity.WARNING, "volume", "0", f"run < {th.zero_volume_run}", "Extended zero-volume period")
        else:
            self._zero_vol_run[security_id] = 0

        self._prev_close[security_id] = obs.close
        self._prev_date[security_id] = obs.trading_date
        return tuple(findings)


def classify_cell_readiness(
    trading_date: date,
    security_id: str,
    universe_ticker: str,
    raw_valid: bool,
    identity_status: str,
    trading_series: str | None,
    accepted_ca_receipts: int = 0,
) -> CellReadiness:
    """Assign five independent readiness dimensions without conflating raw and adjusted validity."""
    ca_cov = CorporateActionCoverage.UNKNOWN if accepted_ca_receipts == 0 else CorporateActionCoverage.UNKNOWN
    if not raw_valid:
        adj_elig = AdjustmentEligibility.INELIGIBLE_INVALID_RAW
    elif trading_series is not None and trading_series != "EQ":
        adj_elig = AdjustmentEligibility.INELIGIBLE_NON_EQ
    elif identity_status != "resolved":
        adj_elig = AdjustmentEligibility.INELIGIBLE_IDENTITY_BLOCKED
    else:
        adj_elig = AdjustmentEligibility.INELIGIBLE_UNKNOWN_COVERAGE
    return CellReadiness(
        trading_date=trading_date,
        security_id=security_id,
        universe_ticker=universe_ticker,
        raw_valid=raw_valid,
        identity_status=identity_status,
        corporate_action_coverage=ca_cov,
        adjustment_eligibility=adj_elig,
        research_readiness=ResearchReadiness.NOT_READY,
    )


def digest_quality_summary(summary: dict) -> str:
    """Return canonical SHA-256 hex digest of a deterministic quality summary."""
    canon = json.dumps(summary, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canon).hexdigest()
