# Week 2 · Multi-stock replay design

**Owner** Aryan Goyal · **Independent validator** Saksham (proposed, review pending)
**Scope** Week 2 Guide 01, six-day lab. This is the design for a separate Python replay command. The submission engine keeps its existing interface.

## One decision, one execution opportunity

A decision at Monday’s close sets whole-share targets. Only the next trading open can fill them. For example, Monday’s ₹100 close sets A’s target at four shares. Tuesday’s ₹102 open determines the cost of buying them.

```text
prices.csv ──► validate dates and tickers ──► sessions in date order
                                                     │
previous targets + holdings + opening prices ────────┤
                                                     ▼
                                      sell, then buy → FILL lines
                                                     │
                               updated cash and shares + closing prices
                                                     ▼
                                          closing equity → DAY line
                                                     │
weights.csv ──► decision for this date only ──────────┘
                         │
                         ▼
          whole-share targets for the next open
```

Strategies generate weights separately. Manual, hold and crossover runs use the same replay rules. The engine never recomputes a signal from future prices.

## Input and output contract

Invocation from the lab directory with the supplied fixtures available.

```text
python replay.py prices.csv weights.csv 0.001 0
```

The two rates are fee and slippage, in that order. Omit both to use the values shown. Accept finite rates in [0, 1). Read UTF-8 CSV with an optional BOM.

| Input | Required columns | Validation |
|---|---|---|
| Prices | `date,ticker,open,high,low,close,volume` | At least one session. Open and close must be finite and positive. High, low and volume do not affect fills. |
| Decisions | `date,ticker,target_weight` | Every decision date must have prices. Weights are finite and nonnegative. Their sum cannot exceed 1 plus 1e-10. A header alone means stay in cash. |

Parse ISO dates and group by date and ticker. Reject duplicate keys even when their values agree. The earliest session fixes the universe. Each session and each decision must cover that exact set once. Reject a missing price, a newly introduced or removed ticker, or an incomplete decision. Do not carry prices forward. A date absent from both files is outside the replay calendar.

Report invalid input on stderr with the file and offending key where available. Exit nonzero. Validate before emitting the ledger. On success, print one FILL per nonzero trade and one DAY after all trades for each session. Use signed integer quantities and four decimal places for monetary output. For example, the first trading morning produces these lines.

```text
FILL 2026-01-06 A 4 102.0000 0.4080
FILL 2026-01-06 B 6 49.0000 0.2940
DAY 2026-01-06 297.2980 1025.2980
```

## State and responsibilities

| Stage | Reads | Produces |
|---|---|---|
| Load | CSV files and rates | Validated sessions, sorted tickers and decisions by date |
| Execute at open | Prior targets, opening prices, rates, cash and holdings | Fills, updated cash and whole shares |
| Value at close | Updated portfolio and closing prices | One equity value shared by every ticker |
| Size after close | This date’s decision, equity and closes | Next session’s targets or no pending decision |
| Format | Fills and daily balances | Deterministic text output without modifying accounting values |

Start with ₹1,000 shared cash, zero shares per ticker and no pending decision. Only cash, holdings and pending share targets carry across sessions. The opening step receives no closing prices or current-day weights.

## Sizing and cash limits

At the close, compute equity once as cash plus the sum of shares × close across all tickers. For each decision weight, compute the desired holding as `floor(equity × weight / close + 1e-10)`. Fees enter the cash check at execution. Including fees in sizing would reduce A’s first target from four to three.

At the next open, subtract shares already held from each target to obtain the signed order. Sell first so sale proceeds can fund purchases. Within each side, process tickers alphabetically. This makes shuffled input reproducible but gives earlier tickers first access to scarce cash.

| Quantity | Calculation |
|---|---|
| Buy fill price | open × (1 + slippage) |
| Sell fill price | open × (1 − slippage) |
| Affordable shares | floor(cash / (buy fill price × (1 + fee rate)) + 1e-10) |
| Actual buy quantity | Smaller of requested and affordable shares |
| Fee per fill | Absolute filled quantity × fill price × fee rate |
| New cash | Old cash − signed filled quantity × fill price − fee |
| New shares | Old shares + signed filled quantity |

Keep full precision between fills. Use 1e-10 for share sizing. For cash subtraction, allow the larger of 1e-10 and two floating-point steps at the current balance. If the estimated purchase still exceeds cash, search for the largest affordable quantity by bisection. Verify cash remains nonnegative within tolerance and holdings remain nonnegative integers. Reject material deficits. Skip zero fills and discard any unfilled remainder after this open.

In the cap case, ₹1,000 targets ten shares at ₹100. At ₹102 with a 0.1% fee, each costs ₹102.102. Nine fit and leave ₹81.082. The tenth is never retried.

## Decisions that look similar

| Situation | Effect |
|---|---|
| No decision on 7 January | Keep all 12 B shares. A ₹3 rise on 8 January adds ₹36 without a trade. |
| Explicit zero weights on 8 January | Sell 12 B at the 9 January open. A already has zero shares. |
| Decision on 12 January | Record the theoretical +4 A order in the worksheet. There is no later open, so no fill or fee. |
| Open position at the end | Value it at the last close. The crossover run retains seven B shares. |

## Review criteria and scope

The [worksheet](worksheet.csv) and [worked calculations](worksheet-notes.md) are the base-case checks. The following are regression checks.

| Check | Expected observation |
|---|---|
| Base / hold / crossover | Final equity 1063.9300 / 1007.2000 / 930.8490 |
| Zero fees / stress / cash cap | Final equity 1066.0000 / 1059.7901 / 1089.0820 |
| Shuffle / future | Same ledger as base |
| Duplicate / missing / overweight | Nonzero exit for the specific input error |
| Changed close | Raising A’s 8 January close from 95 to 130 may change closing equity and later signals. Earlier signals and fills through that morning stay identical. |
| Additional exit test | After liquidation, several sessions without decisions leave cash constant and generate no fills. |

The lab permits allocations above 20%, including the 100% cap exercise. The submission strategy’s 20% limit belongs to a different contract. The loader adds strict date parsing, explicit rejection of nonfinite weights and preflight validation for clearer errors.
