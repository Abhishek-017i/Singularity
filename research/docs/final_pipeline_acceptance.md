# Final Research Data Pipeline Acceptance & Independent Validation Handoff

## 1. Requirements Traceability Matrix

| Requirement | Implementation | Evidence / Tests | Status |
|---|---|---|---|
| Deterministic 60-stock universe (`20/20/20`, seed 42) | `research/data_pipeline/universe.py`, `research/config/universe.csv` | `test_universe.py`, SHA-256 frozen | **PASS** |
| Historical NSE BhavCopy acquisition (2021–2025) | `research/data_pipeline/bhavcopy.py` | `1,240/1,240` archive SHA-256s verified (`0` corrupt) | **PASS** |
| Reconciled historical trading calendar | `research/data_pipeline/trading_calendar.py`, `nse_calendar_2021_2025.json` | `1,240` sessions, Bakri Id 2023 amendment verified | **PASS** |
| Exact-Decimal OHLCV normalization | `research/data_pipeline/normalization.py` | `3,134,307` source rows, `2,274,816` accepted, `0` rejected | **PASS** |
| Temporal & strict PIT security identity | `research/data_pipeline/identity.py`, `identity_mappings_2021_2025.json` | `AFFLE`, `NAVA`, `VBL` quarantined; `ATGL` strict PIT `8` resolved / `1,054` blocked | **PASS WITH LIMITATIONS** |
| Historical corporate-action evidence delivery | `research/data/raw/corporate_actions/manifest.json` | `0` accepted historical receipts (`corporate_action_coverage = "unknown"`) | **BLOCKED** |
| Corporate-action parser & exact adjustment engine | `corporate_actions.py`, `adjustments.py` | Verified on synthetic suites; zero certified adjusted historical rows | **PASS WITH LIMITATIONS** |
| Data quality validation (5 separate dimensions) | `research/data_pipeline/quality.py` | `74,400` cells/policy, `521` retro / `485` strict PIT findings | **PASS** |
| Canonical Parquet storage & Contract 1 CSV | `research/data_pipeline/storage.py`, `export.py` | `125,912/125,912` independent raw-ZIP reconciliation (`0` discrepancies) | **PASS** |
| Atomic generation publication & OS lock recovery | `storage.py` (`_publication_lock`, `publish_dataset_generation`) | Subprocess `proc.kill()` recovery, stale-parent race rejection | **PASS** |
| Incremental daily update engine & offline CLI | `research/data_pipeline/incremental.py` | `plan`, `validate`, `dry-run`, `apply`, `status`, `verify`, `resume` | **PASS** |
| Reproducibility & data provenance | Manifests, SHA-256 checksums, timestamp-free digests | Identical two-pass exports, deterministic `inc-<hash>` IDs | **PASS** |
| Git hygiene | `.gitignore` (`research/data/raw/`, `research/data/processed/`) | Zero generated market data tracked; `exchange/README.md` untouched | **PASS** |
| Python 3.10 runtime verification | `requirements.txt` (`pyarrow>=14.0.0`) | Ubuntu Python `3.10.22` GitHub CI passed (`568` tests, `53` subtests); local AST check `PY310_AST_OK: 9` | **PASS** |
| Independent human validation | Record in Section 2 & `VALIDATION.md` | Approved by Abhishek (`2026-12-30`) for raw pipeline scope; independent historical archive-to-Parquet cross-check not performed | **PASS WITH LIMITATIONS** |

## 2. Independent Reviewer Validation Checklist (for Abhishek)

1. [ ] Reproduce the deterministic 60-stock universe (`seed=42`) and verify `research/config/universe.csv` SHA-256 (`ae6c71323ce72b7e7357f23b20e834d72aa2fea46ec0051742d93d4efa0873a2`).
2. [ ] Spot-check representative legacy (`< 2024-07-08`) and UDiFF (`>= 2024-07-08`) raw BhavCopy archive records against `raw/prices_retrospective_raw.parquet`.
3. [ ] Independently compare at least 20 selected stock-session observations against an authorized secondary source.
4. [ ] Hand-work at least one documented split or bonus adjustment against the adjustment engine contract.
5. [ ] Confirm raw vs. adjusted separation: `corporate_action_coverage = "unknown"`, `certified_adjusted_rows = 0`, `research_readiness = "not_ready"`, and no canonical `data/prices.csv`.
6. [ ] Verify Parquet (`decimal128(18, 4)`, `int64` volume) and Contract 1 CSV (`date,ticker,open,high,low,close,volume`, LF-only, no scientific notation) compatibility.
7. [ ] Exercise an isolated synthetic incremental update using CLI `plan` → `validate` → `dry-run` → `apply` → `status` → `verify` → `resume`.
8. [ ] Review identity quarantines (`AFFLE`, `NAVA`, `VBL`) and `ATGL` strict PIT availability (`8` pre-rename `ADANIGAS` sessions, `1,054` blocked post-rename).
9. [ ] Review survivorship bias (2025-snapshot universe) and point-in-time availability limitations.
10. [ ] Record validation results and sign off below.

### Recorded Independent Validation Outcome (`2026-12-30`, PR #5, Commit `eb99982`)

Abhishek independently reviewed and approved the **raw historical data pipeline** on `2026-12-30` (recorded here as factual status without fabricating a handwritten signature):

- Ubuntu Python `3.10.22` GitHub CI passed: **`568` tests and `53` subtests passed**.
- Universe SHA-256 verified (`ae6c71323ce72b7e7357f23b20e834d72aa2fea46ec0051742d93d4efa0873a2`).
- Adjustment engine contract reviewed and verified.
- Incremental CLI, stale-parent protection, and crash recovery verified.
- Repository hygiene and raw/adjusted separation verified.

- **Reviewer:** Abhishek (recorded from PR #5 approval, `2026-12-30`; no fabricated signature)
- **Scope Approved:** Raw, unadjusted pipeline only — **not** full certified adjusted historical dataset.

## 3. Known Limitations & Blockers

- **Zero accepted corporate-action receipts:** `corporate_action_coverage = "unknown"`.
- **Zero certified adjusted rows:** `certified_adjusted_rows = 0`.
- **Research readiness remains `not_ready`** until verified corporate-action receipts are integrated and approved.
- **Quarantined securities:** `AFFLE`, `NAVA`, and `VBL` remain excluded from validated raw price exports pending primary-source cross-ISIN closure.
- **`ATGL` strict PIT restrictions:** `8` pre-rename `ADANIGAS` sessions resolved (`2021-01-01..2021-01-12`); `1,054` post-rename sessions remain blocked under strict PIT.
- **Survivorship bias:** Universe selection is fixed at the configured constituent snapshot and is not dynamically rebalanced.
- **Independent historical archive-to-Parquet cross-check not performed** by the reviewer (automated stdlib `zipfile`+`csv` reconciliation verified `125,912/125,912` rows locally).
- **Mutation note (`incremental.py`):** `I05` (`if not val.ok:`) and `I06` (`if not norm.ok:`) are retained defense-in-depth guards around the same invalid-ZIP validation path (`normalize_archive_bytes()` invokes `validate_archive()` internally).

## 4. Key Setup & Verification Commands

```bash
# Install dev/test dependencies
python -m pip install -r requirements-dev.txt

# Verify active published raw dataset
python -B -m research.data_pipeline.incremental verify --dataset-dir research/data/processed

# Full offline incremental CLI workflow
python -B -m research.data_pipeline.incremental plan     --request <request.json>
python -B -m research.data_pipeline.incremental validate --request <request.json>
python -B -m research.data_pipeline.incremental dry-run  --request <request.json>
python -B -m research.data_pipeline.incremental apply    --request <request.json>
python -B -m research.data_pipeline.incremental status   --dataset-dir <dataset_dir>
python -B -m research.data_pipeline.incremental resume   --dataset-dir <dataset_dir>
```
