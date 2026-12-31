# Six trading days in January 2026

Week 2 Guide 01, sections 4–6 • Base case from W2Guide01/prices.csv and weights.csv

Start with ₹1,000 cash and no shares. Pay 0.1% of each trade on both buys and sales. Slippage is zero. At each close, divide the target allocation by the closing price and round down to whole shares. Subtract current holdings to get the signed order for the next open.

In the worksheet, a blank pair means no decision. A zero means the decision requires no change in that stock. Positive quantities are buys and negative quantities are sales.

| Date | Cash and closing equity | Decision at close |
|---|---|---|
| Jan 5 | No trades. Cash and equity both equal ₹1,000. | A gets ₹400 ÷ ₹100 = 4 shares. B gets ₹300 ÷ ₹50 = 6. |
| Jan 6 | Spend 4 × ₹102 + 6 × ₹49 = ₹702. Fees cost ₹0.702. Cash is ₹297.298. Equity is ₹297.298 + ₹440 + ₹288 = ₹1,025.298. | Exit A. B’s target is floor(0.60 × 1,025.298 ÷ 48) = 12. Already holding 6, buy 6 more. |
| Jan 7 | Sell A first. ₹297.298 + ₹432 − ₹0.432 = ₹728.866. Buy 6 B for ₹300 plus ₹0.300. Cash is ₹428.566. Add 12 × ₹52 for equity of ₹1,052.566. | No new decision. Keep 12 B. |
| Jan 8 | B gains ₹3 per share. Equity rises ₹36 to ₹1,088.566. Cash stays at ₹428.566. | Both targets are zero. Sell 12 B at the next open. |
| Jan 9 | Receive 12 × ₹53 less ₹0.636. Cash and equity are ₹1,063.930. | No new decision. |
| Jan 12 | No trades. Equity stays at ₹1,063.930. | A’s target is floor(0.50 × 1,063.930 ÷ 112) = 4. There is no next open, so this order never fills. |

## Independent profit check

A earned 4 × (108 − 102) = ₹24. The two B lots earned 6 × (53 − 49) = ₹24 and 6 × (53 − 50) = ₹18. Gross gain was ₹66. Fees totalled ₹0.702 + ₹0.732 + ₹0.636 = ₹2.070. Final equity equals ₹1,000 + ₹66 − ₹2.070 = **₹1,063.930**.
