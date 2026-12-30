# Daily Market Data Update Runbook

## 1. Authorized Inputs Required

Every local delivery passed to `research/data_pipeline/incremental.py` must include:

- Valid NSE BhavCopy `.zip` archive (legacy `< 2024-07-08` or UDiFF `>= 2024-07-08`).
- Verified `expected_sha256` checksum of the archive bytes.
- Non-empty `delivery_provenance` and `authorization_ref`.
- Evidenced `CalendarExtension` entry for any date outside the approved 2021–2025 calendar.

Automated NSE network collection is **not** performed without explicit authorization.

## 2. Calendar & Identity Extensions

- Never assume future weekdays are trading sessions. Add verified dates (`verified_trading`, `special_session`, `exchange_holiday`, `exceptional_closure`) with circular/source evidence in a versioned `CalendarExtension`.
- Never infer identity continuity from ticker similarity. Future symbol renames, ISIN changes, or listings require approved `IdentityMapping` entries with verified evidence before appearing in eligible outputs.

## 3. Standard Update Procedure

1. **Inspect active generation:**
   ```bash
   python -B -m research.data_pipeline.incremental status --dataset-dir research/data/processed
   ```
2. **Dry run (in Python via `plan_update()` / `UpdateRequest(..., dry_run=True)`):** confirm target generation ID, zero conflicts, expected exclusions, and calendar authorization before publishing.
3. **Apply authorized update:** run `run_incremental_update(request)` with `dry_run=False`. Only newly delivered archives are read; the active generation is replaced atomically only after all checks pass.
4. **Verify active generation:**
   ```bash
   python -B -m research.data_pipeline.incremental verify --dataset-dir research/data/processed
   ```

## 4. Recovery Procedure

If a writer process terminates abnormally:

```bash
python -B -m research.data_pipeline.incremental resume --dataset-dir research/data/processed
```

- The OS-managed lock (`.publish.lock`) is automatically released by the kernel on Windows (`msvcrt.locking`) and POSIX (`fcntl.flock`) — **never** delete another active writer's lock file manually.
- `resume` removes any orphaned `.staging-*` directories and re-verifies the untouched previous active generation.

## 5. Common Failure Modes

- **`rejected_calendar`:** Future date lacks an evidenced `CalendarExtension` entry.
- **`rejected_delivery`:** Missing file, blank authorization/provenance, SHA-256 mismatch, corrupt ZIP, or normalization failure.
- **`rejected_conflict`:** Incoming observation differs from an already-accepted historical record for the same `(trading_date, universe_ticker)`. Requires explicit revision audit rather than overwrite.
- **`no_op_duplicate`:** All delivered rows already exist identically — safe idempotent no-op.

## 6. Raw vs. Adjusted Dataset Restrictions

All outputs produced by this pipeline are **raw, unadjusted prices only** (`corporate_action_coverage = "unknown"`, `certified_adjusted_rows = 0`, `research_readiness = "not_ready"`). Do **not** publish or consume them as certified adjusted research data until verified historical corporate-action receipts are integrated and approved.
