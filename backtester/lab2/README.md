# Week 2 Guide 01 · Multi-stock replay

This practice engine tracks two fictional stocks across six sessions, 5–12 January 2026. It starts with ₹1,000. A closing decision can trade only at the next open. The Week 1 order book and the submission strategy run separately.

**Independent reviewers** should enter their predictions in [VALIDATION.md](VALIDATION.md) before reading the results below.

## Run from the repository root

Use Python 3.10 or later. Extract the organiser’s Singularity_Week2_Lab01.zip and set the path to the folder containing verify.py. The replay and kit checks use the standard library. The unit tests also need pytest. These PowerShell commands work from the source archive root too.

```powershell
$kit = "$HOME/Downloads/W2Guide01"
$lab = "backtester/lab2"
python "$lab/check_lab.py" "$kit"
python -m pip install "pytest>=8"
python -m pytest -q "$lab/tests"
```

The first command regenerates both strategies in temporary files, compares them with the kit and saved decisions, runs each ledger twice, checks every line against both saved and organiser outputs, then runs the kit verifier. Expect four matching runs and 12 verifier passes. The lab suite has 191 tests.

## Inspect individual trades

Use fresh filenames for generated decisions. Each replay prints its ledger to the terminal. The last two arguments are the fee and slippage fractions.

```powershell
python "$lab/replay.py" "$kit/prices.csv" "$kit/weights.csv" 0.001 0
python "$lab/strategy.py" --data "$kit/prices.csv" --mode hold --out "$env:TEMP/w2-hold.csv"
python "$lab/replay.py" "$kit/prices.csv" "$env:TEMP/w2-hold.csv" 0.001 0
python "$lab/strategy.py" --data "$kit/prices.csv" --mode cross --out "$env:TEMP/w2-cross.csv"
python "$lab/replay.py" "$kit/prices.csv" "$env:TEMP/w2-cross.csv" 0.001 0
python "$lab/replay.py" "$kit/prices.csv" "$kit/weights.csv" 0.001 0.002
```

| Saved run | Final cash | Final equity |
|---|---:|---:|
| [Manual](outputs/base_fee0.001_slip0.000.txt) | 1063.9300 | 1063.9300 |
| [Hold](outputs/hold_fee0.001_slip0.000.txt) | 199.2000 | 1007.2000 |
| [Crossover](outputs/cross_fee0.001_slip0.000.txt) | 615.8490 | 930.8490 |
| [Manual with 0.2% slippage](outputs/stress_fee0.001_slip0.002.txt) | 1059.7901 | 1059.7901 |

## Read the ledger

Prices use UTF-8 CSV with headers `date,ticker,open,high,low,close,volume`. Decisions use `date,ticker,target_weight`. Dates use YYYY-MM-DD. Include every ticker once per session and once per decision. An absent decision holds positions. An explicit all-zero decision schedules an exit.

```text
FILL 2026-01-06 A 4 102.0000 0.4080
FILL 2026-01-06 B 6 49.0000 0.2940
DAY 2026-01-06 297.2980 1025.2980
```

FILL shows date, symbol, signed shares, execution price and fee. DAY shows date, cash and closing equity. On 6 January the two purchases cost ₹702 plus ₹0.702 in fees. The next B target is 12 shares. Six are already held, so the engine buys six more. On 8 January those 12 shares gain ₹3 each, adding ₹36 without a trade. In the crossover run the final switch has no following open, so seven B shares remain marked at ₹45.

See the [worksheet](worksheet.csv), [calculations](worksheet-notes.md), [execution rules](DESIGN.md), [strategy comparison](strategy-comparison.md) and [builder tests](EXTENDED_TESTS.md). The kit models no splits, dividends, volume limits or universe changes. Its public checks do not evaluate the hidden Contract 1 submission.
