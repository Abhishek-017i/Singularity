# Incremental Daily Market Data Update Verification

## 1. Test Coverage & Verification Results

- **Permanent test suite:** `research/tests/test_incremental.py` (with `test_storage.py`, `test_export.py`): **`11 passed in 3.42s`**.
- **Branch coverage (`coverage --branch`):** `research/data_pipeline/incremental.py` **`92%`** (`319` statements, `21` missed, `94` branches, `12` partial).
- **Python 3.10 AST compatibility:** `PY310_AST_OK: 4` (actual Python 3.10 runtime remains pending CI; local environment is Python 3.14.4 with `pyarrow==27.0.0`, `requirements.txt` declares `pyarrow>=14.0.0`).
- **End-to-end scenarios verified:**
  - Single-session & multi-session appends, dry-run (no writes), idempotent duplicate replay (`NO_OP_DUPLICATE`), out-of-order arrivals (`d1 -> d3 -> d2`).
  - Exact content-digest equivalence between incremental updates and single-shot full rebuild (`decimal128(18, 4)`-normalized digest).
  - Extreme close-return warning (`>20%`) on trailing-window continuity.
  - Fail-closed unknown future calendar dates (`REJECTED_CALENDAR`), missing authorization/provenance metadata, SHA-256 mismatch, corrupt ZIPs (`REJECTED_DELIVERY`).
  - Conflicting historical observations rejected without overwriting active generation (`REJECTED_CONFLICT`).
  - Quarantined `VBL`, non-`EQ` (`BE`), unknown ISIN, and PIT-unavailable (`LATE` before `2026-01-10`) exclusions.
  - Real subprocess OS lock contention and forced `proc.kill()` crash recovery (kernel auto-releases lock without deleting lock file).
  - Abandoned `.staging-*` recovery and CLI `status`, `verify`, `resume`.
  - Hypothesis permutation property test (`30` examples) confirming order-independent content digests.

## 2. Performance Benchmarks (Synthetic UDiFF Batch)

| Scenario | Elapsed (ms) | `raw_archives_read` | Notes |
|---|---:|---:|---|
| Single-session update | `730.1` | `1` | Zero historical raw archive reads |
| Duplicate no-op replay | `36.4` | `1` | `status=no_op_duplicate`, no publish |
| Multi-session (9 sessions) | `50.8` | `9` | Incremental append |
| Equivalent full rebuild (10 sessions) | `44.1` | `10` | `DIGEST_MATCH=True`, peak `28.40 MiB` |

## 3. Baseline Integrity

- **Frozen baseline hashes:** `9/9` matched unchanged (including `exchange/README.md`).
- **Active historical generation:** `v1-2021-2025-raw` verified unchanged (`7` artifacts).
- **Corporate-action receipts:** `0` accepted historical receipts.
- **Mutation campaign (`incremental_mutation_runner.py`):** **`14 / 16 KILLED`** (`0` invalid, `0` timeouts, `0` infrastructure errors). The `2` survivors (`I05`, `I06`) are redundant defense-in-depth guards around the same invalid-ZIP check (`validate_archive()` called both explicitly in `incremental.py` and internally inside `normalize_archive_bytes()`).
- **Full repository regression suite:** **`567 passed, 53 subtests passed in 178.41s`**.
