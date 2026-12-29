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
- Frozen dataclasses: `EvidenceRef`, `IdentityMapping`, `IdentityResolution`
- `IdentityRegistry`:
  - `IdentityRegistry(mappings)` — validates uniqueness, non-overlapping intervals, and verified-only cross-ISIN continuity.
  - `IdentityRegistry.from_json_dict(payload)` / `from_json_file(path)` — strict schema loading with duplicate-JSON-key detection.
  - `IdentityRegistry.resolve(trading_date, exchange, historical_symbol, historical_isin, trading_series, as_of=None)`.

## 3. Temporal & Evidence Semantics

- **Interval convention**: closed inclusive `[valid_from, valid_to]` (`valid_to=None` means open-ended).
- **Verified evidence rule**: `evidence_status="verified"` requires at least one `EvidenceRef`.
- **Cross-ISIN continuity rule**: a single `security_id` may span multiple ISINs **only** when every mapping for that `security_id` has `evidence_status="verified"`.
- **Eligibility separation**: `EQ` → `ELIGIBLE_EQ`; all other series (e.g., `BE`) → `INELIGIBLE_NON_EQ`, independent of whether identity resolves.
- **Point-in-time (`as_of`) mode**: excludes any mapping whose `availability_date` is `None` or `> as_of`; returns `EVIDENCE_UNAVAILABLE` rather than leaking future evidence.

## 4. Known Limitations

- Synthetic fixtures only are tested in Phase 1C.4.2; no production 60-stock mapping JSON claiming official verification exists yet.
- The `AFFLE` 65-session earlier-window discrepancy remains unresolved.
- Advanced property, differential, exhaustive, mutation, and stress testing for `identity.py` is scheduled for Phase 1C.4.3.

## 5. Verification Command

```powershell
.venv\Scripts\python.exe -B -m coverage run --branch --source=research.data_pipeline.identity -m pytest -p no:cacheprovider research/tests/test_identity.py -q
.venv\Scripts\python.exe -B -m coverage report -m
```
