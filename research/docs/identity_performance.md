# Security Identity Engine Performance & Stress Report (Phase 1C.4.3.3 Gate C)

## 1. Runner & Mode

- Runner: `research/tests/identity_stress_runner.py` (`--mode build|chain|resolve|all`)
- Target: `research/data_pipeline/identity.py` (SHA-256: `ac07dcc41fd494a14799900128fb15500ca171247ec660c0e477d3dd4dfaab1b`)
- Memory metric: Python `tracemalloc` allocations (distinct from total process RSS).
- Algorithmic improvement: replaced recursive DFS cycle detection with **iterative Kahn's topological sort** (`O(V + E)`, zero `RecursionError` on deep chains).

## 2. Registry Construction Scaling

| Securities | Elapsed (s) | Retained Traced (MiB) | Peak Traced (MiB) |
|---:|---:|---:|---:|
| 60 | 0.002 | 0.02 | 0.04 |
| 500 | 0.011 | 0.16 | 0.36 |
| 3,000 | 0.072 | 0.59 | 2.06 |
| 10,000 | 0.291 | 0.33 | 5.83 |

## 3. Deep Transition-Chain Scaling (Iterative Kahn's Algorithm)

| Chain Length | Elapsed (s) | Late Cycle Caught (No `RecursionError`) |
|---:|---:|---|
| 10 | 0.000 | True |
| 100 | 0.002 | True |
| 500 | 0.021 | True |
| 1,000 | 0.074 | True |

## 4. Strict Point-in-Time Resolution Throughput (60-Stock Registry)

| Workload | Count | Elapsed (s) | Throughput (resolutions/s) | Peak / Retained (`tracemalloc`) |
|---|---:|---:|---:|---|
| Warmup | 10,000 | 0.393 | 25,471 | — |
| Medium | 100,000 | 3.055 | 32,739 | — |
| **1 Million** | **1,000,000** | **28.337** | **35,289** | — |
| **5-Year Synthetic** (`60 × 1,240`) | **74,400** | **1.959** | **37,970** | `eq_ok=72,161, non_eq=1,481, missing=758` |
| **Full Stream** | **2,274,816** | **248.12** | **9,168** | `0.00 MiB / 0.00 MiB` |

## 5. Reproduction Command

```powershell
.venv\Scripts\python.exe -B research/tests/identity_stress_runner.py --mode all
```
