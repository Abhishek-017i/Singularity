# Corporate-Action Software Checkpoint (Phase 1C.4.10)

## 1. Status Separation (Software vs. Historical Data)

| Layer | Status | Scope |
|---|---|---|
| Software implementation (`corporate_action_sources.py`, `corporate_actions.py`, `adjustments.py`) | **COMPLETE** | Committed at this checkpoint |
| Synthetic & differential verification (`251` tests, `112,000` oracle comparisons, `59/60` mutants, `74,400` cells/mode) | **COMPLETE** | Offline synthetic domain only |
| Historical corporate-action evidence acquisition | **INCOMPLETE** | **0 accepted historical receipts** in `research/data/raw/corporate_actions/manifest.json` |
| Production historical adjusted dataset (`prices.parquet` / Contract 1 `prices.csv`) | **INCOMPLETE** | Must **not** be generated from an empty corporate-action inventory |

## 2. Completed Software Components

1. **Offline intake** (`research/data_pipeline/corporate_action_sources.py`, `requirements-pdf.txt`):
   - Immutable content-addressed receipt store under gitignored `research/data/raw/corporate_actions/`.
   - Refuses synthetic/fixture-labelled deliveries into the production store.
   - Optional PDF reader pins isolated in `requirements-pdf.txt` (`pypdf==7.3.1`, `typing_extensions==4.16.0; python_version < "3.11"`).
2. **Parser & temporal reconciliation** (`research/data_pipeline/corporate_actions.py`):
   - Exact CSV/JSON corporate-action notice parsing, alias collision guards, cancellation/supersession/postponement lineage, strict PIT visibility filtering.
   - Blank/dash alias placeholders ignored before collision checks (defect fixed in Phase 1C.4.9).
3. **Exact adjustment engine** (`research/data_pipeline/adjustments.py`):
   - Exact rational arithmetic (no silent float rounding), 512-bit safety cap, raw-object retention, strict PIT vs. retrospective policy separation.
   - Complete-inventory no-action attestation restricted to explicitly labelled `fixture:` / `synthetic:` proof namespaces — no authorized historical certification path exists yet.

## 3. Verification Evidence Summary

- **Focused corporate-action suite**: `251` passed (`37` intake, `112` parser, `55` engine, `47` integration).
- **Independent differential oracle** (`research/tests/support/reference_adjustments.py`): `112,000` comparisons (`56,000` retrospective + `56,000` strict PIT), **`0` discrepancies**.
- **Mutation campaign** (`research/tests/corporate_action_mutations.py`): **`59 / 60 KILLED` (`98.33%`)**, `0` invalid, `0` timeouts, `0` infrastructure errors.
  - **Survivor `S07`**: skips an early redundant orphan-byte comparison; a second independent digest check still rejects any corrupt unreferenced blob before committing a receipt. Retained as documented survivor without altering working production logic.
- **Coverage (`coverage --branch`)**:
  - `corporate_actions.py`: `100%` statements (`467/467`), `100%` branches (`242/242`).
  - `adjustments.py`: `100%` statements (`364/364`), `100%` branches (`140/140`).
  - `corporate_action_sources.py`: `82.09%` combined (`273/323` statements, `135/174` branches, `21` partial — optional PDF path, CLI dispatch, rare I/O/schema error edges).
  - Combined: `95.67%` statements (`1,104/1,154`), `92.99%` branches (`517/556`).
- **Full-scale synthetic verification**: `74,400` cells per mode (retrospective and strict PIT), deterministic across forward/reverse event ordering.
- **Python 3.10 AST compatibility**: passed on all `10` corporate-action Python files. Actual Python 3.10 **runtime** execution remains pending CI (no Python 3.10 interpreter installed locally).

## 4. Known Limitations & Historical Blockers

- **Zero accepted historical corporate-action receipts** exist locally.
- Four pending historical items remain unaccepted in `research/data/raw/corporate_actions/pending.json`.
- Real-world free-form exchange notice wordings beyond the verified direct-root version grammar require human review.
- Independent reviewer validation and actual Python 3.10 CI runtime remain pending.

## 5. Authorized Historical Delivery & Resume Procedure

Before running production historical adjustment:

1. Deliver authorized primary-source corporate-action files covering all `60` securities across `2021-01-01` through `2025-12-31` (including splits, bonuses, rights, mergers, demergers, and cancellations/revisions).
2. Ingest each delivery into `research/data/raw/corporate_actions/` via `corporate_action_sources.py` and verify SHA-256 receipts.
3. Independently review the parsed action inventory against official exchange notices and resolve every quarantined, ambiguous, or compound notice.
4. Certify complete inventory coverage per security and interval using non-fixture provenance.
5. Execute `adjustments.py` in both retrospective and strict PIT modes, audit resulting factors against known real-world splits (`VBL` 2:1 & 5:2, `AFFLE` 5:1, `NAVA` 2:1), and verify zero unintended gaps or look-ahead leakage.

## 6. Downstream Readiness for Phase 1C.5

Phase 1C.5 may validate existing raw BhavCopy and identity-resolved observations **without** claiming complete corporate-action coverage by preserving five separate status dimensions per record:

1. **Raw observation validity** (BhavCopy integrity + exact normalization).
2. **Historical identity validity** (temporal `IdentityRegistry` resolution + strict PIT check).
3. **Corporate-action coverage** (`unknown` until authorized historical inventory is delivered and certified).
4. **Adjustment eligibility** (blocked whenever identity is quarantined/unresolved or coverage is unknown).
5. **Research dataset readiness** (`not_ready` until all upstream gates pass).

Unknown corporate-action coverage must remain explicitly visible and must prevent certification of an adjusted research dataset.
