# Security Identity Engine Verification Report (Phase 1C.4.3.4)

## 1. Scope & Hashes

- Target module: `research/data_pipeline/identity.py`
- Phase 1C.4.2 baseline SHA-256: `5850fe1226072175e398a659c232fc5ed95f2e9d47f7ce9ef637d324b71e753a`
- Phase 1C.4.3.1 SHA-256: `52126e6017076d37e19a0f923dc25e7dbcad4a6ea5f305f72fc3a2ed3e74d0ff`
- Phase 1C.4.3.2 SHA-256: `dcd862dc1da6d23fcbeb3b2e4ff80f8d2363f572fb1e3e77d4002fa5b0a100a6`
- Phase 1C.4.3.2.1 SHA-256: `63b6f17fa18e53cf8380f92553089c1cab577c00e2bb78130e4e58f5fbb42018`
- Phase 1C.4.3.3 SHA-256: `ac07dcc41fd494a14799900128fb15500ca171247ec660c0e477d3dd4dfaab1b`
- Final (Phase 1C.4.3.3.1 / 1C.4.3.4) SHA-256: **`d4e14c7f4e591371bb0d53401c8cdad7432be8c4f877108c5d8b5910be63ca5f`**
- Mode: offline only, zero network requests, this earlier campaign predates the selected configuration.

## 2. Architecture & Semantic Guarantees

1. **Mandatory Explicit Cross-ISIN Transition Records (`IdentityTransition`)**:
   - Frozen dataclass `(security_id, predecessor_isin, successor_isin, effective_date, event_type, evidence_status, evidence_refs, availability_date=None)`.
   - Every `security_id` spanning `>1` distinct `historical_isin` **requires** explicit `VERIFIED` `IdentityTransition` records linking `initial_isin` to every non-initial ISIN (iterative Kahn's topological cycle detection `O(V + E)`, no contradictory successor edges, all referenced ISINs must belong to that `security_id`, and `effective_date == min(valid_from)` of the successor ISIN).
   - Single-ISIN histories remain valid without cross-ISIN transitions.
2. **Temporal Ownership Invariant**:
   - Two distinct `security_id` values may never claim overlapping intervals for the same `(exchange, historical_isin)` across any symbol or series; the same `security_id` may hold concurrent `EQ`/`BE` series.
3. **Strict Point-in-Time Default (`strict_pit=True`)**:
   - When `as_of` is supplied, future observations (`trading_date > as_of`) fail closed (`future_observation_after_as_of`), unavailable mappings are excluded before lookup, and transition-chain availability is checked on every non-initial ISIN.
   - Pass `strict_pit=False` explicitly for diagnostic `EVIDENCE_UNAVAILABLE` output (still never leaking `candidate_security_ids`).

## 3. Earlier verification summary (Phase 1C.4.3.4)

- **Identity test suites (`5` files)**: **`34 passed`** in `19.31s`.
- **Independent oracle**: `research/tests/support/reference_identity.py` (stdlib-only, linear scan, zero imports from `research.data_pipeline`).
- **Hypothesis property-based testing**: **`10,000` generated examples** (`10 × 1,000`, `derandomize=True`).
- **Randomized differential**: **`100,000`** `IdentityRegistry.resolve()` comparisons (`500` registries × `200` queries) — **`0` discrepancies**.
- **Transition-focused differential**: **`8,000`** randomized 2-ISIN constructions + `4` resolutions per accepted configuration (`>= 10,000` total checks) — **`0` discrepancies**.
- **Bounded exhaustive**:
  - Profile A (temporal interval membership): `40 / 40`, `0` discrepancies.
  - Profile B (security ownership matrix): `16 / 16`, `0` discrepancies.
  - Profile C (evidence status × availability × `as_of` × `strict_pit`): `160 / 160`, `0` discrepancies.
  - Profile D (transition continuity graph): `10 / 10` targeted cases + `4 / 4` 2-ISIN edge subsets + `64 / 64` 3-ISIN edge subsets, `0` discrepancies.
  - Profile E (resolution precedence): `48 / 48`, `0` discrepancies.
- **Mutation testing (`research/tests/identity_mutation_runner.py`)**: **`48 / 48 KILLED` (`100%`)**, `0` survivors, `0` equivalent, `0` invalid, `0` timeouts, `0` infrastructure errors (`P05` killed in `strict_pit=False` diagnostic mode).
- **Determinism**: identical sorted mappings across `PYTHONHASHSEED` in `{"1", "42", "9999"}`.
- **Stress benchmarks** (`research/tests/identity_performance.md`):
  - Construction: `60` (`0.002s`), `500` (`0.011s`), `3,000` (`0.072s`), `10,000` (`0.291s`, `5.83 MiB` peak).
  - Deep chains (iterative Kahn's): `10`–`1,000` links (`0.074s` at `1,000`, late cycle caught, zero `RecursionError`).
  - Resolution throughput: `1,000,000` strict PIT resolutions in `28.337s` (`35,289/s`).
  - 5-year synthetic (`60 × 1,240 = 74,400`): `1.959s` (`37,970/s`).
  - Streaming (`2,274,816` observations): `248.12s` (`9,168/s`, `0.00 MiB` rounded under `tracemalloc`).
- **Coverage (`identity.py`)**: **`99%`** (`384` stmts, `2` missed, `182` branches, `6` partial).
  - Uncovered: `192`, `650` (defensive unreachable guards), `351->349`, `410->404`, `712->742`, `722->721` (partial branch edges).
- **Python 3.10 AST syntax check**: passed on all identity Python files.

## 4. Historical identity checkpoint (1C.4.4.4)

The JSON loader now parses explicit transitions before the continuity checks.
The earlier coverage and mutation measurements above apply to their dated
engine versions. The accepted configuration includes 60 slots, 57 approved
retrospective histories, 56 complete strict PIT histories over observed EQ
spans and one partial PIT history (ATGL). AFFLE, NAVA and VBL remain isolated.
Event notices establish splits. Four exact ISIN links still require proof.

The final 493 BE-only sessions include AFFLE's reconciled 65 and JUBLINGREA's
10 earlier observations. See the [evidence ledger](historical_identity_evidence_report.md)
for primary URLs, digests and local reproduction. The day-end proxy and current
universe leave intraday availability, survivorship and selection bias unresolved.
Identity lookup alone cannot establish a fully point-in-time backtest.

Python 3.10 grammar checks are separate from pending Python 3.10 runtime
verification. Independent teammate validation remains pending.
