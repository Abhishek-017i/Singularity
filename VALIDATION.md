# Validation Log — Genesis 2.0: Singularity

> Every component must be validated and signed off by a teammate who did **not** build it.

## Week 0 — Repository Setup
- [ ] Shared fork & collaborators active (`Abhishek`, `Saksham`, `Aryan`)
- [ ] `main` ruleset active (PR + 1 approval + required passing CI status check `test` + no force-push + merge commits only)
- [ ] `.gitignore` committed before any code/data
- [ ] `.github/CODEOWNERS`, PR template, and CI workflow active
- [ ] 1 merged PR per active member

## Week 1 — Deliverables

[Lab 1 outputs and calculations](backtester/lab1/README.md) are saved and independently approved by Saksham Keshvani (with documented `TCS.NS` provenance limitation).
[Data review](research/docs/week1_validation.md) records 20 price comparisons, a worked bonus and five annual exports. The 57-stock retrospective research copy is ready for review. Three histories and production certification remain outstanding.

- [x] **Lab 1 (`backtester/lab1/`):** Tests A–E + Bug E fix + own 5-day NSE stock check
- [x] **Lab 2 (`exchange/`):** `worksheet.csv`, `DESIGN.md`, seven reported official fixture checks + `my_test/`
- [ ] **Data Pipeline (`data/`):** 50+ stocks, splits/bonuses adjusted, 1 worked by hand, 20 rows cross-checked vs Yahoo Finance, sanity checks logged

---

## Validation Record Format

| Task ID | Builder | Independent Validator | Date | Commit SHA | Tests Performed | Results | Sign-off Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `0.5` | Abhishek | Saksham | YYYY-MM-DD | `<sha>` | `python -m pytest -q` | Pass | Pending |
| `1B.1–1B.6` | Saksham | Abhishek | 2026-12-26 | `16e7213` | `python -m pytest -q` + decoupling & docs check | 346 passed | Approved |
| `1A.6` | Abhishek | Saksham Keshvani | 2027-01-01 | `511b2b6` | Official fixture, Break-Tests A–E (5/5), independent `Decimal` `TCS.NS` reconstruction, determinism, README findings | Exact match (`₹9,944.2218` final equity, `₹9.9782` fees, 0 discrepancies); provenance note: original download provider not recorded / raw file unavailable locally (PR #8 Yahoo/NSE checks not re-run) | Approved |