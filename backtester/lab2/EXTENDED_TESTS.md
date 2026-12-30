# Week 2 · Phase 8 verification

The local suite passed 191 tests on Python 3.12, including 105 new cases.
The supplied Lab 01 verifier passed all 12 checks, including the changed-close
test for past ledger stability. Independent team review and portal checks remain open.

## Coverage

- Seeds 0–99 each simulate four stocks over 20 sessions. An independent ledger
  uses integer units of 10^-10 rupees so cent prices, basis-point slippage
  and basis-point fees are exact. It checks fill sequence and quantities,
  next orders and holdings exactly, and currency values within ₹0.00000001.
  Each path includes skipped decisions and a full exit.
- A gap from ₹0.01 to ₹500 limits the buy to two shares. After a crash and
  liquidation at ₹0.01, the account has ₹0.02.
- At ₹8.05 plus 0.1% fees, ₹805,805 covers 100,000 shares. Both a direct
  order and a larger capped request now fill that amount. One paisa less
  buys 99,999. Sizing and booking use the same rounding allowance, the
  larger of ₹1e-10 and two floating-point steps at the cash balance.
- A synthetic ₹1e20 account exercises the fallback search when reducing a
  quantity by one leaves its floating-point cost unchanged. At that scale
  the test checks relative accuracy and nonnegative cash. Exact share-level
  precision beyond the float range of consecutive integers is not guaranteed.

## CLI benchmark

The script creates 62,500 price rows and 62,500 target rows in reverse date
order for 50 tickers over 1,250 synthetic sessions. Alternating 1% and 3%
weights exercise both sides of the trade. Three runs produced byte-identical
ledgers with 20,977 fills each. Elapsed times were 0.826, 0.868 and 0.830
seconds (median 0.830). Timing includes interpreter startup, input parsing
and output capture. It excludes fixture generation. Results depend on hardware
and load. This is a runtime check only.

## Reproduce

From the extracted archive root with pytest installed, run

```sh
python -m pytest -q backtester/lab2/tests
python backtester/lab2/benchmark.py
```

From the original Lab 01 kit directory, substitute the extracted absolute path.

```sh
python verify.py python /path/to/backtester/lab2/replay.py
```
