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
