# Incremental Daily Market Data Update Pipeline Design

## 1. Purpose and Scope

`research/data_pipeline/incremental.py` implements the Phase 1C.7 offline incremental daily market data update pipeline. It reuses every validated upstream component without duplicating logic:

- **Archive security & schema:** `bhavcopy.validate_archive()`
- **Exact-Decimal parsing:** `normalization.normalize_archive_bytes()`
- **Temporal & strict PIT identity:** `identity.IdentityRegistry`
- **Causal quality diagnostics:** `quality.validate_ohlcv_record()`, `quality.CausalAnomalyTracker`, `quality.classify_cell_readiness()`
- **Atomic storage & publication:** `storage.publish_dataset_generation()`, `storage.verify_published_generation()`
- **Contract 1 CSV export:** `export.export_contract1_csv()`

No automated network acquisition is performed. No synthetic data touches production directories. No historical raw archives or approved configurations (`universe.csv`, `nse_calendar_2021_2025.json`, `identity_mappings_2021_2025.json`) are modified.

## 2. Separation of Phases

1. **Planning (`plan_update`):** Verifies the active generation pointer, classifies requested dates via `CalendarExtension`, computes a deterministic collision-safe `generation_id` (`inc-<12-hex>`), and writes nothing.
2. **Validation & Intake (`LocalDelivery`):** Verifies `authorization_ref`, `delivery_provenance`, SHA-256 checksum, ZIP security/schema, and exact-Decimal normalization before touching any merged state.
3. **Incremental Merge:** Loads the active generation's compact Parquet files (`raw_archives_read` equals only newly delivered archives — **zero** historical raw ZIP reads). Handles new rows, exact idempotent duplicates (`NO_OP_DUPLICATE`), out-of-order arrivals, and explicit conflict rejection (`REJECTED_CONFLICT`).
4. **Quality & Readiness:** Evaluates both `retrospective` and `strict_pit` policies independently. Runs `CausalAnomalyTracker` in chronological order over merged rows so incremental findings match an equivalent full rebuild identically.
5. **Atomic Publication:** Publishes all 7 artifacts inside an immutable generation directory under `research/data/processed/generations/<id>/`, protected by an OS-managed cross-process lock, and atomically swaps `current.json`.

## 3. Controlled Calendar & Identity Extensions

- **`CalendarExtension`:** Supports `verified_trading`, `special_session`, `exchange_holiday`, `exceptional_closure`, and `unknown` entries with explicit `evidence` references and `version`. Any date outside the approved 2021–2025 calendar without an explicit evidenced extension entry **fails closed** (`REJECTED_CALENDAR`).
- **Identity:** Never extends mapping validity intervals automatically or infers continuity from ticker similarity. Quarantined tickers (`AFFLE`, `NAVA`, `VBL`), non-`EQ` series, unknown ISINs, and PIT-unavailable mappings are excluded from validated raw price outputs and preserved in readiness tables.

## 4. Cross-Process OS Locking & Crash Recovery

`storage._publication_lock()` uses OS-managed locks proven in `bhavcopy.py`:
- **Windows:** `msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)` (automatically released by the kernel on process crash or `kill()`).
- **POSIX:** `fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)` (automatically released by the kernel on process exit/kill).

Abandoned `.staging-*` directories left by hard crashes never become active and are cleaned safely by `recover_staging_directories()` / CLI `resume`. Active writers' locks are never deleted.

## 5. Corporate-Action & Readiness Safeguards

All outputs remain **RAW unadjusted only**:
- `corporate_action_coverage = "unknown"`
- `certified_adjusted_rows = 0`
- `research_readiness = "not_ready"`
- No canonical `data/prices.csv` is emitted.

## 6. Deterministic Audit & Reproducibility

Every published generation records `parent_generation`, `generation_id`, `calendar_extension_version`, `input_deliveries` (filename, format, SHA-256, provenance, authorization ref), row/duplicate/exclusion/finding counts, and a timestamp-free `content_digest` SHA-256.
