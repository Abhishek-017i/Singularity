# Temporal Security Identity Mapping Engine (`research/data_pipeline/identity.py`)

## 1. Purpose

Provides an immutable, strictly validated, deterministic, evidence-aware mapping layer between normalized historical NSE observations and stable internal surrogate security identifiers (`security_id`).

Does **not** perform network requests, automatic graph-component merging, name/price similarity matching, forward-filling, corporate-action adjustments, or final 60-stock dataset export.

## 2. Public API & Models

- `IDENTITY_SCHEMA_VERSION = 1`
- `validate_isin(isin)` — validates ISO 6166 format (`^[A-Z]{2}[A-Z0-9]{9}[0-9]$`) and Luhn check digit.
- Enums:
  - `EvidenceStatus`: `verified`, `observed_unverified`, `unresolved`, `conflicting`
  - `EventType`: `initial_observation`, `listing`, `symbol_rename`, `isin_replacement`, `merger`, `demerger`, `series_change`, `delisting`, `unresolved`
  - `ResolutionStatus`: `resolved`, `unresolved`, `ambiguous`, `conflicting_evidence`, `outside_validity_interval`, `evidence_unavailable`
  - `EligibilityStatus`: `eligible_eq`, `ineligible_non_eq`
- Frozen dataclasses: `EvidenceRef`, `IdentityMapping`, `IdentityTransition`, `IdentityResolution`
- `IdentityRegistry`:
  - `IdentityRegistry(mappings, transitions=())` — validates uniqueness, non-overlapping intervals, and verified-only cross-ISIN continuity.
  - `IdentityRegistry.from_json_dict(payload)` / `from_json_file(path)` — strict schema loading with duplicate-JSON-key detection.
  - `IdentityRegistry.resolve(trading_date, exchange, historical_symbol, historical_isin, trading_series, as_of=None)`.

## 3. Temporal & Evidence Semantics

- **Interval convention**: closed inclusive `[valid_from, valid_to]` (`valid_to=None` means open-ended).
- **Verified evidence rule**: `evidence_status="verified"` requires at least one `EvidenceRef`.
- **Cross-ISIN continuity rule**: a single `security_id` may span multiple ISINs **only** when every mapping for that `security_id` has `evidence_status="verified"`.
- **Eligibility separation**: `EQ` → `ELIGIBLE_EQ`; all other series (e.g., `BE`) → `INELIGIBLE_NON_EQ`, independent of whether identity resolves.
- **Point-in-time (`as_of`) mode**: excludes any mapping whose `availability_date` is `None` or `> as_of`; returns `UNRESOLVED` in strict mode for hidden mappings rather than leaking future evidence.

## 4. Phase 1C.4.4.2.2 approval policy

Run research/tests/build_identity_config.py from the repository environment. The JSON
keeps universe.csv order for SEC_0001 through SEC_0060. Only top-level mappings
and transitions enter IdentityRegistry. The selected array preserves membership.
The quarantine array preserves seven observation spans and four unresolved edges.
Never concatenate candidate histories with approved mappings.

The registry requires explicit verified continuity for different ISINs. An official
split plus consecutive observations supports retrospective inference but cannot
rule out another instrument under a reused symbol. Require an authoritative
predecessor/successor link before promoting each edge. A same-ISIN rename has
both an exchange symbol record and matching EQ observations. NAVA's verified
rename stays with its isolated history to avoid returning an incomplete chain.

At day precision use the issue date as an event availability proxy and the
first observed EQ session close as a local evidence proxy. Neither establishes
intraday dissemination. Mapping availability requires both where applicable.
Unknown ATGL publication blocks strict PIT on the successor indefinitely.
Universe tickers are retrospective labels. PIT counts measure identity lookup
within observed spans, without certifying historical universe selection.
Initial observations give no official IPO dates. Check series eligibility
separately from validity intervals. See historical_identity_evidence_report.md
for dates, source hashes and the complete roster.

## 5. Interpretation and reproduction

The 60 selected slots comprise 56 complete strict PIT histories within observed
EQ spans, one partial strict PIT history (ATGL) and three quarantined histories
(AFFLE, NAVA, VBL). All 57 approved histories resolve retrospectively.
The four unresolved predecessor/successor relationships stay outside the registry.
The current universe introduces survivorship and selection bias. A day-level
availability proxy cannot certify a fully point-in-time backtest.

The final 493 BE-only sessions include 10 JUBLINGREA observations before the first
EQ row. The frozen JSON's be_only field covers the earlier five-name subtotal
only. Concurrent BL (317) and T0 (12) stay outside EQ. See the evidence report
for the local rebuild and checksum procedure. Normal offline checks use only
tracked files: run `python -B -m pytest research/tests/test_identity_config.py`.
Python 3.10 runtime checks and independent teammate validation remain pending.

## 6. Engine coverage command

```powershell
.venv\Scripts\python.exe -B -m coverage run --branch --source=research.data_pipeline.identity -m pytest -p no:cacheprovider research/tests/test_identity.py -q
.venv\Scripts\python.exe -B -m coverage report -m
```
