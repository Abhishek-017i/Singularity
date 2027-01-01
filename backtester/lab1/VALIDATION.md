# Validation Log — Week 1 Lab 1

Validator: Saksham Keshvani | Date: 2026-12-30 | Commit: `17796ff2f2530ac45848c1f93ee80a2b6e6d5b7f`
Command: `python backtester/lab1/run.py`

| Test | What I changed | Expected (worked out before running) | Got | Pass/Fail |
|------|----------------|--------------------------------------|-----|-----------|
| 0 | Nothing | Matches `expected.txt` (final equity `1038.94`) | Matches `expected.txt` | Pass |
| A | Fee rate to `0` | Final equity `1040.00` | `1040.00` | Pass |
| B | All prices to `100` | Final equity `999.00` | `999.00` | Pass |
| C | Last open `110` to `90` | Days 1–4 unchanged; final equity `939.04` | `939.04` | Pass |
| D | Day 3 close to `0` | Stops with `Bad price on 2026-01-07` | `Bad price on 2026-01-07` | Pass |
| E | Day 2 copied twice | Stops with distinct/5-day date error | Stops with `ValueError` | Pass |

**Problems found and how they were fixed:** Bug E (row-counting) and negative-cash guard fixed in `run.py` by enforcing exactly 5 distinct dates sorted oldest-first and `cash >= 0`.
**Signed:** Saksham Keshvani (Pending final approval)

---

## Final Independent Validation Approval (Task 1A.6)

- **Validator:** Saksham Keshvani
- **Date:** 2027-01-01
- **Reviewed commit:** `511b2b649d27f70e95e3b592daf38987f36be472` (`origin/main`)
- **Official fixture (`backtester/lab1/run.py`):** Exact match to `expected.txt` and saved `actual.txt`; deterministic repeatability PASS.
- **Official Break-Tests A–E:** 5/5 PASS (`A: 1040.00` with `fee_rate=0.0`, `B: 999.00`, `C: days 1–4 unchanged / 939.04`, `D: ValueError: Bad price on 2026-01-07`, `E: ValueError: Expected exactly 5 trading days, got 6`).
- **`TCS.NS` five-day run (`backtester/lab1/nse_5day/run.py`):** Exact match to saved `nse_5day/actual.txt` and independent `Decimal` reconstruction across all five trading sessions (`2026-12-23` to `2026-12-30`).
  - Final equity: `₹9,944.2218` (displayed `₹9,944.22`)
  - Total fees: `₹9.9782` (`₹5.0120 + ₹4.9662`, displayed `₹9.98`)
  - All three README findings verified; zero accounting discrepancies.
- **Provenance limitation:** The original historical download provider for `nse_5day/lab_prices.csv` (`7f69bd1`) was not recorded, and the original raw download is unavailable locally. Subsequent Yahoo Finance and NSE cross-checks are documented in PR #8; those external checks were not independently repeated during this validation.
- **Status:** **Approved** (authorized by Saksham Keshvani on 2027-01-01)
