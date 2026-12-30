# Five-Year NSE Historical BhavCopy Acquisition Report (2021–2025)

**Phase 1C.2.5.2 / 1C.2.5.3 — Local verdict: PASS.** All **1,240** expected Capital Market trading sessions (`2021-01-01` through `2025-12-31`) are locally acquired, CRC/schema/date validated, and reconciled against `research/config/nse_calendar_2021_2025.json`. Raw archives and manifests remain excluded from Git.

## Per-Year Archive Summary

| Year | Valid Archives | Legacy | UDiFF | Archive Bytes | CSV Rows |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2021 | 248 | 248 | 0 | 19,204,925 | 515,118 |
| 2022 | 248 | 248 | 0 | 20,938,376 | 557,031 |
| 2023 | 246 | 246 | 0 | 22,686,184 | 605,228 |
| 2024 | 249 | 128 | 121 | 33,526,692 | 693,138 |
| 2025 | 249 | 0 | 249 | 43,143,357 | 763,792 |
| **TOTAL** | **1,240** | **870** | **370** | **139,499,534** | **3,134,307** |

## Acquisition & Storage Statistics

- **Manifest records:** `1,243` (`1,240` valid archives + `3` historical `HTTP 404` records preserved: `2023-06-29`, `2024-01-22`, `2024-11-20`).
- **HTTP status distribution:** `{200: 1240, 404: 3}`.
- **Total historical attempts:** `1,243` (`0` retries, `0` access denials).
- **Format transition:** Legacy (`< 2024-07-08`, `870` archives) → UDiFF (`>= 2024-07-08`, `370` archives).
- **Raw storage size (`research/data/raw/bhavcopy/`):** `140,423,431` bytes (~`133.9 MiB`), including `manifest.json` (`923,887` bytes).
- **Stray `.part` files:** `0`.
- **Interruption & resume:** A server restart interrupted Batch 3 (`2023`) after `130/246` sessions; the OS-managed `.writer.lock` auto-released and resuming fetched only the remaining `116` sessions with zero data loss or duplicate downloads.

## Calendar Discrepancy Discovered & Resolved

- **Bakri Id 2023 revision:** Original circular `NSE/CMTR/54757` listed `2023-06-28` as a holiday. Live acquisition returned `HTTP 404` for `2023-06-29` and a valid archive (`HTTP 200`, `91,088` bytes, `2,425` rows, SHA-256 `d0ed857239f3e79e3bdb0f18f0c224846e69dea0119753c1fe4699beaef97fed`) for `2023-06-28`.
- **Amendment applied:** Per `NSE/CMTR/57285` (Circular Ref `76/2023`, dated `2023-06-27`), `2023-06-28` was updated to `regular_trading` and `2023-06-29` to `exchange_holiday`.
- **References:** `https://geplcapital.com/fundamental-research/649a873a2dbe6.1687848762.CMTR57285.pdf`, `https://www.niftyindices.com/Press_Release/ind_prs27062023.pdf`.

## Offline Audit & Resume Commands

```powershell
python -B -m research.data_pipeline.bhavcopy --start 2021-01-01 --end 2025-12-31 --verify-cache
python -B -m research.data_pipeline.bhavcopy --start 2021-01-01 --end 2025-12-31 --min-interval 2.5
python -B research/tests/calendar_mutation_runner.py
python -B -m pytest -p no:cacheprovider -q
```

## Remaining Limitations

- Acquiring all `1,240` expected sessions does not mathematically prove that no undocumented historical trading session exists on a weekend/holiday date outside the manifest.
- `2024-01-20`, `2024-01-22`, `2024-03-02`, `2024-05-18`, `2024-11-20`, and `2025-02-01` still carry `circular_ref: null` in `nse_calendar_2021_2025.json` pending archival PDF citation backfill (though their archive presence/absence matches their classifications).
- Normalization, corporate-action adjustments, Parquet/Contract 1 export, Python 3.10 CI runtime verification, and independent human validation remain pending.
