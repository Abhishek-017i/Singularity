# Week 1 verification

## Five-year review

The [source inventory](week1_sources.csv) covers 60 calendar months, with 12,011 rows and 12,008 distinct records. The repeated entries concern 448GS2023 and BEARDSELL in 2022, and JAMNAAUTO in 2023. None is in the selected universe. Source files remain unchanged. Monthly presence alone cannot prove full exchange coverage.

[Factors](week1_factors.csv) list 11 bonuses and four splits for 11 of 60 stocks. Eight events matched the date and symbol checks. Six events for VBL, AFFLE and NAVA remain on identity hold under the team's registry. UNOMINDA is shown on 7 July 2022 while the approved symbol on that date is MINDAIND. The same-ISIN check below resolves this flag for the research copy. All 15 ex-dates are trading sessions.

Multiply earlier OHLC by the price factor and earlier volume by its reciprocal. Combine successive events by multiplication. For example, POWERGRID before 29 July 2021 has a cumulative price factor of 3/4 × 3/4 = 9/16 through December 2025. On 29 July itself only the later bonus counts. These are retrospective calculations. Rights, demergers and dividends are excluded. Never apply the factors twice to already adjusted data.

Run `python -m research.week1_actions FOLDER OUTPUT` from the repo root. Supply CA_2021.csv through CA_2025.csv in FOLDER. The script writes two review tables, leaving source files untouched. CSV row numbers count the header as row 1. Import fractional columns as text in Excel.

## Retrospective research dataset

The two original team exports match the [published hashes](storage_export_verification.md). All 63,483 dates, tickers and OHLCV records matched across the CSV and Parquet inputs. All rows passed the price range, volume, unique key and session checks. The 57 tickers cover 1,240 trading sessions from 1 January 2021 to 31 December 2025. There are 46–57 observations per day, with 323 days below 50. Missing bars remain absent.

Nine bonuses for eight tickers changed 4,400 rows. For UNOMINDA, the 7 July 2022 bonus used MINDAIND on the ex-date. Both that record and the 5 August 2022 UNOMINDA record share INE405E01023, consistent with the [registry](historical_identity_design.md). The 6 July close of ₹969.20 becomes ₹484.60. The 7 July close stays ₹496.55.

AFFLE, NAVA and VBL have no raw rows. Their four splits and two bonuses were excluded. Confirm the ISIN changes and supply validated price histories before adding these three tickers. No split event matched a stock present in this dataset. Data is retrospective, with a fixed universe and incomplete listing histories. Do not use it as point-in-time evidence or as a certified total-return series. The official pipeline's production readiness remains unchanged.

To reproduce, install requirements.txt and put the five annual files and both prices_retrospective_raw files in FOLDER. Run `python -m research.week1_prices FOLDER OUTPUT`. The script checks the frozen input hashes, reads the original rows and writes prices_week1.csv, prices_week1.parquet and event_review.csv outside the source directory. Prices are rounded to six decimals, volume to whole shares, ties to even. The event log compares the prior close on each ex-date's basis, without later bonuses.

Both output formats matched across every row. A separate calculation checked cumulative factors against all output values. The 20 Yahoo observations also matched the output. The largest change between successive available closes was TECHNOE (+29.63%, 6 June to 9 September 2024), spanning a 63-session EQ gap. Treat it as a multi-session return.

A smoke test using submission/integration at 0d1c43d ran the equal-weight strategy and backtester with cash 1000000 and cost 0.001. It produced 1,240 equity rows. The selected tests under tests, exchange/tests, research/tests/test_adjustments.py and research/tests/test_corporate_action*.py passed (611 tests). Independent sign-off is pending.

## NSE equity corporate actions for 2025

The supplied CA_2025.csv.csv (SHA-256 `0e991604d723e0c2a89e38e94d2e8564d37b58d4e1dc843e350c66ef7788c809`) contains 1,927 distinct rows, 1,326 symbols and ex-dates in all 12 months from 1 January to 26 December. All nine fields matched the saved NSE response for the 1 January–31 December query after normalizing case and whitespace, including row multiplicities. Both exports come from NSE. This checks export consistency only.

50 of 60 current universe symbols match directly. Among those, two split or bonus entries were found.

| Symbol | Ex-date | Action | Pre-event price multiplier | Pre-event volume multiplier |
|---|---|---|---|---|
| NAVA | 2025-01-20 | Face value ₹2 to ₹1 | 1/2 | 2 |
| HDFCAMC | 2025-11-26 | Bonus 1:1 | 1/2 | 2 |

NAVA remains quarantined pending identity reconciliation. Check former symbols and changes in security identifiers before treating any absent symbol as having no events. The original CSV remains outside Git.

## HDFCAMC worked example

One bonus share per existing share doubles the share count. The [25 November NSE report](https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_25112025.csv) gives a close of ₹5,336.50. Dividing by two gives ₹2,668.25, matching Yahoo Finance HDFCAMC.NS daily close on that date. Ten shares at ₹5,336.50 and twenty at ₹2,668.25 both represent ₹53,365. This factor applies only before the ex-date.

## Price checks

[20 comparisons](week1_comparison.csv) passed on 30 December 2025. The repository normalized the NSE BhavCopy ZIP and matched EQ rows by ticker and ISIN. Each open, high, low and close differed from Yahoo by less than ₹0.005 and volume matched exactly. This sample covers one session.

Run `python -m research.week1_check FOLDER` with the original 30 December 2025 NSE UDiFF ZIP named bhav.zip and Yahoo daily chart responses named TICKER.json in that folder. Five-year corporate action coverage and independent team approval remain pending.

---

## Independent Limited-Scope Validation Approval (Task 1C.7)

- **Validator:** Saksham Keshvani (authorized on 2027-01-01)
- **Reviewed commit:** `511b2b649d27f70e95e3b592daf38987f36be472` (`origin/main`)
- **Team scope agreement:** Abhishek, Aryan, and Saksham agreed to accept the **57-stock retrospective bonus-adjusted dataset** as the **limited Week 1 checkpoint scope** — **not** full production/point-in-time certification.

### Independently Verified Evidence

- **Dataset integrity:** `57` stocks and `63,483` rows verified; frozen raw export SHA-256 hashes match (`prices_retrospective_raw.parquet`: `b1135165...e4a9`, `prices_retrospective_raw.csv`: `0e10d44f...40eb`).
- **Bonus adjustments:** `4,400` rescaled rows verified across **9 bonuses for 8 tickers** (`same_isin=True` on all 9):
  - `POWERGRID` (`2021-07-29`, `3/4`; `2023-09-12`, `3/4`; cumulative pre-`2021-07-29` price factor **`9/16`**)
  - `SRF` (`2021-10-13`, `1/5`), `UNOMINDA`/`MINDAIND` (`2022-07-07`, `1/2`), `GAIL` (`2022-09-06`, `2/3`), `NYKAA` (`2022-11-10`, `1/6`), `INDIAMART` (`2023-06-21`, `1/2`), `BERGEPAINT` (`2023-09-22`, `5/6`), `HDFCAMC` (`2025-11-26`, `1/2`; `₹5,336.50 → ₹2,668.25`, ex-date close `₹2,679.00`, `+0.40%`).
- **Multi-year random Yahoo Finance check (`seed=42`, 4/year across 2021–2025, 20 distinct tickers):** Recorded in [week1_seed42_20row_validation.csv](week1_seed42_20row_validation.csv). Close-price comparisons: **20/20 passed** (max `|Δ close|` = **`₹0.0008`** on `PAGEIND` `2021-02-26`). Volume comparisons: **20/20 exact matches (`Δ volume = 0`)**, including bonus-adjusted `INDIAMART` (`2022-05-02`, `mult=1/2`) and `HDFCAMC` (`2025-05-29`, `mult=1/2`).
- **Stock split arithmetic (`NAVA` 2:1, `₹2 → ₹1`, ex-date `2025-01-20`, from local NSE UDiFF BhavCopy ZIPs):** `2025-01-17` (`INE725A01022`, close `₹867.70`, vol `262,858`) → adjusted (`price × 1/2`, `vol × 2`) `₹433.85`, `525,716`; `2025-01-20` (`INE725A01030`, close `₹436.75`, vol `162,962`); raw return `-49.67%` → adjusted return **`+0.67%`**.
- **Prior upstream approval:** Raw historical data pipeline previously approved independently by Abhishek (`2026-12-30`, PR #5).

### Mandatory Limitations & Known Issues

- **`AFFLE`, `NAVA`, and `VBL` remain quarantined** (excluded from validated raw and retrospective exports).
- **`NAVA` split arithmetic does not establish authoritative cross-ISIN continuity** (`INE725A01022 → INE725A01030` remains quarantined pending primary-source closure).
- **Retrospective only:** The 57-stock bonus-adjusted dataset is **not** point-in-time certified.
- **Annual source exports unavailable locally:** Original `CA_2021..CA_2025.csv` files were not present in the local workspace during this validation.
- **Production pipeline status unchanged:** `corporate_action_coverage = "unknown"`, **`0` accepted corporate-action receipts**, **`0` certified adjusted rows**, `research_readiness = "not_ready"`.
- **Yahoo comparison scope:** The 20-row `seed=42` comparison covers **close prices and volumes** (not every OHLC field).
- **Full corporate-action certification remains deferred.**
- **Known code limitation (`research/week1_actions.py:70`):** `m["valid_from"] <= day.isoformat() <= m["valid_to"]` assumes `valid_to` is never `None` (safe on the 2021–2025 config, would raise `TypeError` on open-ended future intervals).

- **Decision:** **Approved for limited Week 1 checkpoint scope only** — Saksham Keshvani, `2027-01-01`.
