# Five-Year Historical NSE Normalization Report (Phase 1C.3.4)

## 1. Scope

- Window: `2021-01-01` through `2025-12-31` inclusive (`1,240` expected trading sessions)
- Mode: **strictly offline** (`socket.create_connection` blocked); zero downloads, zero raw archive modifications, zero identity remapping, zero corporate-action adjustments, zero universe filtering, zero Parquet/Contract 1 CSV export
- Runner: `research/tests/historical_normalization_runner.py`
- Machine-readable audit artifact (gitignored): `research/data/raw/audit/historical_normalization_audit_2021_2025.json` (`572,140` bytes)
  - Stored under `research/data/raw/audit/` because root `.gitignore` ignores `research/data/raw/` and does not ignore `research/data/processed/`.
- Deterministic content digest (SHA-256 of canonical JSON excluding timings):
  - **`792fc5a8685d90706606ac64eed5e16f068347768ffbf81501d9f3dc15963db8`**

## 2. Per-Year Normalization Reconciliation

| Year | Archives | Legacy | UDiFF | Source Rows | Accepted | Rejected | Excluded (`non_eq_series`) | OK |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| 2021 | 248 | 248 | 0 | 515,118 | 389,770 | 0 | 125,348 | True |
| 2022 | 248 | 248 | 0 | 557,031 | 438,894 | 0 | 118,137 | True |
| 2023 | 246 | 246 | 0 | 605,228 | 446,991 | 0 | 158,237 | True |
| 2024 | 249 | 128 | 121 | 693,138 | 467,396 | 0 | 225,742 | True |
| 2025 | 249 | 0 | 249 | 763,792 | 531,765 | 0 | 232,027 | True |
| **Total** | **1,240** | **870** | **370** | **3,134,307** | **2,274,816** | **0** | **859,491** | **True** |

- Row accounting check: `2,274,816 + 0 + 859,491 = 3,134,307` (exact match globally and per archive).
- Transition boundary verified: `2024-07-05` (`legacy`), `2024-07-08` (`udiff`).
- Revised Bakri Id session verified: `2023-06-28` included (`legacy`), `2023-06-29` excluded from expected sessions.
- The three historical `HTTP 404` manifest records (`2023-06-29`, `2024-01-22`, `2024-11-20`) were not processed as trading archives.

## 3. Issue Distribution and Anomalies

- Global issue totals: `{"non_eq_series": 859,491}`
- Rejected rows: **`0`**
- Fatal archive errors: **`0`**
- Unexpected anomalies: **`0`**
- Duplicate / conflicting duplicate records: **`0`**

## 4. Historical Identity Observations (Descriptive Only)

| Metric | Value |
|---|---:|
| Distinct historical symbols (accepted EQ) | 2,903 |
| Distinct ISINs (accepted EQ) | 2,968 |
| Distinct `(symbol, isin)` pairs | 3,194 |
| Symbols associated with multiple ISINs | 278 |
| ISINs associated with multiple symbols | 220 |
| First observed trading date | `2021-01-01` |
| Last observed trading date | `2025-12-31` |
| Observed UDiFF `FinInstrmTp` values (accepted) | `{"STK": 762,716}` |

These are raw descriptive observations only; no historical identity resolution or corporate-action continuity inference has been performed.

## 5. Financial Summary Statistics (Exact Decimal / Integer)

| Metric | Value |
|---|---:|
| Minimum accepted price | `0.2` |
| Maximum accepted price | `163600.00` |
| Minimum accepted volume | `1` |
| Maximum accepted volume | `8,453,266,674` |
| Zero-volume accepted records | `0` |
| Zero-price accepted records | `0` |
| Price fractional scale `0` (OHLC values) | `1,174,575` |
| Price fractional scale `1` (OHLC values) | `2,362,836` |
| Price fractional scale `2` (OHLC values) | `5,561,853` |
| Largest source archive | `2025-12-29` (`3,299` rows) |
| Largest accepted archive | `2025-12-31` (`2,381` rows) |

## 6. Independent Source Verification & Repeatability

- **Independent raw-CSV spot checks**: `1,240` records (1 deterministically selected record per archive across all 5 years and both formats) compared directly against raw CSV fields using stdlib `csv.DictReader` / `Decimal` / `int`: **`0` discrepancies**.
- **Two complete independent runs**:
  - Pass 1: `792fc5a8685d90706606ac64eed5e16f068347768ffbf81501d9f3dc15963db8` (`671.20s`, `4,669.7 rows/s`, peak `8.72 MiB`)
  - Pass 2: `792fc5a8685d90706606ac64eed5e16f068347768ffbf81501d9f3dc15963db8` (`649.73s`, `4,824.0 rows/s`, peak `8.72 MiB`)
  - Result: **bit-for-bit identical deterministic content digest**.

## 7. Memory Checkpoints (`tracemalloc`, Pass 2)

| Archive # | Date | Retained (MiB) | Peak (MiB) |
|---:|---|---:|---:|
| 1 | `2021-01-01` | 1.12 | 3.65 |
| 200 | `2021-10-22` | 1.51 | 4.43 |
| 400 | `2022-08-11` | 1.80 | 4.92 |
| 600 | `2023-06-05` | 2.07 | 5.32 |
| 800 | `2024-03-21` | 2.37 | 5.67 |
| 1,000 | `2025-01-13` | 2.70 | 7.73 |
| 1,200 | `2025-11-03` | 3.11 | 8.55 |
| 1,240 | `2025-12-31` | 3.18 | 8.72 |

The modest retained-memory increase (`1.12` -> `3.18 MiB` across 1,240 archives) reflects only the audit runner's own summary metadata (`per_archive` list + `sym_to_isins` / `isin_to_syms` sets), not accumulation of normalized `NormalizedRecord` payloads.

## 8. Integrity Hashes

| File | SHA-256 |
|---|---|
| `research/data_pipeline/normalization.py` | `0223cde646b4d408c92a3839f2330777cf15797eaf4ab292c04f47aa631b548b` |
| `research/data_pipeline/bhavcopy.py` | `75f77c9ce740733fc0cca590d5bdcd2dd0847dd48e040a4ae3982a7a5e93ce4d` |
| `research/data_pipeline/trading_calendar.py` | `d9eba63157db2bfbd713868e9133407e52f0de3038ede897fff545449bef8d0a` |
| `research/config/nse_calendar_2021_2025.json` | `045367a2d6d906ab52d572bf8e3612a942f9ab623b2b6199ca2445b5c3a9f82d` |
| `research/config/universe.csv` | `ae6c71323ce72b7e7357f23b20e834d72aa2fea46ec0051742d93d4efa0873a2` |
| `research/data/raw/bhavcopy/manifest.json` | `505a2f76aaf52a4ca12cf26d30736ab33a11dacb271b22d9834a0deee13eccf6` |
| `exchange/README.md` | `b0b6500319975606c67c242cee9cad84a404991f96f69b4b33fb660ea8ca73ba` |

## 9. Reproduction Command

```powershell
.venv\Scripts\python.exe -B research/tests/historical_normalization_runner.py --repeat
```

## 10. Future Storage Requirements & Remaining Limitations

- **Volume storage**: Maximum observed accepted volume is `8,453,266,674` (`> 2,147,483,647`), so future storage schemas **must** use at least signed 64-bit integers (`int64`).
- **Price precision**: All accepted OHLC prices fit within fractional scales `0`–`2` (`0.2` to `163600.00`), representable without rounding as exact `Decimal` (or fixed-scale decimal) in future Parquet/CSV schemas.
- **Audit artifact note**: `research/data/raw/audit/historical_normalization_audit_2021_2025.json` is a generated audit artifact, not an original NSE source file.
- **Limitations** (passing normalization does not establish complete backtesting data correctness):
  - Actual Python 3.10 runtime verification pending CI (local environment is Python 3.14.4).
  - POSIX `fcntl.flock` writer-lock path not yet runtime-tested on Linux/macOS.
  - Remaining historical calendar circular evidence gaps.
  - Independent teammate validation pending.
  - Historical identity mapping (`278` symbols with multiple ISINs, `220` ISINs with multiple symbols) not completed.
  - Corporate-action adjustments (splits/bonuses/dividends) not completed.
  - Final 60-stock universe filtering, Parquet storage, and Contract 1 `prices.csv` export not generated.
