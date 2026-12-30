# Historical Data Quality Audit Report (Phase 1C.5)

## 1. Execution Summary

- Window: `2021-01-01` through `2025-12-31` inclusive (`60` securities × `1,240` sessions = **`74,400`** cells)
- Mode: **strictly offline** (`socket.create_connection` blocked); zero downloads, zero raw modifications, zero corporate-action adjustments, zero Parquet/Contract 1 export
- Runner: `research/tests/historical_quality_runner.py`
- Gitignored audit artifact: `research/data/raw/audit/historical_quality_audit_2021_2025.json`
- Deterministic digest: **`c02557d4ed7382ae03719dc7f7a024c0b3718dfca26bcd5a0bc372d2dff87abc`**
- Performance: `586.75s`, peak traced memory **`9.73 MiB`**

## 2. Exact 74,400-Cell Reconciliation

| Cell Classification | Retrospective | Strict PIT | Baseline Check |
|---|---:|---:|---|
| `resolved` | **63,483** | **62,429** | Exact match |
| `unresolved` (`ATGL` PIT unavailable) | 0 | **1,054** | Exact match |
| `quarantined` (`AFFLE`, `NAVA`, `VBL`) | **3,720** | **3,720** | Exact match |
| `no_eq_observation` (`6,769` pre-first-obs + `428` non-EQ-only) | **7,197** | **7,197** | Exact match |
| **Total** | **74,400** | **74,400** | **Exact match** |

## 3. Raw-Data vs. Adjusted-Research Readiness

| Dimension | Count | Status |
|---|---:|---|
| Raw observation valid (`validate_ohlcv_record`) | **63,483** | Pass (`0` invalid) |
| Corporate-action coverage | — | **`unknown`** (`0` accepted historical receipts) |
| `ineligible_unknown_coverage` | **63,483** | Valid raw, blocked from certified adjusted use |
| `ineligible_identity_blocked` | **3,720** | Quarantined (`AFFLE`, `NAVA`, `VBL`) |
| Certified adjusted research-ready | **0** | **`not_ready`** |

## 4. Causal Statistical Anomaly Findings (Review Only — No Outliers Altered)

| Finding Code | Severity | Count |
|---|---|---:|
| `extreme_close_return` (`\|r\| >= 0.20`) | `warning` | 17 |
| `extreme_overnight_gap` (`\|gap\| >= 0.15`) | `warning` | 20 |
| `unusual_intraday_range` (`(H-L)/O >= 0.25`) | `warning` | 2 |
| `volume_spike` (`>= 10x` trailing 20d median) | `info` | 482 |
| Structural / OHLCV errors | `error` / `critical` | **0** |
| **Total findings** | — | **521** |

Note: Findings are diagnostic flags only; one observation may emit multiple findings. Extreme returns/gaps may represent legitimate market moves or unadjusted corporate actions.

## 5. Reproduction Command

```powershell
.venv\Scripts\python.exe -B research/tests/historical_quality_runner.py
```

## 6. Remaining Limitations

- Zero accepted historical corporate-action receipts (`research/data/raw/corporate_actions/manifest.json`); adjusted prices remain uncertified (`not_ready`).
- `AFFLE`, `NAVA`, and `VBL` remain quarantined pending complete official cross-ISIN/action evidence.
- Actual Python 3.10 runtime verification and independent reviewer validation remain pending.
