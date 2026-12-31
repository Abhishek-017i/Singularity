# Five-Day Account Replay (Week 1 — Lab 1)

- **Owner (Builder):** Abhishek
- **Validator:** Saksham Keshvani
- **Input:** `lab_prices.csv` (practice 5-day dataset: `2026-01-05` to `2026-01-09`, from `Singularity_Week1_Lab1`)
- **Run:** Python 3.10+ — `python backtester/lab1/run.py`
- **Rule:** Buy 5 shares at Day 2 open (`2026-01-06`), sell 5 shares at Day 5 open (`2026-01-09`)
- **Starting cash:** ₹1,000.00 | **Fee:** 0.1% (`0.001`) of each buy and each sale
- **Output:** `date, trade, shares, fee, cash, equity, simple %, log %` (saved in `actual.txt`, matches `expected.txt`)
- **Limits:** One stock, five days, fills at the open, no slippage; enforces 5 distinct dates sorted oldest-first and prevents negative cash.
- **Checks:** See `VALIDATION.md`

## TCS five-day replay

From the repository root, run these commands with Python 3.10 or later.

```sh
python backtester/lab1/run.py > backtester/lab1/actual.txt
python backtester/lab1/nse_5day/run.py > backtester/lab1/nse_5day/actual.txt
python -m pytest -q tests/test_week1_lab.py
```

The team's [TCS.NS input](nse_5day/lab_prices.csv) comes from commit 7f69bd1.
The original download provider was not recorded. We cross-checked the five opens
and first four closes against [Yahoo Finance](https://finance.yahoo.com/quote/TCS.NS/history/).
Yahoo's last daily close was blank, so we checked the last open and close against
the TCS EQ row in the [NSE 30 December 2026 file](https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_30122026.csv).
Start with ₹10,000, buy two shares at the second open, sell both at the fifth
open and pay 0.1% per side. See the [saved ledger](nse_5day/actual.txt).

1. On 30 Dec 2026 the stock had its largest close-to-close move, down ₹38.30 from ₹2,470.70 to ₹2,432.40 (−1.55%). We had already sold at the open.
2. The account's largest daily move was a ₹67.21 loss on 24 Dec 2026. Two shares fell from the ₹2,506 buy price to ₹2,474.90 by the close, costing ₹62.20 plus the entry fee.
3. Fees on 24 and 30 Dec totalled ₹5.012 + ₹4.9662 = ₹9.9782, displayed as ₹9.98. Final equity was ₹10,000 + 2 × (₹2,483.10 − ₹2,506) − ₹9.9782 = ₹9,944.22 after rounding.

