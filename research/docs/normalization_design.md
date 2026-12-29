# Phase 1C.3.1 | NSE BhavCopy Normalization Design

Offline, streaming normalization engine under `research/data_pipeline/normalization.py` converting validated legacy (`< 2024-07-08`) and UDiFF (`>= 2024-07-08`) raw BhavCopy ZIP archives into exact-`Decimal`, deterministic canonical records.

## Source Schema Findings (Empirically Observed)

- **Legacy (`2021-01-04`, `2022-06-15`, `2023-06-28`, `2024-07-05`):** 14 columns (trailing empty `""` column from trailing comma), no UTF-8 BOM, 0 OHLC violations, 0 zero-volume/price rows, 0 blank ISINs, 0 duplicate `(SYMBOL, SERIES, ISIN)` keys.
- **UDiFF (`2024-07-08`, `2025-02-01`, `2025-12-31`):** 34 columns, no UTF-8 BOM, `FinInstrmTp = "STK"` for all observed rows, 0 OHLC violations, 0 zero-volume/price rows, 0 blank ISINs, 0 duplicate `(TckrSymb, SctySrs, ISIN)` keys.
- **Non-EQ series (`BE`, `SM`, `BZ`, `ST`, `GB`, `GS`, `N*`, …):** ~25–30% of rows; explicitly accounted as `excluded_rows`.

## Canonical Internal Schema (`CANONICAL_SCHEMA_VERSION = 1`)

| Field | Type | Nullable | Notes |
| --- | --- | --- | --- |
| `date` | `datetime.date` | No | Parsed locale-independently (`TIMESTAMP` / `TradDt`) |
| `historical_symbol` | `str` | No | Preserved verbatim (no remapping in this phase) |
| `series` | `str` | No | `EQ` for accepted records |
| `isin` | `str` | No | Regex `^[A-Z]{2}[A-Z0-9]{9}[0-9]$` |
| `open`, `high`, `low`, `close` | `Decimal` | No | Exact decimal parse, non-negative, finite, `<= 1e15`, no rounding |
| `volume` | `int` | No | Non-negative ASCII integer, `<= 1e15` |
| `previous_close` | `Decimal` | Yes | `PREVCLOSE` / `PrvsClsgPric` |
| `source_format` | `str` | No | `"legacy"` or `"udiff"` |
| `source_archive` | `str` | No | Relative archive path |
| `source_archive_sha256` | `str` | No | Verified against `manifest.json` |
| `source_row_number` | `int` | No | 1-indexed CSV line number (header = line 1) |
| `instrument_id`, `instrument_type` | `str` | Yes | UDiFF `FinInstrmId`, `FinInstrmTp` |
| `traded_value` | `Decimal` | Yes | `TOTTRDVAL` / `TtlTrfVal` |
| `total_trades` | `int` | Yes | `TOTALTRADES` / `TtlNbOfTxsExctd` |

## Issue Taxonomy & Row Accounting

- Categories: `fatal_archive`, `row_error`, `ineligible_instrument`, `unusual_valid`, `info`.
- Strict mutually exclusive invariant per archive: `source_rows == accepted_rows + rejected_rows + excluded_rows`.
- Logical duplicate key: `(date, historical_symbol, series, isin)` — exact duplicates rejected as `duplicate_record`, differing OHLCV rejected as `conflicting_duplicate`.
- Zero-volume / zero-price valid `EQ` rows are retained and flagged `unusual_valid` (`zero_volume` / `zero_price`).

## Real-Data Smoke Tests (6 Archives, Offline)

| Date | Format | Source Rows | Accepted | Rejected | Excluded | Series Count | Elapsed |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `2021-01-04` | legacy | 2,074 | 1,494 | 0 | 580 | 68 | `0.601s` |
| `2023-06-28` | legacy | 2,425 | 1,777 | 0 | 648 | 70 | `1.121s` |
| `2024-07-05` | legacy | 2,775 | 1,906 | 0 | 869 | 65 | `0.662s` |
| `2024-07-08` | udiff | 2,815 | 1,909 | 0 | 906 | 68 | `1.549s` |
| `2025-02-01` | udiff | 2,866 | 2,007 | 0 | 859 | 61 | `0.668s` |
| `2025-12-31` | udiff | 3,256 | 2,381 | 0 | 875 | 52 | `0.612s` |

- Traced memory across all 6 archives: `current=3,586.4 KiB`, `peak=8,025.6 KiB`.

## CLI Usage

```powershell
python -B -m research.data_pipeline.normalization --dates 2021-01-04 2024-07-05 2024-07-08 2025-12-31
python -B -m research.data_pipeline.normalization --start 2024-07-01 --end 2024-07-15
```

## Limitations

- Initial unit coverage is `77%` (`269 Stmts, 54 Miss, 72 Branch, 12 BrPart`); advanced adversarial/mutation/coverage closure belongs to Phase 1C.3.2.
- Full 1,240-archive normalization, historical identity remapping, corporate-action adjustments, Parquet storage, and Contract 1 `prices.csv` export are intentionally deferred to later phases.
