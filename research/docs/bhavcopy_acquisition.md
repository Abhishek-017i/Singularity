# Phase 1C.2.4 | NSE BhavCopy Acquisition Engine

Production-grade, resumable acquisition engine for official NSE Capital Market BhavCopy archives under `research/data_pipeline/bhavcopy.py`. Raw archives and manifests live exclusively inside gitignored `research/data/raw/bhavcopy/`.

## Architecture & Source Routing

- **Legacy format (`< 2024-07-08`):** `https://nsearchives.nseindia.com/content/historical/EQUITIES/{YYYY}/{MON}/cm{DD}{MON}{YYYY}bhav.csv.zip` (locale-independent English month abbreviations).
- **UDiFF format (`>= 2024-07-08`):** `https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{YYYYMMDD}_F_0000.csv.zip`.
- **Host / scheme policy:** HTTPS only, `APPROVED_HOSTS = {"nsearchives.nseindia.com"}`. Manual redirect validation (capped at 5 hops) rejects off-host or downgrade redirects with `error_classification="invalid_redirect"`.
- **HTTP policy:** `GET` only (legacy edge returned `503` on `HEAD` in Phase 1C.2.3.2), streaming reads, explicit `(connect, read)` timeouts, minimum `2.0s` spacing between actual requests, bounded retries (`max_retries=3`), exponential backoff with jitter, integer `Retry-After` support, stops and defers remaining dates after `max_access_denials=2` consecutive HTTP `403` responses.

## Archive Validation

Before atomic promotion via temp file + `fsync` + `os.replace`, every payload is checked for:
- Non-empty body, compressed size limit (`25 MiB`), uncompressed size limit (`100 MiB`), compression ratio limit (`50×`).
- Rejects HTML/JSON error bodies and bad ZIP signatures (`PK\x03\x04`).
- `zipfile` structure, CRC (`testzip()`), single `.csv` member, no encryption (`flag_bits & 0x1`), no path traversal / absolute / backslash paths.
- UTF-8-SIG decoding, non-empty data rows, format-specific required columns (tolerating legacy trailing empty `""` column header).
- Every row's trading date (`TIMESTAMP` legacy / `TradDt` UDiFF) matches the requested date.

## Raw Storage & Manifest Schema

- Raw archive layout: `research/data/raw/bhavcopy/{legacy|udiff}/{YYYY}/{MM}/{filename}` (immutable; corrupt/conflicting caches are never silently overwritten).
- Atomic JSON manifest: `research/data/raw/bhavcopy/manifest.json` (`schema_version: 1`), recording `requested_date`, `calendar_classification`, `source_format`, `source_url`, `status`, `http_status`, `attempts`, `archive_path`, `file_size`, `sha256`, `validation_result`, `retrieved_at_utc`, `error_classification`, `retry_eligible`, `row_count`, and `reconciliation_note`.
- Crash recovery: valid archive with missing manifest entry → `recovered`; manifest entry with missing archive → `missing_archive` (retryable); corrupt cached archive → `corrupt_cache`; SHA-256 mismatch → `conflict`.

## Failure-Handling Matrix

| Condition | Classification | Retryable | Behavior |
| --- | --- | --- | --- |
| HTTP `200` + valid ZIP/CSV/date | `None` (`downloaded`) | No | Atomically promote & record SHA-256 |
| HTTP `403` | `http_403` | Yes (later) | Stop & defer after 2 consecutive denials |
| HTTP `404` | `http_404` | No | Never treated as proof of holiday |
| HTTP `429, 500, 502, 503, 504` | `http_<code>` | Yes | Backoff / `Retry-After` up to `max_retries` |
| DNS / connect / read timeout / chunked | `dns_error`, `connection_error`, `connect_timeout`, `read_timeout`, `interrupted_download` | Yes | Exponential backoff + jitter |
| TLS error | `tls_error` | No | Fail closed |
| Redirect off-host / non-HTTPS / loop | `invalid_redirect` | No | Fail closed |
| Bad ZIP / CRC / schema / date / encrypted / unsafe member / size limit | Specific validation code | No | Reject without writing target archive |

## CLI Usage

```powershell
python -B -m research.data_pipeline.bhavcopy --date 2024-07-08 --dry-run
python -B -m research.data_pipeline.bhavcopy --start 2024-07-01 --end 2024-07-15 --dry-run
python -B -m research.data_pipeline.bhavcopy --reconcile-dates 2024-01-20 2024-01-22 2024-03-02 2024-05-18 2024-11-20 2025-02-01 --min-interval 2.5
python -B -m research.data_pipeline.bhavcopy --start 2024-07-01 --end 2024-07-15 --verify-cache
```

## Live GET Smoke-Test Results (2026-12-26)

| Date | Calendar | Format | HTTP (`GET`) | Status | Bytes | Rows | SHA-256 |
| --- | --- | --- | ---: | --- | ---: | ---: | --- |
| `2024-01-20` | `special_trading` | legacy | `200` | `downloaded` (valid) | `97,838` | `2,590` | `6ad700407b7d962b8613bcdf59e578e31d716ecdcf400b884bd2cdbcdedfa0f9` |
| `2024-01-22` | `exceptional_closure` | legacy | `404` | `failed` (`http_404`) | — | — | — |
| `2024-03-02` | `special_trading` | legacy | `200` | `downloaded` (valid) | `89,923` | `2,440` | `31e7a2b63c44fec3b3b8fef9aaca38542e793553aa591ef14103611c719beed6` |
| `2024-05-18` | `special_trading` | legacy | `200` | `downloaded` (valid) | `93,050` | `2,512` | `58938ca228f7f9e27b587e908fdf3a63d7adf7a69e3ed8e300e74ef113f05db4` |
| `2024-11-20` | `exceptional_closure` | udiff | `404` | `failed` (`http_404`) | — | — | — |
| `2025-02-01` | `special_trading` | udiff | `200` | `downloaded` (valid) | `167,634` | `2,866` | `a0ed7f8fb660762f47607945c6f98909a22eb538ced9e215860eaeebb12fa959` |

- Zero reconciliation findings; all 4 special Saturday live sessions validated cleanly. Calendar classifications were not auto-modified.

## Concurrency & Lock Recovery

Write modes (`not dry_run and not verify_cache_only`) acquire an OS-managed non-blocking lock on `research/data/raw/bhavcopy/.writer.lock` (`msvcrt.locking(LK_NBLCK)` on Windows, `fcntl.flock(LOCK_EX | LOCK_NB)` on POSIX). A second concurrent writer raises `ConcurrentAcquisitionError` immediately. The OS kernel automatically releases the lock on clean exit, unhandled exceptions, `os._exit()`, and `SIGKILL` — no manual stale-lock cleanup is required. The lock file itself is intentionally retained on disk to avoid path-replacement races.

## Limitations

- OS-managed `.writer.lock` provides local-filesystem process exclusion only (not distributed locking or power-loss durability).
- Full 5-year backfill (`1,240` provisional expected sessions) has **not** been executed yet.
- Python 3.10 runtime verification and independent human validation remain pending CI/review.
