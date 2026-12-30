# Data Quality Engine Verification Report (Phase 1C.5)

## 1. Summary

- **Focused quality suite** (`research/tests/test_quality.py`): **`7 passed`** in `1.63s`.
  - Valid OHLCV & `int64` volume (`8,453,266,674`).
  - Invalid OHLCV, non-positive / `NaN` / float prices, negative / fractional volume, bad date type, missing symbol & provenance.
  - Threshold validation & dataclass immutability.
  - Strictly causal trailing anomaly detection (no future leakage, non-contiguous session skip, zero-variance volume window safety).
  - Five-dimension readiness separation (`unknown` corporate-action coverage keeps `research_readiness = not_ready`).
  - Deterministic digest invariance (`digest_quality_summary`).
- **Hypothesis property testing**: `1,000` generated valid OHLCV examples (`derandomize=True`) matching independent oracle `research/tests/support/reference_quality.py` — **`0` discrepancies**.
- **Randomized differential**: `10,000` mixed valid/invalid OHLCV comparisons against `ref_validate_ohlcv` — **`0` discrepancies**.
- **Coverage (`coverage --branch`)**:
  - `research/data_pipeline/quality.py`: **`100%` statements (`173/173`)**, **`99%` combined (`54` branches, `1` partial: `234->239` defensive `obs.open > 0` guard)**.
- **Mutation campaign** (`research/tests/quality_mutation_runner.py`): **`21 / 22 KILLED`**, **`1 EQUIVALENT` (`Q06`: `high < low` redundant with `high < open or low > open` by transitivity)**, `0` invalid, `0` timeouts, `0` infrastructure errors.
  - `Q14` (`contiguous_session` guard) killed by asserting `nc_f` omits `extreme_close_return` / `extreme_overnight_gap` when `contiguous_session=False`.
- **Integrity**: all `1,240` raw BhavCopy archive SHA-256 checksums matched `manifest.json`; `corporate_actions/manifest.json` confirmed `0` accepted historical receipts; saved quality audit digest verified (`c02557d4ed7382ae03719dc7f7a024c0b3718dfca26bcd5a0bc372d2dff87abc`).
- **Python 3.10 AST syntax check**: passed on all `5` quality Python files.
- **Full repository pytest suite**: **`556 passed, 53 subtests passed`** in `316.09s` (`0:05:16`).

## 2. Reproduction Commands

```powershell
.venv\Scripts\python.exe -B -m coverage run --branch --source=research.data_pipeline.quality -m pytest -p no:cacheprovider research/tests/test_quality.py -q
.venv\Scripts\python.exe -B -m coverage report -m
.venv\Scripts\python.exe -B research/tests/historical_quality_runner.py
.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q
```

## 3. Limitations

- Historical corporate-action inventory contains `0` accepted receipts; adjusted research readiness remains `not_ready`.
- Actual Python 3.10 runtime verification remains pending CI (local environment is Python 3.14.4).
- Independent reviewer validation remains pending.
