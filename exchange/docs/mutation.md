# Phase 1B.4.7 / 1B.4.7.1 | Mutation testing and harness validation

**Local verdict — PASS (70 / 70 killed, 0 survived, 0 timeouts, 0 infrastructure errors).** All 70 existing mutations executed in isolated temporary sandboxes against the consistent preflight invariants (for `models.py`/`order_book.py` mutants), the complete exchange test suite, and all 7 official fixtures. Independent human validation remains pending.

## Campaign progression

| Campaign | Total | Killed | Survived | Equivalent | Invalid | Timeout | Infra Error | Score (`K / (K+S)`) | Elapsed (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Initial (1B.4.7, before `I08` test) | 70 | 67 | 1 | 0 | 0 | 2 | 0 | 98.53% | 271.477 |
| After `I08` regression test (1B.4.7) | 70 | 68 | 0 | 0 | 0 | 2 | 0 | 100.00% | 273.628 |
| Closure (1B.4.7.1, with preflight) | 70 | 70 | 0 | 0 | 0 | 0 | 0 | 100.00% | 256.471 |

- **Closure detection phases:** `preflight` = 6, `suite` = 64, `fixtures` = 0.
- Timeouts are never counted as behavioral kills.

## Test count reconciliation

| Scope | Count | Breakdown |
| --- | ---: | --- |
| Original baseline (`exchange/tests`) | 305 | Existing 10 exchange test modules prior to Phase 1B.4.7 |
| + Phase 1B.4.7 `test_parser.py` | +5 | `test_order_ids_preserve_leading_zeros` (5 parametrized cases for `I08`) |
| + Phase 1B.4.7.1 `test_mutation_preflight.py` | +4 | 2 `C06` empty-level tests + 2 `V01` duplicate-active-ID tests |
| **Mutant sandbox control (`mutation_runner.py`)** | **314** | `305 + 5 + 4 = 314` (`test_mutation.py` excluded from sandboxes) |
| + `exchange/tests/test_mutation.py` | +20 | 18 from Phase 1B.4.7 + 2 preflight tests from Phase 1B.4.7.1 |
| **Full `pytest exchange/tests`** | **334** | `314 + 20 = 334` |
| + `tests/test_governance.py` | +12 | Repository-level governance checks |
| **Full repository `pytest -q`** | **346** | `334 + 12 = 346` |

## Methodology and harness repairs

Each mutation is applied to a fresh, allowlisted temporary workspace copy of `exchange/` with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, and an isolated `PYTHONPATH`. A `sitecustomize.py` audit hook verifies that every imported exchange module matches the temporary workspace path, SHA-256 manifest, and compiled code object. `test_mutation.py` is excluded from mutant sandboxes to avoid recursive subprocess launches.

### Consistent preflight methodology (Phase 1B.4.7.1)

For all mutants modifying `models.py` or `order_book.py`, `run_one()` executes `exchange/tests/test_mutation_preflight.py` first with its own isolated `proof/` audit verification (`required=("models.py", "order_book.py")`). If a mutant fails a genuine preflight assertion (0 errors, 0 skips, verified source proof), it is immediately classified as `KILLED` (`phase="preflight"`) before entering longer matching workloads that could spin indefinitely on broken invariants. If preflight passes, `run_one()` clears the preflight marker files and executes the complete `exchange/tests` suite (requiring all 4 modules) plus all 7 official fixtures for `parser.py`/`book.py` mutants. Control executes both preflight and the complete suite and fixtures.

### Harness defects repaired (Phase 1B.4.7 & 1B.4.7.1)

1. **Duplicate `signal` import:** Removed the redundant second import.
2. **Overwritten pytest log:** Stored `preflight_log`, `pytest_log`, and `fixture_log` separately so infrastructure errors are never masked by subsequent output.
3. **Infrastructure error taxonomy & classification:** Standardized `HARNESS ERROR` → `INFRASTRUCTURE ERROR`, added `ImportError` to `INFRA_MARKERS`, and checked failure reasons before scoring a mutant as `KILLED`.
4. **Fixture subprocess source proof:** Verified that the audited `proof/` process count strictly increases when the fixture verification subprocess runs.
5. **Ephemeral `Mock` memory IDs in collection check:** Added `_normalize_nodes()` to strip ephemeral `id='<digits>'` addresses from `<Mock spec='OrderType' id='...'>` node IDs while preserving exact test names, ordering, and count.
6. **Preflight module audit scoping:** Scoped `evaluate(..., required=PREFLIGHT_MODULES)` for preflight while keeping all 4 modules mandatory for full-suite runs, and cleaned preflight proof markers before launching the full suite.
7. **Summary helper:** Extracted `summarize()` for exact counts, completion status, incomplete count, and mutation score.

### Missing `I07` identifier

The existing catalogue contains 70 unique mutations and skips `I07` (`I01`–`I06`, `I08`). Per constraints, existing IDs were not renumbered and no synthetic replacement was invented.

## Control results and baseline integrity

- **Closure control:** `CLEAN`, 314 passed, 0 failed, 7/7 fixtures byte-identical, 44 audited subprocesses, 6.639s.
- **Production & worksheet SHA-256 unchanged across all campaigns:** `True`

| File | SHA-256 (before and after) |
| --- | --- |
| `exchange/models.py` | `8d2c59fadc4bcc454cf6f2376ac154ac60300c62eb8d0786038dbfbc5cddbb9b` |
| `exchange/order_book.py` | `b95688d13e0ca942b14cf489cf79c8c3679950efd3452ea1b41e2de19314a03a` |
| `exchange/parser.py` | `f0e3695e4045f7544a2c0f56c0301f3524641be54b1e9e3de27b84286ad103e6` |
| `exchange/book.py` | `84ccbca5cd7580881aadcf6bdf7d2bbc68cd9bdfe216bfa57921388481bd286d` |
| `exchange/worksheet.csv` | `6993a5f9488430aea870d300a6517d0cb3cc95b48517044df37e23fb11967992` |

## Category-wise results (closure campaign)

| Code | Category | Total | Killed | Survived | Timeout | Infra Error |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `P` | Priority | 10 | 10 | 0 | 0 | 0 |
| `Q` | Quantity | 8 | 8 | 0 | 0 | 0 |
| `L` | Lifecycle | 9 | 9 | 0 | 0 | 0 |
| `C` | Cancellation | 8 | 8 | 0 | 0 | 0 |
| `V` | Validation | 11 | 11 | 0 | 0 | 0 |
| `S` | Integrity | 8 | 8 | 0 | 0 | 0 |
| `I` | Parser | 7 | 7 | 0 | 0 | 0 |
| `O` | Output | 9 | 9 | 0 | 0 | 0 |

## Resolved survivors and timeouts

### `I08` — Strip leading zeros from numeric-looking IDs (`parser.py:37`)
- **Cause:** Initial suite did not assert leading-zero preservation on order IDs (`"01"` vs `"1"`, `"00"` vs `"0"`).
- **Fix:** Added `test_order_ids_preserve_leading_zeros` (5 parametrized cases) in `exchange/tests/test_parser.py`.
- **Closure result:** `KILLED` (`phase=suite`, `5.931s`, `exchange/tests/test_parser.py::test_order_ids_preserve_leading_zeros[L 01 B 100 5-expected0]`).

### `C06` — Leave empty level after cancellation (`order_book.py:79`)
- **Cause:** Previously timed out (30s) because pytest continued into matching tests after leaving an empty `deque` in `_bids`/`_asks`.
- **Fix:** Added `test_cancel_final_order_removes_empty_level` (buy and sell sides) in `exchange/tests/test_mutation_preflight.py`, asserting absence of the exhausted price level, updated best price, and full storage invariants immediately after cancellation.
- **Closure result:** `KILLED` (`phase=preflight`, `0.530s`, `exchange/tests/test_mutation_preflight.py::test_cancel_final_order_removes_empty_level[Side.BUY-100-99]`).

### `V01` — Permit duplicate active ID (`order_book.py:123`)
- **Cause:** Previously timed out (30s) during full-suite execution despite failing `test_accepted_id_is_permanent[OrderStatus.RESTING]` in focused replay.
- **Fix:** Added `test_duplicate_active_id_rejected_atomically` (buy and sell sides) in `exchange/tests/test_mutation_preflight.py`, verifying `ValueError` and zero state/identity/sequence mutation immediately.
- **Closure result:** `KILLED` (`phase=preflight`, `0.508s`, `exchange/tests/test_mutation_preflight.py::test_duplicate_active_id_rejected_atomically[Side.BUY]`).

### Equivalent mutants

None (0).

## Individual mutant results (closure campaign)

| ID | Category | File | Line | Behavioral change | Status | Phase | Seconds | Detector / Reason |
| --- | --- | --- | ---: | --- | --- | --- | ---: | --- |
| `P01` | Priority | `order_book.py` | 212 | Choose lowest bid | `KILLED` | `suite` | 13.091 | `exchange/tests/test_adversarial.py::test_late_better_price_and_inclusive_boundary[-1-Side.BUY-Side.SELL--1]` |
| `P02` | Priority | `order_book.py` | 216 | Choose highest ask | `KILLED` | `suite` | 10.904 | `exchange/tests/test_adversarial.py::test_late_better_price_and_inclusive_boundary[-1-Side.SELL-Side.BUY-1]` |
| `P03` | Priority | `order_book.py` | 166 | Insert new maker at FIFO head | `KILLED` | `suite` | 13.334 | `exchange/tests/test_adversarial.py::test_repeated_partial_then_cancel_and_recreate[head-Side.BUY-Side.SELL]` |
| `P04` | Priority | `order_book.py` | 98 | Give last maker priority only on a market sweep | `KILLED` | `suite` | 5.379 | `exchange/tests/test_adversarial.py::test_repeated_partial_then_cancel_and_recreate[head-Side.BUY-Side.SELL]` |
| `P05` | Priority | `order_book.py` | 102 | Execute crossing limits at taker price | `KILLED` | `suite` | 10.020 | `exchange/tests/test_adversarial.py::test_late_better_price_and_inclusive_boundary[1-Side.BUY-Side.SELL--1]` |
| `P06` | Priority | `order_book.py` | 95 | Exclude equal buy limit | `KILLED` | `suite` | 7.299 | `exchange/tests/test_adversarial.py::test_late_better_price_and_inclusive_boundary[0-Side.SELL-Side.BUY-1]` |
| `P07` | Priority | `order_book.py` | 95 | Ignore sell price floor | `KILLED` | `suite` | 7.290 | `exchange/tests/test_adversarial.py::test_late_better_price_and_inclusive_boundary[-1-Side.BUY-Side.SELL--1]` |
| `P08` | Priority | `order_book.py` | 111 | Return after one trade | `KILLED` | `suite` | 10.639 | `exchange/tests/test_adversarial.py::test_late_better_price_and_inclusive_boundary[1-Side.BUY-Side.SELL--1]` |
| `P09` | Priority | `order_book.py` | 91 | Skip best ask during a multi-price buy | `KILLED` | `suite` | 9.632 | `exchange/tests/test_adversarial.py::test_late_better_price_and_inclusive_boundary[0-Side.SELL-Side.BUY-1]` |
| `P10` | Priority | `order_book.py` | 110 | Move partially filled maker to tail | `KILLED` | `suite` | 10.322 | `exchange/tests/test_adversarial.py::test_repeated_partial_then_cancel_and_recreate[head-Side.BUY-Side.SELL]` |
| `Q01` | Quantity | `order_book.py` | 101 | Overfill with the larger balance | `KILLED` | `suite` | 7.375 | `exchange/tests/test_adversarial.py::test_raw_lf_events_and_final_newline` |
| `Q02` | Quantity | `order_book.py` | 102 | Report one extra share | `KILLED` | `suite` | 7.283 | `exchange/tests/test_adversarial.py::test_raw_lf_events_and_final_newline` |
| `Q03` | Quantity | `order_book.py` | 110 | Leave partial maker undebited | `KILLED` | `suite` | 7.316 | `exchange/tests/test_adversarial.py::test_raw_lf_events_and_final_newline` |
| `Q04` | Quantity | `order_book.py` | 103 | Leave incoming balance unchanged on maker exhaustion | `KILLED` | `suite` | 15.556 | `exchange/tests/test_adversarial.py::test_late_better_price_and_inclusive_boundary[0-Side.BUY-Side.SELL--1]` |
| `Q05` | Quantity | `order_book.py` | 110 | Debit partial maker twice | `KILLED` | `suite` | 11.452 | `exchange/tests/test_adversarial.py::test_raw_lf_events_and_final_newline` |
| `Q06` | Quantity | `order_book.py` | 102 | Emit a zero-share execution for a one-share fill | `KILLED` | `suite` | 17.933 | `exchange/tests/test_adversarial.py::test_raw_lf_events_and_final_newline` |
| `Q07` | Quantity | `order_book.py` | 51 | Discard incoming unmatched limit remainder after a fill | `KILLED` | `suite` | 18.516 | `exchange/tests/test_adversarial.py::test_late_better_price_and_inclusive_boundary[0-Side.BUY-Side.SELL--1]` |
| `Q08` | Quantity | `order_book.py` | 57 | Leave expired shares outstanding | `KILLED` | `suite` | 9.824 | `exchange/tests/test_adversarial.py::test_liquidity_boundary[OrderType.MARKET-1-1]` |
| `L01` | Lifecycle | `order_book.py` | 53 | Rest unfilled market remainder | `KILLED` | `suite` | 15.786 | `exchange/tests/test_adversarial.py::test_liquidity_boundary[OrderType.MARKET-1-1]` |
| `L02` | Lifecycle | `order_book.py` | 56 | Report original market size on partial expiry | `KILLED` | `suite` | 9.898 | `exchange/tests/test_adversarial.py::test_liquidity_boundary[OrderType.MARKET-1-1]` |
| `L03` | Lifecycle | `order_book.py` | 61 | Omit expired quantity from API result | `KILLED` | `suite` | 11.006 | `exchange/tests/test_adversarial.py::test_liquidity_boundary[OrderType.MARKET-1-1]` |
| `L04` | Lifecycle | `order_book.py` | 110 | Mark partially consumed maker filled | `KILLED` | `suite` | 7.602 | `exchange/tests/test_adversarial.py::test_raw_lf_events_and_final_newline` |
| `L05` | Lifecycle | `order_book.py` | 52 | Mark completed taker resting | `KILLED` | `suite` | 7.667 | `exchange/tests/test_adversarial.py::test_raw_lf_events_and_final_newline` |
| `L06` | Lifecycle | `order_book.py` | 58 | Leave accepted expired market pending | `KILLED` | `suite` | 10.815 | `exchange/tests/test_adversarial.py::test_liquidity_boundary[OrderType.MARKET-1-1]` |
| `L07` | Lifecycle | `order_book.py` | 151 | Allow a cancelled record with positive remainder to requeue | `KILLED` | `suite` | 5.809 | `exchange/tests/test_order_book_storage.py::test_terminal_status_blocks_rest_even_with_positive_quantity[OrderStatus.CANCELLED]` |
| `L08` | Lifecycle | `order_book.py` | 61 | Return a mutable trade sequence | `KILLED` | `suite` | 5.499 | `exchange/tests/test_matching.py::test_cross_executes_at_resting_price_and_preserves_fifo[False-Side.SELL-Side.BUY-101-105]` |
| `L09` | Lifecycle | `models.py` | 38 | Allow fill record mutation | `KILLED` | `suite` | 5.587 | `exchange/tests/test_adversarial.py::test_isolation_over_partial_fill_and_cancel` |
| `C01` | Cancellation | `order_book.py` | 68 | Accept cancellation of filled record | `KILLED` | `suite` | 5.535 | `exchange/tests/test_adversarial.py::test_mixed_two_sided_exhaustion_and_rejected_id_recovery` |
| `C02` | Cancellation | `order_book.py` | 68 | Accept a repeated cancellation | `KILLED` | `suite` | 6.792 | `exchange/tests/test_adversarial.py::test_mixed_two_sided_exhaustion_and_rejected_id_recovery` |
| `C03` | Cancellation | `order_book.py` | 77 | Always remove head on cancel | `KILLED` | `suite` | 5.745 | `exchange/tests/test_adversarial.py::test_repeated_partial_then_cancel_and_recreate[middle-Side.BUY-Side.SELL]` |
| `C04` | Cancellation | `order_book.py` | 82 | Report zero cancelled shares | `KILLED` | `preflight` | 0.528 | `exchange/tests/test_mutation_preflight.py::test_cancel_final_order_removes_empty_level[Side.BUY-100-99]` |
| `C05` | Cancellation | `order_book.py` | 77 | Retain cancelled ID in deque | `KILLED` | `preflight` | 0.509 | `exchange/tests/test_mutation_preflight.py::test_cancel_final_order_removes_empty_level[Side.BUY-100-99]` |
| `C06` | Cancellation | `order_book.py` | 79 | Leave empty level after cancellation | `KILLED` | `preflight` | 0.530 | `exchange/tests/test_mutation_preflight.py::test_cancel_final_order_removes_empty_level[Side.BUY-100-99]` |
| `C07` | Cancellation | `order_book.py` | 77 | Drop live siblings on cancellation | `KILLED` | `suite` | 5.322 | `exchange/tests/test_adversarial.py::test_repeated_partial_then_cancel_and_recreate[head-Side.BUY-Side.SELL]` |
| `C08` | Cancellation | `order_book.py` | 80 | Preserve outstanding shares on cancelled record | `KILLED` | `suite` | 4.921 | `exchange/tests/test_adversarial.py::test_late_better_price_and_inclusive_boundary[-1-Side.BUY-Side.SELL--1]` |
| `V01` | Validation | `order_book.py` | 123 | Permit duplicate active ID | `KILLED` | `preflight` | 0.508 | `exchange/tests/test_mutation_preflight.py::test_duplicate_active_id_rejected_atomically[Side.BUY]` |
| `V02` | Validation | `order_book.py` | 52 | Release completed taker ID | `KILLED` | `suite` | 4.944 | `exchange/tests/test_adversarial.py::test_repeated_partial_then_cancel_and_recreate[head-Side.BUY-Side.SELL]` |
| `V03` | Validation | `order_book.py` | 136 | Allow zero submission quantity | `KILLED` | `suite` | 5.685 | `exchange/tests/test_adversarial.py::test_invalid_public_request_with_two_live_sides[quantity-0]` |
| `V04` | Validation | `order_book.py` | 136 | Allow negative submission quantity | `KILLED` | `suite` | 5.183 | `exchange/tests/test_adversarial.py::test_invalid_public_request_with_two_live_sides[quantity--2]` |
| `V05` | Validation | `order_book.py` | 132 | Allow zero limit price through registration | `KILLED` | `suite` | 4.925 | `exchange/tests/test_adversarial.py::test_invalid_public_request_with_two_live_sides[price-0]` |
| `V06` | Validation | `order_book.py` | 134 | Permit nonzero market price | `KILLED` | `suite` | 5.411 | `exchange/tests/test_differential.py::test_ci_differential[balanced]` |
| `V07` | Validation | `order_book.py` | 136 | Permit Boolean quantities | `KILLED` | `suite` | 5.622 | `exchange/tests/test_matching.py::test_rejection_before_crossing_is_atomic[X-OrderType.LIMIT-Side.BUY-105-True]` |
| `V08` | Validation | `order_book.py` | 130 | Accept floating prices | `KILLED` | `suite` | 5.589 | `exchange/tests/test_adversarial.py::test_invalid_public_request_with_two_live_sides[price-10.0]` |
| `V09` | Validation | `order_book.py` | 127 | Accept side impersonation | `KILLED` | `suite` | 5.615 | `exchange/tests/test_adversarial.py::test_enum_impersonation_is_atomic[side-<Mock spec='Side' id='1550117377360'>]` |
| `V10` | Validation | `order_book.py` | 125 | Reserve ID before validating terms | `KILLED` | `suite` | 5.004 | `exchange/tests/test_adversarial.py::test_enum_impersonation_is_atomic[order_type-<Mock spec='OrderType' id='1488880702128'>]` |
| `V11` | Validation | `order_book.py` | 123 | Consume sequence on duplicate rejection | `KILLED` | `preflight` | 0.518 | `exchange/tests/test_mutation_preflight.py::test_duplicate_active_id_rejected_atomically[Side.BUY]` |
| `S01` | Integrity | `order_book.py` | 208 | Expose live single record | `KILLED` | `suite` | 5.613 | `exchange/tests/test_adversarial.py::test_isolation_over_partial_fill_and_cancel` |
| `S02` | Integrity | `order_book.py` | 23 | Share bid deques with snapshot | `KILLED` | `suite` | 5.578 | `exchange/tests/test_adversarial.py::test_isolation_over_partial_fill_and_cancel` |
| `S03` | Integrity | `order_book.py` | 33 | Share authoritative registry records | `KILLED` | `suite` | 5.784 | `exchange/tests/test_adversarial.py::test_isolation_over_partial_fill_and_cancel` |
| `S04` | Integrity | `order_book.py` | 149 | Bypass queued-ID guard for insertion | `KILLED` | `suite` | 6.468 | `exchange/tests/test_order_book_storage.py::test_membership_guard_even_if_internal_status_is_corrupted` |
| `S05` | Integrity | `order_book.py` | 166 | Enqueue a second copy on insertion | `KILLED` | `preflight` | 0.587 | `exchange/tests/test_mutation_preflight.py::test_cancel_final_order_removes_empty_level[Side.BUY-100-99]` |
| `S06` | Integrity | `order_book.py` | 193 | Keep stale membership after fill | `KILLED` | `suite` | 5.399 | `exchange/tests/test_adversarial.py::test_late_better_price_and_inclusive_boundary[0-Side.BUY-Side.SELL--1]` |
| `S07` | Integrity | `order_book.py` | 38 | Expose the live accepted-ID set | `KILLED` | `suite` | 5.790 | `exchange/tests/test_order_book_storage.py::test_detached_records_and_read_only_book_properties` |
| `S08` | Integrity | `order_book.py` | 147 | Accept an equal but detached pending order | `KILLED` | `suite` | 5.631 | `exchange/tests/test_order_book_storage.py::test_unregistered_copy_and_double_rest_are_rejected` |
| `I01` | Parser | `parser.py` | 40 | Treat unknown command as limit | `KILLED` | `suite` | 5.847 | `exchange/tests/test_adversarial.py::test_malformed_row_does_not_reserve_id[Z b B 9 1]` |
| `I02` | Parser | `parser.py` | 45 | Allow underscore-separated integers | `KILLED` | `suite` | 5.781 | `exchange/tests/test_adversarial.py::test_malformed_row_does_not_reserve_id[L b S 1 2_0]` |
| `I03` | Parser | `parser.py` | 44 | Treat an unknown side as a sell | `KILLED` | `suite` | 9.522 | `exchange/tests/test_adversarial.py::test_malformed_row_does_not_reserve_id[L b BUY 9 1]` |
| `I04` | Parser | `parser.py` | 39 | Ignore valid cancellation commands | `KILLED` | `suite` | 10.552 | `exchange/tests/test_adversarial.py::test_raw_lf_events_and_final_newline` |
| `I05` | Parser | `parser.py` | 45 | Accept non-ASCII decimal digits | `KILLED` | `suite` | 11.786 | `exchange/tests/test_adversarial.py::test_malformed_row_does_not_reserve_id[L b S \uff13 1]` |
| `I06` | Parser | `parser.py` | 38 | Allow trailing cancellation fields | `KILLED` | `suite` | 8.754 | `exchange/tests/test_adversarial.py::test_repeatable_diagnostics_and_recovery` |
| `I08` | Parser | `parser.py` | 37 | Strip leading zeros from numeric-looking IDs | `KILLED` | `suite` | 5.931 | `exchange/tests/test_parser.py::test_order_ids_preserve_leading_zeros[L 01 B 100 5-expected0]` |
| `O01` | Output | `book.py` | 56 | Drop engine rejection | `KILLED` | `suite` | 6.442 | `exchange/tests/test_adversarial.py::test_repeatable_diagnostics_and_recovery` |
| `O02` | Output | `book.py` | 24 | Drop fills from output | `KILLED` | `suite` | 8.394 | `exchange/tests/test_adversarial.py::test_raw_lf_events_and_final_newline` |
| `O03` | Output | `book.py` | 61 | Reverse final OPEN order | `KILLED` | `suite` | 8.763 | `exchange/tests/test_adversarial.py::test_raw_output_contract[L Z S 9 1\nL A B 5 3\nL Y S 7 2\nL B B 6 1\nM C B 0 1-expected6]` |
| `O04` | Output | `book.py` | 63 | Remove final OPEN newline | `KILLED` | `suite` | 6.366 | `exchange/tests/test_adversarial.py::test_raw_output_contract[  L\tA  B  01  2  \n-REST A 1 2\nOPEN A B 1 2\n]` |
| `O05` | Output | `book.py` | 28 | Double separator after REST | `KILLED` | `suite` | 6.334 | `exchange/tests/test_adversarial.py::test_raw_lf_events_and_final_newline` |
| `O06` | Output | `book.py` | 47 | Stop input at a blank row | `KILLED` | `suite` | 6.147 | `exchange/tests/test_adversarial.py::test_repeatable_diagnostics_and_recovery` |
| `O07` | Output | `book.py` | 37 | Remove UTF-8 BOM handling | `KILLED` | `suite` | 5.877 | `exchange/tests/test_adversarial.py::test_raw_output_contract[\xef\xbb\xbfL A S 2 1\r\nM B B 0 3\r\n-REST A 2 1\nFILL B A 2 1\nEXPIRE B 2\n]` |
| `O08` | Output | `book.py` | 61 | Sort OPEN by ID | `KILLED` | `suite` | 7.278 | `exchange/tests/test_adversarial.py::test_raw_output_contract[L Z S 9 1\nL A B 5 3\nL Y S 7 2\nL B B 6 1\nM C B 0 1-expected6]` |
| `O09` | Output | `book.py` | 43 | Route missing-ID diagnostic to stdout | `KILLED` | `suite` | 6.167 | `exchange/tests/test_adversarial.py::test_repeatable_diagnostics_and_recovery` |

## Reproduction commands

```powershell
python -B -m pytest -p no:cacheprovider exchange/tests -q
python -B -m pytest -p no:cacheprovider -q
python -B exchange/verify_fixtures.py research/labs/week1/Guide02
python -B exchange/mutation_runner.py --control --fixtures research/labs/week1/Guide02
python -B exchange/mutation_runner.py --ids C06 V01 --timeout 30 --fixtures research/labs/week1/Guide02
python -B exchange/mutation_runner.py --workers 2 --timeout 30 --fixtures research/labs/week1/Guide02
```

## Environment and limitations

- **Runtime:** Python `3.14.4 (tags/v3.14.4:23116f9, Apr  7 2026, 14:10:54) [MSC v.1944 64 bit (AMD64)]` on Windows (`.venv`).
- **Python 3.10 compatibility:** All 23 Python files under `exchange/` parse cleanly with `ast.parse(..., feature_version=(3, 10))`. **Actual Python 3.10 runtime execution remains pending CI** (`.github/workflows/ci.yml`).
- **Independent validation:** Pending `@Abhishek-017i` sign-off in `VALIDATION.md`.
