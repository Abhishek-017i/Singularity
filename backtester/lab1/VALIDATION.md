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
