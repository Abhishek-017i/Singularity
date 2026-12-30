# Validation Log — Genesis 2.0: Singularity

> Every component must be validated and signed off by a teammate who did **not** build it.

## Week 0 — Repository Setup
- [ ] Shared fork & collaborators active (`Abhishek`, `Saksham`, `Aryan`)
- [ ] `main` ruleset active (PR + 1 approval + required passing CI status check `test` + no force-push + merge commits only)
- [ ] `.gitignore` committed before any code/data
- [ ] `.github/CODEOWNERS`, PR template, and CI workflow active
- [ ] 1 merged PR per active member

## Week 1 — Deliverables
- [ ] **Lab 1 (`backtester/lab1/`):** Tests A–E + Bug E fix + own 5-day NSE stock check
- [ ] **Lab 2 (`exchange/`):** `worksheet.csv`, `DESIGN.md`, 6 `tests/` + `my_test/`
- [ ] **Data Pipeline (`data/`):** 50+ stocks, splits/bonuses adjusted, 1 worked by hand, 20 rows cross-checked vs Yahoo Finance, sanity checks logged

---

## Validation Record Format

| Task ID | Builder | Independent Validator | Date | Commit SHA | Tests Performed | Results | Sign-off Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `0.5` | Abhishek | Saksham | YYYY-MM-DD | `<sha>` | `python -m pytest -q` | Pass | Pending |
| `1C` (PR #5, raw pipeline) | Saksham | Abhishek | 2026-12-30 | `eb99982` | Ubuntu Python 3.10.22 GitHub CI (`568 passed, 53 subtests`); universe SHA-256; adjustment engine contract; incremental CLI, stale-parent & crash recovery; repo hygiene & raw/adjusted separation | Pass with documented limitations (`corporate_action_coverage = "unknown"`, `0` certified adjusted rows, `research_readiness = "not_ready"`, `AFFLE`/`NAVA`/`VBL` quarantined, `ATGL` strict PIT restrictions, survivorship bias, independent archive-to-Parquet cross-check not performed) | Approved for raw pipeline scope (no fabricated signature; formal full-dataset certification blocked pending corporate-action receipts) |
