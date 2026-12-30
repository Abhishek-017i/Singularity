# Historical Security Identity Investigation & Architecture (Phase 1C.4.1)

## 1. Scope & Mode

- Mode: **read-only investigation and design** (no production identity mapping engine implemented, no raw archive changes, no corporate-action adjustments, no Parquet/Contract 1 export, no external bulk downloads, no commits).
- Runner: `research/tests/historical_identity_investigation_runner.py` (offline, blocks `socket.create_connection`, streams all `1,240` archives in `107.44s`).
- Generated audit JSON (gitignored): `research/data/raw/audit/historical_identity_investigation_2021_2025.json`.

## 2. Current Universe Provenance & Bias Limitations

- Source file: `research/config/universe.csv` (`60` stocks: `20` `large_cap`, `20` `mid_cap`, `20` `small_cap`, deterministic seed `42`).
- Constituent inputs: `ind_nifty100list.csv`, `ind_niftymidcap150list.csv`, `ind_niftysmallcap250list.csv`, `ind_nifty500list.csv`.
- **Snapshot limitation**: None of the constituent CSV filenames or headers embed an official NSE index snapshot date; only the local checkout mtime (`2026-12-26T08:23:07Z`) is recorded.
- **Survivorship / selection bias**: Selecting 2026 index constituents to backtest `2021-01-01` through `2025-12-31` excludes delisted/demoted firms and includes post-2021 IPOs (e.g., `TENNIND`, `CANHLIFE`, `JAINREC`, `IGIL`). This is a fixed selected universe, **not** point-in-time historical index membership.

## 3. Reproduced Historical Identity Statistics (`2021-01-01..2025-12-31`)

Matches Phase 1C.3.4 exactly:

| Metric | Count |
|---|---:|
| Expected trading sessions | 1,240 |
| Distinct accepted historical symbols (EQ) | 2,903 |
| Distinct accepted ISINs (EQ) | 2,968 |
| Distinct `(symbol, isin)` pairs | 3,194 |
| Symbols associated with multiple ISINs | 278 |
| ISINs associated with multiple symbols | 220 |
| Strict 1-to-1 symbols | 2,220 |

## 4. Selected 60-Stock Coverage Summary (Independently Reconciled)

Mutually exclusive coverage totals across the `1,240` expected sessions (independently reproduced via stdlib raw-CSV reader):

| Coverage Basis | Full (`1,240`) | Partial (`< 1,240`) |
|---|---:|---:|
| Exact configured **ISIN** (across all historical symbols) | **42** | **18** |
| Exact configured **ticker** (across all historical ISINs) | **41** | **19** |
| Exact configured **`(ticker, ISIN)` pair** | **40** | **20** |

Clarification on `LTM` and `UNOMINDA` (both are in the **42 full-ISIN** group, not partial):
- **`LTM`** (`INE214T01019`): `476` `LTI` + `764` `LTIM` = **`1,240` EQ sessions** (`0` `LTM` sessions in 2021–2025).
- **`UNOMINDA`** (`INE405E01023`): `396` `MINDAIND` + `844` `UNOMINDA` = **`1,240` EQ sessions**.
- **`VBL`** (`INE200M01039` configured): `1,240` full **ticker** coverage across 3 ISINs (`607 + 309 + 324`), but partial (`324`) under its configured ISIN alone.

**18 / 60** stocks have `< 1,240` EQ sessions directly under their configured ISIN:

| Ticker | Cap Group | Configured ISIN | EQ Sessions | Observed EQ Span | Missing (Full) | Missing (Internal) | Observed Alt Symbols / Alt ISINs |
|---|---|---|---:|---|---:|---:|---|
| `ETERNAL` | large_cap | `INE758T01015` | 1,103 | `2021-07-23..2025-12-31` | 137 | 0 | Alt sym: `ZOMATO` (same ISIN) |
| `VBL` | large_cap | `INE200M01039` | 324 | `2024-09-12..2025-12-31` | 916 | 0 | Alt ISINs: `INE200M01013`, `INE200M01021` |
| `ATGL` | mid_cap | `INE399L01023` | 1,062 | `2021-01-01..2025-12-31` | 178 | 178 | Alt sym: `ADANIGAS`; `178` `BE` sessions |
| `JSWINFRA` | mid_cap | `INE880J01026` | 559 | `2023-10-03..2025-12-31` | 681 | 0 | Post-IPO listing |
| `NYKAA` | mid_cap | `INE388Y01029` | 1,029 | `2021-11-10..2025-12-31` | 211 | 0 | Post-IPO listing |
| `AFFLE` | small_cap | `INE00WC01027` | 1,050 | `2021-10-08..2025-12-31` | 190 | 0 | Alt ISIN: `INE00WC01019` |
| `CANHLIFE` | small_cap | `INE01TY01017` | 51 | `2025-10-17..2025-12-31` | 1,189 | 0 | Post-IPO listing |
| `IGIL` | small_cap | `INE0Q9301021` | 256 | `2024-12-20..2025-12-31` | 984 | 0 | Post-IPO listing |
| `JAINREC` | small_cap | `INE0YD401026` | 62 | `2025-10-01..2025-12-31` | 1,178 | 0 | Post-IPO listing |
| `JUBLINGREA` | small_cap | `INE0BY001018` | 1,177 | `2021-04-06..2025-12-31` | 63 | 0 | Post-demerger / listing |
| `NAVA` | small_cap | `INE725A01030` | 236 | `2025-01-20..2025-12-31` | 1,004 | 0 | Candidate chain: `NBVENTURES`/`INE725A01022` (`391`) → `NAVA`/`INE725A01022` (`613`) → `NAVA`/`INE725A01030` (`236`) = `1,240` |
| `PFOCUS` | small_cap | `INE367G01038` | 1,124 | `2021-01-01..2025-12-31` | 116 | 116 | `116` non-EQ-only sessions (`1,124 + 116 = 1,240`) |
| `RAILTEL` | small_cap | `INE0DD101019` | 1,201 | `2021-02-26..2025-12-31` | 39 | 0 | Post-IPO listing |
| `SIGNATURE` | small_cap | `INE903U01023` | 562 | `2023-09-27..2025-12-31` | 678 | 0 | Post-IPO listing |
| `SYRMA` | small_cap | `INE0DYJ01015` | 831 | `2022-08-26..2025-12-31` | 409 | 0 | Post-IPO listing |
| `TECHNOE` | small_cap | `INE285K01026` | 1,177 | `2021-01-01..2025-12-31` | 63 | 63 | `63` non-EQ-only (`BE`) sessions (`1,177 + 63 = 1,240`) |
| `TENNIND` | small_cap | `INE19RI01016` | 30 | `2025-11-19..2025-12-31` | 1,210 | 0 | Post-IPO listing |
| `TRIDENT` | small_cap | `INE064C01022` | 1,179 | `2021-01-01..2025-12-31` | 61 | 61 | `61` non-EQ-only sessions (`1,179 + 61 = 1,240`) |

Note: `51` of the `60` configured ISINs also appear in at least one non-EQ series row (primarily `BL` block deals and `BE` trade-to-trade surveillance).

## 5. Observed Historical Case Studies

### A. Same-ISIN Symbol Transitions (Non-Overlapping)

| Configured Ticker | ISIN | Observed Historical Symbol Sequence |
|---|---|---|
| `ETERNAL` | `INE758T01015` | `ZOMATO` (`2021-07-23..2025-04-08`, `922`) → `ETERNAL` (`2025-04-09..2025-12-31`, `181`) |
| `LTM` | `INE214T01019` | `LTI` (`2021-01-01..2022-12-02`, `476`) → `LTIM` (`2022-12-05..2025-12-31`, `764`). **`LTM` has `0` observations in 2021–2025** (rebrand occurred after window end). |
| `ATGL` | `INE399L01023` | `ADANIGAS` (`2021-01-01..2021-01-12`, `8`) → `ATGL` (`2021-01-13..2025-12-31`, `1,054` EQ + `178` `BE`) |
| `UNOMINDA` | `INE405E01023` | `MINDAIND` (`2021-01-01..2022-08-04`, `396`) → `UNOMINDA` (`2022-08-05..2025-12-31`, `844`) |

### B. Same-Ticker / Multi-ISIN Transitions (Requires External Corporate-Action Verification)

| Ticker | Configured ISIN | Observed Sequence (EQ) |
|---|---|---|
| `VBL` | `INE200M01039` | `INE200M01013` (`2021-01-01..2023-06-14`, `607`) → `INE200M01021` (`2023-06-15..2024-09-11`, `309`) → `INE200M01039` (`2024-09-12..2025-12-31`, `324`) |
| `AFFLE` | `INE00WC01027` | `INE00WC01019` (`2021-01-01..2021-10-07`, `125`) → `INE00WC01027` (`2021-10-08..2025-12-31`, `1,050`) |
| `NAVA` | `INE725A01030` | `NBVENTURES`/`INE725A01022` (`2021-01-01..2022-07-28`, `391`) → `NAVA`/`INE725A01022` (`2022-07-29..2025-01-17`, `613`) → `NAVA`/`INE725A01030` (`2025-01-20..2025-12-31`, `236`) = **`1,240`**. Unrelated substring match `RNAVAL` (`INE542F01012`) excluded. |

### C. Non-EQ Surveillance Observation (`TECHNOE`)

- `TECHNOE` (`INE285K01026`): `1,177` EQ sessions + `63` `BE` sessions (`2024-06-07..2024-09-06`). Zero ticker/ISIN change.

## 6. Proposed Temporal Identity Architecture

### Canonical Identity Mapping Record (Versioned)

```text
security_id              # Immutable internal surrogate ID (e.g., SEC_0001)
universe_ticker          # Configured current symbol in universe.csv (for display/join)
historical_symbol        # Exact NSE symbol observed during [valid_from, valid_to]
historical_isin          # Exact ISIN observed during [valid_from, valid_to]
valid_from               # Inclusive ISO date YYYY-MM-DD
valid_to                 # Inclusive ISO date YYYY-MM-DD (or null for open-ended)
trading_series           # EQ (default eligible); non-EQ requires explicit policy
exchange                 # NSE
event_classification     # listing | symbol_rename | isin_replacement | merger | demerger | unresolved
evidence_status          # confirmed_official | provisional_bhavcopy | unresolved
evidence_ref             # Official circular / filing URL or local audit key
effective_date           # Date transition takes effect in trading
announcement_date        # Public announcement date (for point-in-time audit)
availability_date        # Date evidence became available in research
```

### Invariants & Resolution Rules

1. **Interval convention**: Closed inclusive `[valid_from, valid_to]`; `valid_from <= valid_to`.
2. **Temporal uniqueness**: No two active mappings may overlap for the same `(exchange, historical_symbol, historical_isin, trading_series)` or map one `(date, symbol, isin)` to two different `security_id` values.
3. **No automatic graph merging**: Connected components in the symbol/ISIN graph are **descriptive observations only**. Cross-ISIN continuity (`VBL`, `AFFLE`, `NAVA`) requires explicit corporate-action evidence.
4. **Precedence**:
   - Exact date-valid `(symbol, isin)` match → resolved.
   - Verified same-ISIN rename (`ZOMATO→ETERNAL`, `LTI→LTIM`, `ADANIGAS→ATGL`, `MINDAIND→UNOMINDA`) → resolved with `evidence_ref`.
   - Verified cross-ISIN replacement → resolved **only** with official event record (never by price similarity or proximity).
   - Ambiguous / overlapping / missing ISIN / unresolved → explicitly marked `unresolved`; never pick first/latest/closest candidate, never forward-fill.
5. **Look-ahead & survivorship separation**: Keep `effective_date`, `announcement_date`, `availability_date`, and `universe_ticker` distinct so future backtesters never confuse retrospective security linking with point-in-time knowledge.

## 7. Evidence Hierarchy

1. Official NSE symbol-change circulars & corporate-action notices.
2. Official NSE listing / delisting / surveillance (`BE`) circulars.
3. Company exchange filings & depository ISIN records.
4. Historical BhavCopy observations (local verified archive set).
5. UDiFF `FinInstrmId` / `FinInstrmTp` metadata (`2024-07-08` onward).
6. Secondary providers (Yahoo Finance — verification only, never sole authority).

## 8. Future Identity Engine Testing Strategy (Proposed)

- Unit & temporal boundary tests (inclusive endpoints, adjacent day handoffs, open-ended intervals, invalid/reversed/overlapping intervals).
- Ambiguity & conflict tests (concurrent symbol reuse, cross-ISIN without evidence, missing ISIN).
- Real historical case studies (`ETERNAL`, `LTM`, `ATGL`, `UNOMINDA`, `VBL`, `AFFLE`, `NAVA`, `TECHNOE`).
- Hypothesis property tests, independent differential oracle, bounded exhaustive interval tests, mutation testing, deterministic repeatability, and independent human review.

## 9. Remaining Limitations

- Official NSE circular references for `ZOMATO→ETERNAL`, `LTI→LTIM→LTM`, `ADANIGAS→ATGL`, `MINDAIND→UNOMINDA`, `VBL`, `AFFLE`, `NAVA`, and `BE` surveillance windows are **not yet collected locally**.
- `NAVA` pre-`2022-07-29` symbol history and `PFOCUS` / `TRIDENT` internal gaps remain to be checked against raw non-EQ series and official circulars.
- Exact snapshot date of the four `ind_nifty*list.csv` files is unavailable locally.
