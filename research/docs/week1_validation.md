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
