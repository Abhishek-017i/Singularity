# Canonical Parquet Storage and Contract 1 Export Design

## 1. Purpose and Scope

This document defines the Phase 1C.6 / 1C.6.1 canonical storage, atomic publication, and raw Contract 1 CSV export layer:

- `research/data_pipeline/storage.py`: explicit Arrow schemas, strict validation, deterministic Parquet writers/readers, and atomic generation-based dataset publication.
- `research/data_pipeline/export.py`: deterministic Contract 1 7-column raw CSV exporter.

> **Important:** All exports produced by this layer are **RAW, unadjusted historical prices only**. Because `research/data/raw/corporate_actions/manifest.json` contains zero accepted historical corporate-action receipts (`corporate_action_coverage = "unknown"`), this layer rejects unverified `corporate_action_coverage` or `research_readiness` flags, never publishes a canonical `data/prices.csv`, and marks every row `research_readiness = "not_ready"`.

## 2. Dependency Policy

- `requirements.txt` declares `pyarrow>=14.0.0` (a **minimum version constraint**, not an exact pin).
- The local verification environment runs Python 3.14.4 with `pyarrow==27.0.0` (whose package metadata specifies `Requires-Python: >=3.11`).
- CI on Python 3.10 resolves a Python 3.10-compatible `pyarrow` wheel matching `>=14.0.0`; actual Python 3.10 runtime verification remains pending CI.
- No unrelated packages were downgraded or modified.

## 3. Dataset Organization & Atomic Publication Protocol

Generated datasets live under gitignored `research/data/processed/`:

```text
research/data/processed/
├── current.json                           # Atomic active-generation pointer
└── generations/
    └── v1-2021-2025-raw/                  # Immutable published generation
        ├── manifest.json                  # SHA-256 + byte-size inventory of all artifacts
        ├── raw/
        │   ├── prices_retrospective_raw.parquet
        │   ├── prices_retrospective_raw.csv
        │   ├── prices_strict_pit_raw.parquet
        │   └── prices_strict_pit_raw.csv
        └── audit/
            ├── readiness_retrospective.parquet
            ├── readiness_strict_pit.parquet
            └── quality_findings.parquet
```

`publish_dataset_generation()` guarantees dataset-level atomicity:

1. Rejects unsafe `generation_id` and relative artifact paths (no traversal, absolute paths, or leading `.`).
2. Acquires exclusive `.publish.lock` (`O_CREAT | O_EXCL`) to prevent concurrent publication corruption.
3. Writes and SHA-256-checksums every artifact inside a private staging directory (`generations/.staging-<id>-<uuid>/`).
4. Writes `manifest.json` atomically inside staging.
5. Promotes staging to `generations/<id>` via `os.replace()`. Identical republication is idempotent; conflicting republication raises `FileExistsError`.
6. Swaps `current.json` atomically via temp file + `os.replace()`. On any failure, staging is deleted and the previous active generation remains untouched.
7. `verify_published_generation()` validates `current.json`, manifest SHA-256, and every declared artifact's existence, byte size, and SHA-256 checksum.

This design supports future incremental updates cleanly: each update writes a new immutable generation (`v2-...`) referencing verified inputs and atomically swaps `current.json`.

## 4. Explicit Arrow Schemas (v1)

### `RAW_PRICES_ARROW_SCHEMA`
`trading_date` (`date32`), `security_id`, `universe_ticker`, `historical_symbol`, `historical_isin`, `series` (`string`), `open`/`high`/`low`/`close` (`decimal128(18, 4)` non-null), `volume` (`int64` non-negative), `previous_close` (`decimal128(18, 4)` nullable), `source_archive`, `source_archive_sha256` (`string`), `source_row_number` (`int64`), `identity_policy`, `identity_status`, `quality_status`, `corporate_action_coverage`, `adjustment_eligibility`, `research_readiness` (`string`).

### `READINESS_ARROW_SCHEMA`
Preserves all `74,400` stock-session cells per policy and all five separate quality dimensions: `trading_date`, `security_id`, `universe_ticker`, `identity_policy`, `cell_state`, `raw_valid` (`bool`), `identity_status`, `corporate_action_coverage`, `adjustment_eligibility`, `research_readiness`, plus nullable provenance fields (`historical_symbol`, `historical_isin`, `source_archive`, `source_row_number`).

### `QUALITY_FINDING_ARROW_SCHEMA`
Preserves policy-scoped findings separately (`retrospective` vs. `strict_pit` — never fabricated from retrospective results): `finding_id`, `identity_policy`, `code`, `severity`, `disposition`, nullable `security_id`/`universe_ticker`/`historical_symbol`/`historical_isin`, `trading_date` (`date32`), `field`, `observed_value`, `expected_constraint`, `provenance`, `explanation`.

## 5. Contract 1 Raw CSV Format

- Exact header: `date,ticker,open,high,low,close,volume`
- UTF-8 encoding, LF line endings (`\n`) only
- ISO `YYYY-MM-DD` dates, plain-decimal formatting via `format(val, "f")` (no scientific notation, no silent rounding), exact integer volume
- Sorted deterministically by `(trading_date, universe_ticker, security_id)`
- Rejects duplicate `(trading_date, universe_ticker)` keys, quarantined identities (`AFFLE`, `NAVA`, `VBL`), and unverified readiness/coverage flags.

## 6. Remaining Limitations

- Zero accepted historical corporate-action receipts (`corporate_action_coverage = "unknown"`).
- `certified_adjusted_rows = 0`; `research_readiness = "not_ready"`.
- Quarantined securities (`AFFLE`, `NAVA`, `VBL`) remain excluded from validated raw price exports.
- Actual Python 3.10 runtime verification remains pending CI.
