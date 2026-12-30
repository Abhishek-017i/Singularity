# Data Quality Validation Engine Design (Phase 1C.5)

## 1. Purpose & Five-Dimension Readiness Model

`research/data_pipeline/quality.py` validates normalized NSE equity observations without mutating, dropping, winsorizing, or forward-filling raw prices. Every stock-session cell preserves five independent status dimensions:

1. **Raw observation validity** (`raw_valid`: structural, type, finite positive `Decimal` OHLC, `H >= max(O,L,C)`, `L <= min(O,C)`, nonnegative `int` volume including `> 2^31 - 1`, non-empty symbol & provenance).
2. **Historical identity validity** (`identity_status`: approved temporal `IdentityRegistry`, preserving `AFFLE`/`NAVA`/`VBL` quarantine).
3. **Corporate-action coverage** (`CorporateActionCoverage.UNKNOWN` while accepted historical corporate-action receipts == `0`).
4. **Adjustment eligibility** (`AdjustmentEligibility`: `ineligible_invalid_raw`, `ineligible_non_eq`, `ineligible_identity_blocked`, `ineligible_unknown_coverage`).
5. **Research dataset readiness** (`ResearchReadiness.NOT_READY` until all upstream gates pass).

## 2. Configurable Causal Anomaly Rules (`QualityThresholds`)

All statistical checks in `CausalAnomalyTracker` are strictly trailing-only (**zero future leakage**, no centered windows):

| Rule Code | Default Threshold | Severity | Notes |
|---|---|---|---|
| `extreme_close_return` | `|close / prev_close - 1| >= 0.20` | `warning` | Contiguous session only; never infers adjustment factors |
| `extreme_overnight_gap` | `|open / prev_close - 1| >= 0.15` | `warning` | Contiguous session only |
| `unusual_intraday_range` | `(high - low) / open >= 0.25` | `warning` | Flagged for review only |
| `volume_spike` | `vol >= 10 × median(trailing 20)` | `info` | Skips when history `< min_volume_history` or median is `0` |
| `repeated_unchanged_close` | run `>= 5` sessions | `info` | Flagged for review only |
| `zero_volume_run` | run `>= 3` sessions | `warning` | Flagged for review only |

Thresholds are configurable diagnostic parameters, not universal market rules.

## 3. Severity & Disposition Policy

- `Severity`: `info`, `warning`, `error`, `critical`.
- `Disposition`: `accept_raw`, `exclude_non_eq`, `quarantine_identity`, `block_pit_unavailable`, `review_anomaly`, `reject_invalid`, `block_adjusted`.
- Valid raw observations may pass raw-data quality while remaining `ineligible_unknown_coverage` / `not_ready` for certified adjusted research use.
