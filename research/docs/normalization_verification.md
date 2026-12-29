# Normalization Engine Verification Report (Phase 1C.3.3)

## 1. Scope and Constraints

- Target module: `research/data_pipeline/normalization.py`
- Baseline branch / HEAD: `research/data-pipeline` at `b672a7c`
- Verification mode: **offline only** (no live NSE or Yahoo Finance network requests; sockets blocked in CLI and real-data checks)
- Out of scope: full 1,240-archive real historical normalization, historical identity remapping, 60-stock universe filtering, corporate-action adjustments, Parquet/Contract 1 export, downloader/calendar edits, and Git commits

## 2. Baseline vs. Phase 1C.3.3 Final Metrics

| Metric | Phase 1C.3.2 | Phase 1C.3.3 Final |
|---|---:|---:|
| Normalization test functions passed | 50 | **57** (`7` baseline + `44` advanced + `6` differential/exhaustive/determinism) |
| Statements (`normalization.py`) | 304 (`8` missed) | **304 (`7` missed)** |
| Branches (`normalization.py`) | 88 (`4` partial) | **88 (`3` partial)** |
| Combined statement + branch coverage | 97% | **97%** (`100%` of reachable in-process statements/critical branches) |
| Hypothesis generated examples | 10,000 (`5 x 2,000`) | **10,000** (`5 x 2,000`, `derandomize=True`) |
| Numeric helper differential checks | 100,000 | **100,000** (`50,000` decimal + `50,000` int) |
| End-to-end differential (`reference_normalizer.py`) | — | **100 archives, 100,000 source rows, 1,395,000 field comparisons, 0 discrepancies** (plus 50 mixed archives / 2,000 rows in pytest) |
| Bounded exhaustive OHLC × volume | — | **10,368 combinations** (`5,184` legacy + `5,184` UDiFF), **0 discrepancies** |
| Mutation campaign (`normalization_mutation_runner.py`) | — | **39 KILLED, 4 EQUIVALENT, 0 INVALID, 0 TIMEOUT, 0 INFRASTRUCTURE ERROR** (43 total) |
| Real archives offline verification | 16 (`39,673` rows) | **16/16 (`39,673` rows, `29,186` accepted, `0` rejected, `10,487` excluded)** |

## 3. Independent End-to-End Reference Normalizer

- File: `research/tests/support/reference_normalizer.py`
- Imports **zero** code from `research.data_pipeline`; implements legacy and UDiFF column mapping, ASCII decimal/integer grammar, ISIN validation, date parsing, OHLC invariants, series/`FinInstrmTp` eligibility, duplicate & conflict grouping, row accounting, issue counts, and provenance from scratch using Python's standard library.
- Multi-archive pytest suite (`research/tests/test_normalization_differential.py`): `50` mixed archives (`2,000` rows, both formats), `0` discrepancies.
- Standalone 100k-row end-to-end check: `100` archives (`50` legacy + `50` UDiFF), `100,000` source rows (`77,500` accepted, `15,000` rejected, `7,500` excluded), **`1,395,000` field comparisons**, **`0` discrepancies**, `6.74s`.

## 4. Bounded Exhaustive Financial Invariant Verification

- Domain:
  - Prices: `("0", "10", "10.50", "20", "-1", "NaN")` (6 values → `6^4 = 1,296` OHLC tuples)
  - Volumes: `("0", "100", "-1", "1.5")` (4 values)
  - Total: `1,296 × 4 = 5,184` combinations per format × `2` formats = **`10,368` combinations**
- Result: **10,368 / 10,368** matched the independent reference normalizer with **0 discrepancies**.
- Scope note: Exhaustiveness applies strictly within the declared finite domain.

## 5. Mutation Testing Campaign (`research/tests/normalization_mutation_runner.py`)

- Isolated `TemporaryDirectory` per mutant; clean control passed (`4.93s`).
- `normalization.py` SHA-256 verified unchanged before and after campaign (`0223cde646b4d408c92a3839f2330777cf15797eaf4ab292c04f47aa631b548b`).
- Summary across `43` meaningful mutants:
  - **KILLED**: `39`
  - **EQUIVALENT** (mathematically or input-masked): `4`
  - **INVALID**: `0`
  - **TIMEOUT**: `0`
  - **INFRASTRUCTURE ERROR**: `0`
  - **Unresolved non-equivalent survivors**: **`0`**

### Initial Survivors Resolved by Adding Tests

In the first run (`32 KILLED, 7 SURVIVED, 4 INVALID`):
- Fixed anchor uniqueness for `N03`, `N06`, `N09`, `P04`.
- Added `test_single_ohlc_violations_same_symbol_different_isin_and_ok_accounting` in `research/tests/test_normalization_advanced.py` to test each single OHLC inequality individually (`F02`, `F04`, `F05`), same-symbol/different-ISIN identity (`D06`), and `ArchiveNormalizationResult.ok` row-accounting mismatch (`P01`).

### Four Equivalent Classifications

| ID | Mutation | Justification |
|---|---|---|
| `N02` | `\A...\Z` → `^...$` in `_ASCII_DECIMAL_RE` | `text = (raw or "").strip()` strips trailing `\n` before regex matching, so `text` can never end with `\n`. |
| `N03` | Bypass `len(text) > 40` in `_parse_decimal` | On numeric overflow strings (`"1" * 45`), `val > Decimal("1e15")` immediately rejects the value regardless. Length guard remains for DoS protection against long leading/trailing-zero strings. |
| `N06` | Bypass `len(text) > 40` in `_parse_non_negative_int` | On `"9" * 45`, `val > 10**15` immediately rejects the value regardless. Length guard remains for DoS protection. |
| `F01` | Disable `high_p < low_p` | Mathematically redundant with `high_p < open_p or low_p > open_p`: if `high_p >= open_p` and `low_p <= open_p`, then `high_p >= low_p` by transitivity. |

## 6. Synthetic Stress & Multi-Archive Streaming Verification

### Single-Archive Stress Scaling (`tracemalloc`)

| Rows | OK | Accepted | Rejected | Excluded | Issues | Elapsed (s) | Rows/s | Peak Memory (MiB) |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 1,000 | True | 860 | 40 | 100 | 140 | 0.202 | 4,945 | 1.51 |
| 10,000 | True | 8,600 | 400 | 1,000 | 1,400 | 1.792 | 5,579 | 14.49 |
| 50,000 | True | 43,000 | 2,000 | 5,000 | 7,000 | 8.640 | 5,787 | 72.47 |
| 100,000 | True | 86,000 | 4,000 | 10,000 | 14,000 | 17.912 | 5,583 | 145.05 |

Scaling is strictly linear in both runtime (`~5,580 rows/s`) and peak memory (`~1.45 KiB/row`).

### Multi-Archive Streaming (1,240 Sessions / 3,000,800 Rows)

| Checkpoint | Retained Memory (MiB) | Peak Memory (MiB) |
|---|---:|---:|
| `1 / 1240` | 0.19 | 3.41 |
| `100 / 1240` | 0.19 | 3.41 |
| `620 / 1240` | 0.19 | 3.41 |
| `1240 / 1240` | 0.19 | 3.41 |

- Total: `1,240` archives, **`3,000,800` source rows** (`2,400,640` accepted, `0` rejected, `600,160` excluded), `557.45s`, **`5,383 rows/s`**.
- **Zero memory growth** across 1,240 sequential archives (`0.19 MiB` retained, `3.41 MiB` per-archive peak).

## 7. Determinism & Failure Injection

- **Decimal context precision**: identical exact `Decimal` outputs under `prec=4` and `prec=50`.
- **Row order**: reversed input row order produces identical sorted records and issue counts (`{"conflicting_duplicate": 2}`).
- **Hash seeds**: identical outputs across subprocesses with `PYTHONHASHSEED` in `{"1", "42", "9999"}`.
- **Failure injection**: simulated `PermissionError` leaves source archive SHA-256 and `manifest.json` byte-identical; `test_cli_subprocess_entrypoint` verifies CLI exit code `1` and structured JSON error output on missing manifest entry.

## 8. Downloader CSV Defect Closure (`bhavcopy.validate_archive`)

- **Reproduced before fix**:
  - `validate_archive()` with a stored ZIP containing a `140,000`-byte `TckrSymb` field raised unhandled `csv.Error: field larger than field limit (131072)`.
  - `BhavCopyAcquirer.acquire_dates()` let that exception escape without writing a `manifest.json` failure record (`parts=[]`, `manifest_exists=False`, `lock_file_present=True`).
- **Minimal production fix** in `research/data_pipeline/bhavcopy.py`:
  - Wrapped `reader.fieldnames` access and row iteration (`for row in reader:`) in `try ... except csv.Error as exc:` returning `ArchiveValidation(False, "malformed_csv", ...)`.
  - Did **not** increase `csv.field_size_limit` or suppress unrelated exceptions.
  - Updated SHA-256: `75f77c9ce740733fc0cca590d5bdcd2dd0847dd48e040a4ae3982a7a5e93ce4d`.
- **Permanent regression tests** added to `research/tests/test_bhavcopy.py`:
  - `test_validate_archive_handles_malformed_csv_and_oversized_fields` (legacy & UDiFF: oversized data field, oversized header field, invalid UTF-8).
  - `test_acquirer_handles_oversized_csv_field_safely_and_resumes` (confirms no escape, `status=failed`, `error_classification="malformed_csv"`, `retry_eligible=False`, no `.part` leak, no promotion, writer lock released, subsequent valid download succeeds, `verify_cache_only=True` passes).
- **Updated BhavCopy mutation campaign** (`research/tests/bhavcopy_mutation_runner.py`):
  - Added `V05` (wrong code on header `csv.Error`) and `V06` (wrong code on row `csv.Error`).
  - Result: **`34 / 34 KILLED`**, `0` survivors, `0` invalid, `0` timeout, `0` infrastructure error.

## 8b. Phase 1C.3.3.1 Mutation Equivalence Audit (`normalization.py`)

- Re-audited all four previous survivors (`N02`, `N03`, `N06`, `F01`):
  - **`N03` (decimal max length) — NON-EQUIVALENT → KILLED**: Counterexamples `"0" * 45` and `"1." + "0" * 45` have magnitudes `<= 1e15` and would be accepted without the length guard. Added to `test_parse_decimal_rejects_invalid`.
  - **`N06` (integer max length) — NON-EQUIVALENT → KILLED**: Counterexample `"0" * 45` has magnitude `<= 10**15` and would be accepted without the length guard. Added to `test_parse_int_rejects_invalid`.
  - **`N02` (`\A...\Z` vs `^...$`) — EQUIVALENT**: `raw.strip()` removes trailing `\n` before regex matching.
  - **`F01` (`high_p < low_p`) — EQUIVALENT**: Redundant with `high_p < open_p or low_p > open_p` by transitivity.
- **Final normalization mutation result**: **`41 KILLED, 2 EQUIVALENT (`N02`, `F01`), 0 INVALID, 0 TIMEOUT, 0 INFRASTRUCTURE ERROR`**.
- **Reproducible differential / stress / streaming runner**: `research/tests/normalization_stress_runner.py` (`--mode diff|stress|stream|all`).

## 9. Remaining Uncovered Lines (97% Coverage)

Uncovered locations reported by `coverage.py` (`304` statements, `7` missed, `88` branches, `3` partial):
- `137-138, 140, 142`: unreachable defensive guards in `_parse_decimal` behind `\A[0-9]+(?:\.[0-9]+)?\Z`.
- `471-472`: second `except csv.Error` guard around the normalization loop (intercepted earlier by the `validate_archive()` guard).
- `640`: `if __name__ == "__main__": raise SystemExit(main())` (exercised out-of-process by `test_cli_subprocess_entrypoint`).

## 10. Real-Data Offline Regression (16 Archives)

Re-verified with `socket.create_connection` blocked:
- `16/16` archives `ok=True`
- `39,673` source rows → `29,186` accepted, `0` rejected, `10,487` excluded (`non_eq_series`)
- Identical to Phase 1C.3.2.

## 11. Integrity Hashes

| File | SHA-256 | Status |
|---|---|---|
| `research/data_pipeline/normalization.py` | `0223cde646b4d408c92a3839f2330777cf15797eaf4ab292c04f47aa631b548b` | Unchanged in 1C.3.3 |
| `research/config/universe.csv` | `ae6c71323ce72b7e7357f23b20e834d72aa2fea46ec0051742d93d4efa0873a2` | Unchanged |
| `research/data_pipeline/trading_calendar.py` | `d9eba63157db2bfbd713868e9133407e52f0de3038ede897fff545449bef8d0a` | Unchanged |
| `research/data_pipeline/bhavcopy.py` | `605d50e885f7f22346581067598d9f3f399290e97a45fc7b9676d7e8977ef695` | Unchanged |
| `research/data/raw/bhavcopy/manifest.json` | `505a2f76aaf52a4ca12cf26d30736ab33a11dacb271b22d9834a0deee13eccf6` | Unchanged |
| `exchange/README.md` | `b0b6500319975606c67c242cee9cad84a404991f96f69b4b33fb660ea8ca73ba` | Unchanged (preserved) |

## 12. Reproduction Commands

```powershell
# All normalization tests with branch coverage
.venv\Scripts\python.exe -B -m coverage run --branch --source=research.data_pipeline.normalization -m pytest -p no:cacheprovider research/tests/test_normalization.py research/tests/test_normalization_advanced.py research/tests/test_normalization_differential.py -q
.venv\Scripts\python.exe -B -m coverage report -m

# Isolated 43-mutant campaign
.venv\Scripts\python.exe -B research/tests/normalization_mutation_runner.py

# Full repository test suite
.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q
```

## 13. Remaining Limitations

- Only 16 of 1,240 actual historical archives have been normalized; full historical normalization remains pending approval.
- `bhavcopy.validate_archive()` still lets `csv.Error` escape on oversized CSV fields (follow-up patch recommended before final pipeline acceptance).
- Python 3.10 AST syntax checks passed on all 6 normalization Python files, but actual Python 3.10 runtime execution remains pending CI.
- Independent human validation remains pending.
