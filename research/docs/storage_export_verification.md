# Canonical Parquet Storage and Contract 1 Export Verification

## 1. Published Generation Inventory (`v1-2021-2025-raw`)

Published atomically under gitignored `research/data/processed/generations/v1-2021-2025-raw/` and verified via `verify_published_generation()`:

| Artifact | Rows / Cells | Bytes | SHA-256 |
|---|---:|---:|---|
| `raw/prices_retrospective_raw.parquet` | `63,483` (`57` tickers) | `1,876,777` | `b1135165b8efd1cc515751da99beb9f0c2b70659d942d43e529a26150858e4a9` |
| `raw/prices_retrospective_raw.csv` | `63,483` (`57` tickers) | `3,342,083` | `0e10d44f7cfa9eb4c67add6c1dc6aa269964d52d25c920bdf1a69521770740eb` |
| `raw/prices_strict_pit_raw.parquet` | `62,429` (`57` tickers) | `1,851,204` | `10b695099080b65d7b6d47d58ec56918608c91588b8c7868fdc4f0990db30962` |
| `raw/prices_strict_pit_raw.csv` | `62,429` (`57` tickers) | `3,290,288` | `fd9c4378e5c25ecd8c4916ac2f40d5808c643b4a84e8e60373303d83e6f6f373` |
| `audit/readiness_retrospective.parquet` | `74,400` cells | `170,727` | `2bd3ff8660ddd41ab9059ec2b04137f63cb084d938113337be2ce1905b6bd268` |
| `audit/readiness_strict_pit.parquet` | `74,400` cells | `170,754` | `1e14af662ee9a71b44b60d25c3061f5df290d1ec3394d9954acebbe9ca4472a8` |
| `audit/quality_findings.parquet` | `1,006` findings | `36,613` | `5b1be36a72fa7f88bad8dfe479215390c02da883a384c0cf9f1f00219dbe60ad` |

All four raw price exports are **byte-identical** to the Phase 1C.6 two-pass deterministic checksums.

## 2. Readiness and Quality Findings Breakdown

- **Retrospective readiness (`74,400` cells):** `63,483` `resolved_raw_valid`, `3,720` `quarantined` (`AFFLE`, `NAVA`, `VBL`), `7,197` `no_eq_observation`.
- **Strict PIT readiness (`74,400` cells):** `62,429` `resolved_raw_valid`, `1,054` `pit_unavailable` (`ATGL` post-rename sessions), `3,720` `quarantined`, `7,197` `no_eq_observation`.
- **`ATGL` strict PIT reconciliation:** `8` resolved pre-rename `ADANIGAS` sessions (`2021-01-01..2021-01-12`) + `1,054` `pit_unavailable` + `178` `no_eq_observation` = `1,240`.
- **Quality findings (`1,006` total, policy-scoped separately):**
  - `retrospective`: `521` findings across `505` unique affected `(trading_date, security_id)` observations.
  - `strict_pit`: `485` findings across `470` unique affected `(trading_date, security_id)` observations.

## 3. Verification Results

- **Focused suite (`test_storage.py`, `test_export.py`):** `7 passed in 2.66s` (including 200-example deterministic Hypothesis test, failure injection, lock contention, immutable conflict, corruption/checksum checks, readiness & findings round-trips).
- **Targeted mutation campaign (`storage_mutation_runner.py`):** **`23 / 23 KILLED (100%)`** (`0` survivors, `0` invalid, `0` timeouts, `0` infrastructure errors). Initial run caught two real test gaps (`E01` hardcoded Contract 1 header, `E02` scientific-notation `Decimal` formatting); both were fixed and re-verified.
- **Branch coverage (`coverage --branch`):**
  - `storage.py`: `328` stmts, `19` missed, `94` branches, `10` partial (`92%`).
  - `export.py`: `33` stmts, `4` missed, `6` branches, `0` partial (`85%`).
- **Python 3.10 AST compatibility:** `PY310_AST_OK: 6` (actual Python 3.10 runtime verification remains pending CI).
- **Full repository regression suite:** **`563 passed, 53 subtests passed in 179.49s`**.
- **Independent full-row reconciliation:** Verified across all `125,912` exported rows (`63,483` retrospective + `62,429` strict PIT) directly against raw BhavCopy ZIPs using stdlib `zipfile` + `csv` (zero reuse of `storage.py`/`export.py`/`normalization.py` conversion helpers), proving `decimal128(18, 4)` represents every raw price with zero precision loss.

## 4. Integrity Checks

- **Frozen baseline hashes:** `9/9` matched unchanged (`identity.py`, `normalization.py`, `bhavcopy.py`, `trading_calendar.py`, `nse_calendar_2021_2025.json`, `universe.csv`, `identity_mappings_2021_2025.json`, `bhavcopy/manifest.json`, `exchange/README.md`).
- **Raw BhavCopy archives:** `1,240/1,240` verified (`0` missing, `0` mismatch).
- **Corporate-action receipts:** `0` accepted historical receipts.
- **Existing audit artifacts (`research/data/raw/audit/`):**
  - `historical_identity_investigation_2021_2025.json`: `3e5cc0db3c7cc029049cf47ff8b02242cc8d3eb15a6bb1bf61b95b1cd87d3b0a`
  - `historical_normalization_audit_2021_2025.json`: `e3198dc256a888e92ce3ecf88283f8ec9f0c09fe18daaf7fe5b276b3b9e12c9e`
  - `historical_quality_audit_2021_2025.json`: `39ac70c6903c653daa645ff76d7188f1bb18b8fb32468c31f99ccc5fddd47ce6`
- **Git ignore protection:** `git check-ignore research/data/processed/current.json` confirmed ignored.
- **Canonical `data/prices.csv`:** absent.
