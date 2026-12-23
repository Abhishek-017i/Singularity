# Singularity

## Historical NSE data pipeline — Phase 1.5

The stock universe pipeline constructs a reproducible **development universe** of 60 NSE EQ-series securities for the hackathon. It uses 20 securities from each market-cap segment. No price or return data enters the selection algorithm.

### Constituent inputs

The local CSVs in `research/config` contain NSE index constituent lists with company name, industry, symbol, series and ISIN code.

| File | Index | Raw securities | EQ securities |
|---|---|---:|---:|
| `ind_nifty100list.csv` | Nifty 100 (large-cap) | 100 | 100 |
| `ind_niftymidcap150list.csv` | Nifty Midcap 150 | 150 | 149 |
| `ind_niftysmallcap250list.csv` | Nifty Smallcap 250 | 250 | 247 |
| `ind_nifty500list.csv` | Nifty 500 (reference universe) | 500 | 496 |

These are the supplied constituent files. Their original download URL, effective membership date and publication date are unverified. Local modification timestamps are insufficient to establish an as-of date. The files have no embedded snapshot-date field.

### Selection and export

1. Resolve input paths relative to `research/data_pipeline/universe.py`, load textual fields and validate required columns, empty data, missing or blank values, CSV errors and duplicate symbols and ISINs.
2. Retain securities with series exactly `EQ`.
3. Process the large-cap, mid-cap and small-cap segments in that order. Sort candidates by symbol, ISIN and industry to establish a stable ordering.
4. Use a local Python random generator with seed `42` by default. Shuffle the sorted industry list and the candidates within each industry, then select one candidate per industry in successive rounds until each segment contains 20 securities. Skip symbols and ISINs already selected in any segment and raise an error if a segment cannot supply enough unique candidates.
5. Validate all selected records, enforce the three segment quotas and global identifier uniqueness, then sort by segment and ticker for export. Write UTF-8 CSV with LF line endings and no index using a temporary file in the destination directory and atomic replacement.

The output is [`research/config/universe.csv`](research/config/universe.csv). Its six columns, in order, are listed below.

| Column | Definition |
|---|---|
| `ticker` | Original NSE symbol |
| `yahoo_ticker` | NSE symbol with `.NS` appended |
| `company_name` | Original constituent company name |
| `industry` | Original constituent industry |
| `market_cap_group` | `large_cap`, `mid_cap` or `small_cap` |
| `isin` | Original ISIN code |

### Reproduce and test

From the repository root in PowerShell, use the project virtual environment with Python and pandas installed. The audit ran with Python 3.14.4, pandas 3.1.2 and pytest 9.2.0.

```powershell
.\.venv\Scripts\python.exe research/data_pipeline/universe.py --seed 42
.\.venv\Scripts\python.exe -m pytest -q
Get-FileHash research/config/universe.csv -Algorithm SHA256
```

Use `--output` to export to another path whose parent directory exists. For example, to compare a second export without replacing the canonical file:

```powershell
.\.venv\Scripts\python.exe research/data_pipeline/universe.py --seed 42 --output "$env:TEMP\singularity-universe.csv"
Get-FileHash "$env:TEMP\singularity-universe.csv" -Algorithm SHA256
```

Keep the four constituent files and the generated universe under `research/config`. Store downloaded historical market data under `research/data/raw` and generated datasets under `research/data/processed`. Git ignores these data directories' contents, common credential files, virtual environments and caches, while retaining the directory placeholders. Never place credentials in tracked files; the ignore rules cover conventional file names.

### Phase 1.5.5 validation record — 23 December 2026

The audit used the local source files, an independent standard-library CSV implementation of the selection algorithm, and the automated test suite. This is automated verification performed during development; no teammate approval or human verification is recorded.

| Check | Actual result |
|---|---|
| Raw constituent reconciliation | All 500 records match across the three constituent groups and the Nifty 500, including all five source fields. Both symbols and ISINs are unique across groups. |
| EQ constituent reconciliation | All 496 EQ records match exactly. |
| Export integrity | 60 rows, 20 per segment, 60 unique tickers, 60 unique ISINs, no missing or blank fields. All six exported fields reconcile with their segment and the Nifty 500 records. |
| Industry coverage | Large-cap 17/17, mid-cap 19/19, small-cap 19/19; 20 distinct industries overall. |
| Reproducibility | Independent CSV-based seed-42 selection and pipeline export produced identical bytes. Ten shuffled-input runs also matched. |
| Source preservation | All four SHA-256 hashes match the earlier Phase 1.5.1 baseline. |
| Test suite | 41 tests and 53 subtests passed. |
| Export file | 4,873 bytes, SHA-256 `ae6c71323ce72b7e7357f23b20e834d72aa2fea46ec0051742d93d4efa0873a2`. |

Source SHA-256 checksums:

| File | SHA-256 |
|---|---|
| `ind_nifty100list.csv` | `0a53ad14c15e9ec258dc72117a8c0699546ec25f2d283c47d53412e2de8a06fc` |
| `ind_niftymidcap150list.csv` | `c99b7ef386cd421c5816c0d3e7517c69ce29f8f27a204deff55a7e0a99c909ee` |
| `ind_niftysmallcap250list.csv` | `4550eefca1414766b2c6cc393dd6f143bc6a73d8b082c90218a3759bdf79f13f` |
| `ind_nifty500list.csv` | `f010a10a22caf7cf7fbf7c61fa75a50976b568e0f5cea1bb485744aa1d818c23` |

The audit corrected two parser edge cases: leading zeros in numeric-only symbols are preserved, and rows that would otherwise be silently shifted into an implicit pandas index are rejected.

### Known limitations and Phase 1.6 readiness

- **Survivorship bias.** Using current index constituents for earlier backtests excludes companies that left the indexes or became delisted, and includes companies that joined later. Results can overstate the performance achievable with information available at the historical decision date.
- **Historical listing availability.** Some selected companies may have listed after the beginning of a historical backtest window. Price availability must be checked per security and date. Missing pre-listing observations must be respected.
- **Ticker and identifier changes.** Current NSE symbols and mechanically generated Yahoo Finance tickers may differ from historical symbols. Mergers, demergers, renamings, delistings and ISIN changes require dated identifier mappings. Provider coverage and historical ticker aliases have yet to be verified.
- **Point-in-time research universe.** Historical research requires dated index membership, effective listing and delisting dates, historical identifier mappings and contemporaneous classifications. The supplied snapshot has an unverified effective date and is suitable for development and pipeline testing.
- **Selection scope.** Industry round-robin balances representation. Market weights and portfolio risk are outside the selection criteria. Overlapping future constituent lists can exhaust a later segment because earlier segments receive selection priority. Reconciliation and selection tests should be rerun whenever the input snapshot changes.

Phase 1.5 is ready for Phase 1.6 development and historical-data acquisition using the development universe. Point-in-time backtesting and historical coverage verification remain separate research requirements.
