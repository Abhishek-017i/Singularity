# Phase 1C.2.4.1–1C.2.4.3 | BhavCopy Downloader Verification Closure

**Local verdict — PASS (189 repository tests, 53 subtests, 97% branch-combined coverage, 32/32 mutants killed, 4/4 subprocess crash-recovery tests, two-subprocess OS lock contention + crash auto-release verified, 1,240-session simulated backfill converged & idempotent in `0.38s`).** Actual Python 3.10 runtime and independent human validation remain pending CI/review.

## Final Metrics

| Metric | 1C.2.4 | 1C.2.4.1 | 1C.2.4.2 | Final (1C.2.4.3) |
| --- | ---: | ---: | ---: | ---: |
| Repository pytest | 129 / 53 subtests | 179 / 53 subtests | — | **189 / 53 subtests** (`165.95s`) |
| `bhavcopy.py` statements | 493 (72 miss) | 551 (20 miss) | 584 (10 miss) | **592 (9 miss)** |
| `bhavcopy.py` branches | 164 (43 partial) | 194 (19 partial) | 200 (14 partial) | **200 (13 partial)** |
| Combined coverage (`coverage --branch`) | 81% | 94% | 97% | **97%** |
| Exhaustive URL routing | Transition pair | 1,826 / 1,826 | 1,826 / 1,826 | **1,826 / 1,826** |
| Hypothesis generated examples | — | 10,000 | 10,000 | **10,000** (`5 × 2,000`, `derandomize=True`) |
| Production routing differential checks | — | 105,000 | 105,000 | **105,000** |
| Production state-machine checks | — | — | — | **64** (`4 × 2 × 4 × 2`, real `BhavCopyAcquirer`) |
| Isolated mutation campaign | — | — | 32 / 32 KILLED | **32 / 32 KILLED** (`0` survived, `0` invalid, `0` timeout, `0` infra) |
| Subprocess crash-recovery tests | — | — | 4 / 4 PASS | **4 / 4 PASS** + OS lock forced-crash auto-release |
| 1,240-session backfill | — | — | — | `pass1=43.86s`, `pass2_resume=78.44s` (`1` call), `pass3_idemp=0.38s` (`0` calls), `peak_mem=4,790.2 KiB`, `manifest=914,941 B` |

## Production Defects Fixed (1C.2.4.1–1C.2.4.3)

1. Uncaught `zlib.error` on corrupt deflate streams in `validate_archive()`.
2. Embedded URL credentials and unexpected ports allowed in `_validate_url()`.
3. Duplicate JSON keys silently ignored in `ManifestStore.load()`.
4. Unsafe `archive_path` unchecked when loading `manifest.json`.
5. Missing `Retry-After` HTTP-date parsing and extreme-value deferral (`MAX_RETRY_AFTER_SLEEP = 60.0s`).
6. Non-finite / non-positive timing configs (`NaN`, `inf`, booleans) accepted in `__init__()`.
7. Duplicate CSV column names silently collapsed.
8. `Content-Length` mismatch undetected on HTTP `200` stream.
9. Missing-archive re-download double-counted both `missing_archive` and `downloaded` in `AcquisitionSummary`.
10. Unchanged `cache_hit` entries rewrote and `fsync()`-ed `manifest.json` unnecessarily.
11. Upgraded `.writer.lock` from `O_CREAT | O_EXCL` to a cross-platform **OS-managed non-blocking lock** (`msvcrt.locking` on Windows, `fcntl.flock` on POSIX) so crashes (`os._exit`, `SIGKILL`) release automatically with zero stale locks or PID-reuse races.

## Uncovered Lines / Branches (`97%`)

Remaining 9 missed statements / 13 partial branches are rare defensive paths (`279, 304, 307, 320` ZIP/EOF guards; `429-430, 444->446` unlock error / lock cleanup; `486` `Retry-After` overflow; `580->582, 624->628` pacing/chunk edge guards; `784->801, 792->795, 873->950, 891` retry/note edge branches; `1047` `__main__`).

## Integrity & Compatibility

- `research/data_pipeline/bhavcopy.py` SHA-256: `605d50e885f7f22346581067598d9f3f399290e97a45fc7b9676d7e8977ef695`
- `research/config/universe.csv` SHA-256: `ae6c71323ce72b7e7357f23b20e834d72aa2fea46ec0051742d93d4efa0873a2` (unchanged)
- `research/data_pipeline/trading_calendar.py` SHA-256: `d9eba63157db2bfbd713868e9133407e52f0de3038ede897fff545449bef8d0a` (unchanged)
- Python 3.10 AST syntax check: **OK** on all 5 acquisition/test files. Actual Python 3.10 runtime pending CI.

## Phase 1C.3.3.1 — `malformed_csv` Defect Closure

- **Defect**: Unhandled `csv.Error` (e.g., field exceeding the default 131,072-byte `csv.field_size_limit`) escaped both `validate_archive()` and `BhavCopyAcquirer.acquire_dates()` without writing a `manifest.json` failure record.
- **Fix**: Wrapped `reader.fieldnames` access and row iteration (`for row in reader:`) in `try ... except csv.Error as exc:` returning `ArchiveValidation(False, "malformed_csv", ...)`. Did **not** raise `csv.field_size_limit` or suppress unrelated exceptions.
- **Regression tests** (`research/tests/test_bhavcopy.py`): `test_validate_archive_handles_malformed_csv_and_oversized_fields` (legacy & UDiFF: oversized data field, oversized header field, invalid UTF-8) and `test_acquirer_handles_oversized_csv_field_safely_and_resumes`.
- **Updated mutation campaign**: Added `V05` (wrong code on header `csv.Error`) and `V06` (wrong code on row `csv.Error`) → **`34 / 34 KILLED`**, `0` survivors, `0` invalid, `0` timeouts, `0` infrastructure errors.
- **Updated SHA-256**: `research/data_pipeline/bhavcopy.py` → `75f77c9ce740733fc0cca590d5bdcd2dd0847dd48e040a4ae3982a7a5e93ce4d`.

## Remaining Limitations

- OS-managed `.writer.lock` provides local-filesystem process exclusion only (POSIX `fcntl.flock` path not yet runtime-tested on Linux/macOS; not distributed/NFS locking or power-loss durability).
- Actual Python 3.10 runtime verification remains pending CI.
- Independent human validation by `@Abhishek-017i` remains pending.
