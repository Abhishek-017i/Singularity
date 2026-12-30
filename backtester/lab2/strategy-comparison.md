# Two strategies on the same six sessions

Both runs start with ₹1,000, charge 0.1% per trade and use zero slippage. The input is the two-stock practice dataset from Week 2 Guide 01. These results check the trading rules over six sessions. They cannot establish a lasting performance advantage.

| Rule | Decision dates | Fills | Fees | Final equity | Net return |
|---|---:|---:|---:|---:|---:|
| [Buy & hold](outputs/hold.csv) | 1 | 2 | ₹0.800 | ₹1,007.200 | +0.7200% |
| [Crossover](outputs/cross.csv) | 3 | 3 | ₹1.151 | ₹930.849 | −6.9151% |

Buy & hold allocates 40% to each stock once. Four A shares gain ₹40 and eight B shares lose ₹32. After fees, the account gains ₹7.20.

Crossover allocates 40% per active stock. An unused slot stays in cash. With closes a, b and c from oldest to newest, the two-day mean exceeds the three-day mean exactly when b + c > 2a. The first two sessions have no signal. A tie is inactive. A decision lists all tickers and appears only when the active set changes.

On 7 January, B's closes of 50, 48 and 52 produce a tie. A qualifies, so the account buys four A at ₹99 on 8 January. On 9 January it sells A at ₹96 and buys seven B at ₹53. A loses ₹12 and B loses ₹56 by the final close of ₹45. Fees add ₹1.151 to the loss. The final switch back to A never fills because the dataset ends.

## Reproduce

From the lab2 folder, set the path to the organiser's extracted W2Guide01 directory in PowerShell. The commands write fresh weights and leave the saved comparison files unchanged.

```powershell
$kit = "$HOME\Downloads\W2Guide01"
python strategy.py --data "$kit\prices.csv" --mode hold --out myhold.csv
python strategy.py --data "$kit\prices.csv" --mode cross --out mycross.csv
python replay.py "$kit\prices.csv" myhold.csv 0.001 0
python replay.py "$kit\prices.csv" mycross.csv 0.001 0
```

The lab uses target_weight and permits 40% per ticker. The submission evaluator uses weight and caps each stock at 20%. Keep this lab strategy separate from the submission program.
