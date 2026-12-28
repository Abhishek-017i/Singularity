# Phase 1C.2.3.1 / 1C.2.3.2 | Trading Calendar Verification Closure

**Local verdict — PASS (119 repository tests, 53 subtests, 100% statement / 99% branch coverage, 10,000 Hypothesis examples, 100,000+ differential comparisons, 20/20 targeted mutants killed).** Independent human validation and Python 3.10 runtime execution remain pending CI/review.

## Summary Metrics

| Metric | 1C.2.3 | 1C.2.3.1 | Final (1C.2.3.2) |
| --- | ---: | ---: | ---: |
| Repository pytest | 63 passed, 53 subtests | 113 passed, 53 subtests | **119 passed, 53 subtests** (`20.21s`) |
| Statement coverage (`trading_calendar.py`) | Not measured | Not measured | **274 / 274 (100.0%)** |
| Branch coverage (`trading_calendar.py`) | Not measured | Not measured | **101 / 102 (99.0%)** (`441->403` unreachable) |
| Hypothesis generated examples | — | — | **10,000** (`5 properties × 2,000`, `derandomize=True`) |
| Differential comparisons | — | 50,000+ | **100,000+** (`1,826 × 3` historical + `600` synthetic calendars) |
| Reconciliation matrix (`SessionType × BhavCopyStatus`) | Partial | 36 / 36 | **36 / 36** |
| Isolated mutation campaign | — | 16 / 16 KILLED | **20 / 20 KILLED** (`0` survived, `0` invalid, `0` timeout, `0` infra error) |
| Mixed query stress (`100,000` ops) | — | `0.879s` (`113,782 ops/s`) | `0.879s` (`113,782 ops/s`), `1.9 KiB` / `5.6 KiB` peak |

## Dev-Only Test Dependencies

Installed into `.venv` only (not added to production `requirements.txt`):

```powershell
python -m pip install -r requirements-dev.txt
```

Pinned Python 3.10-compatible versions in `requirements-dev.txt`: `hypothesis==6.168.5` (`>=3.10`), `coverage==7.16.2` (`>=3.10`). (Earlier local `6.179.0` / `7.18.0` required `>=3.11` and were downgraded for Python 3.10 CI compatibility.)

## Uncovered Branch Justification

- `trading_calendar.py:441->403` (`elif cls_type is SessionType.UNKNOWN:` false-branch): unreachable because `SessionType` is a closed 6-member enum partitioned into `is_trading` (2), `is_non_trading` (3), and `UNKNOWN` (1). The defensive branch is intentionally retained.

## Historical Evidence & Limited Probes (6 Dates)

- **Algorithmic correctness vs. historical fact:** The 10,000 Hypothesis examples, 100,000+ differential comparisons, and 20/20 mutation kills verify the **calendar engine's algorithm and invariants**, not the factual accuracy of individual historical NSE dates.
- **Provisional status:** The current **1,240 expected trading sessions** remain **provisional** pending full historical BhavCopy GET archive reconciliation in Phase 1C.2.4.
- **Probe evidence semantics:**
  - `HTTP 503` = **unresolved** (edge throttle, not evidence of open or closed).
  - `HTTP 404` = **not proof of a holiday** (consistent with closure only when paired with official exchange circular evidence).
  - `HTTP 200` on `HEAD` = **metadata only** (does not independently validate ZIP integrity or CSV contents; validated `GET` archive inspection is still required).

| Date | Expected | HTTP (`HEAD`) | Evidence Status | Notes |
| --- | --- | ---: | --- | --- |
| `2024-01-20` | `special_trading` | `503` | **Unresolved** | Modified to regular session from primary site per NSE circular; requires `GET` archive validation in Phase 1C.2.4 |
| `2024-01-22` | `exceptional_closure` | `503` | **Unresolved** | Public holiday (Ram Mandir); requires `GET` verification in Phase 1C.2.4 |
| `2024-03-02` | `special_trading` | `503` | **Unresolved** | DR site switchover live session; requires `GET` archive validation in Phase 1C.2.4 |
| `2024-05-18` | `special_trading` | `503` | **Unresolved** | DR site switchover live session; requires `GET` archive validation in Phase 1C.2.4 |
| `2024-11-20` | `exceptional_closure` | `404` | **Provisional** | `404` alone does not prove closure; paired with Maharashtra Assembly Election notice |
| `2025-02-01` | `special_trading` | `200` (`167,634` B) | **HEAD metadata only** | Requires validated `GET` ZIP + CSV content check in Phase 1C.2.4 |

*Operational lesson for Phase 1C.2.4:* Legacy NSE archive paths returned `503` on `HEAD` requests. The production downloader must use `GET` with polite spacing, retries, and backoff.

## Official Circular Amendment (Phase 1C.2.5.3)

- **Bakri Id 2023 revision:** Download Ref `NSE/CMTR/57285`, Circular Ref `76/2023`, dated `2023-06-27`, superseding the relevant entry in `NSE/CMTR/54757`:
  - `2023-06-28`: changed from `exchange_holiday` to `regular_trading` (confirmed by validated `GET` BhavCopy: `91,088` bytes, `2,425` rows, SHA-256 `d0ed857239f3e79e3bdb0f18f0c224846e69dea0119753c1fe4699beaef97fed`).
  - `2023-06-29`: changed from `regular_trading` to `exchange_holiday` (Bakri Id; archive returned `HTTP 404`).
  - Annual (`2023`: `246`) and five-year (`1,240`) session totals are unchanged.
  - Reference sources: `https://geplcapital.com/fundamental-research/649a873a2dbe6.1687848762.CMTR57285.pdf` and `https://www.niftyindices.com/Press_Release/ind_prs27062023.pdf`.

## Yearly Historical Totals (`2021-01-01` – `2025-12-31`)

Totals remain: **1,826 total days** (`1,231` regular, `9` special, `517` weekend, `66` holiday, `3` exceptional, `0` unknown; **1,240 expected BhavCopy sessions**). All 1,240 expected sessions now have validated local archives (`870` legacy, `370` UDiFF).

## Reproducible Verification Commands

```powershell
python -B -m coverage run --branch --source=research.data_pipeline.trading_calendar -m pytest -p no:cacheprovider -q
python -B -m coverage report -m
python -B research/tests/calendar_mutation_runner.py
```

## Integrity & Compatibility

- `research/config/universe.csv` SHA-256: `ae6c71323ce72b7e7357f23b20e834d72aa2fea46ec0051742d93d4efa0873a2` (unchanged).
- `research/data_pipeline/trading_calendar.py` SHA-256: `d9eba63157db2bfbd713868e9133407e52f0de3038ede897fff545449bef8d0a` (unchanged after mutation campaign).
- Python 3.10 AST syntax check: **OK** (`trading_calendar.py`, `test_calendar.py`, `test_calendar_properties.py`, `calendar_mutation_runner.py`).
- Actual Python 3.10 runtime execution remains pending CI; independent human validation remains pending `@Abhishek-017i`.
