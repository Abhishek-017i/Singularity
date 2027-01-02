# Custom Fixture (`exchange/tests/my_test/`)

Independently derived custom fixture pair following the Week 1 Guide 02 event contract. Stored under `exchange/tests/my_test/` to remain separate from untracked local lab packs in `research/labs/`.

## Coverage

- Price priority (ask `100` matches before `102` and `105`; bid `102` matches before `99` and `98`).
- FIFO priority (`S3` fills before `S4` at price `100`).
- Partial fills (both resting `S4` and incoming `B3` / `B4`).
- Multi-level sweeps (`B3` fills across `S3` and `S4`; `M1` sweeps bids `102`, `99`, and `98`).
- Cancellation of a partially filled order (`X S4` cancels remaining `3` shares of `S4`).
- Removal of exhausted price levels (ask `100` removed after `X S4`; ask `102` removed after `B4` fills `S2`; bids `102`, `99`, and `98` removed by `M1`).
- Market-order residual expiration (`M1` expires `1` unfilled share).
- Final order book state in arrival order across both sides (`S1`, then `B5`).

## Manual Event-by-Event Derivation

Derived by hand from the specification before running the engine:

| # | Command | Action & Reasoning | Output | Bids / Asks After |
| --- | --- | --- | --- | --- |
| 1 | `L S1 S 105 2` | Seq 1. No bids. Rests on ask 105. | `REST S1 105 2` | `{}` / `{105:[S1:2]}` |
| 2 | `L S2 S 102 4` | Seq 2. No bids. Rests on ask 102 (better than 105). | `REST S2 102 4` | `{}` / `{102:[S2:4], 105:[S1:2]}` |
| 3 | `L S3 S 100 3` | Seq 3. No bids. Rests on ask 100 (best ask). | `REST S3 100 3` | `{}` / `{100:[S3:3], 102:[S2:4], 105:[S1:2]}` |
| 4 | `L S4 S 100 5` | Seq 4. No bids. Queues behind `S3` at ask 100 (FIFO). | `REST S4 100 5` | `{}` / `{100:[S3:3, S4:5], 102:[S2:4], 105:[S1:2]}` |
| 5 | `L B1 B 99 6` | Seq 5. Best ask 100 > 99. Rests on bid 99. | `REST B1 99 6` | `{99:[B1:6]}` / `{100:[S3:3, S4:5], 102:[S2:4], 105:[S1:2]}` |
| 6 | `L B2 B 98 2` | Seq 6. Best ask 100 > 98. Rests on bid 98. | `REST B2 98 2` | `{99:[B1:6], 98:[B2:2]}` / `{100:[S3:3, S4:5], 102:[S2:4], 105:[S1:2]}` |
| 7 | `L B3 B 100 5` | Seq 7. Crosses ask 100. Fills `S3` (3, exhausted) then `S4` (2, leaving 3). `B3` filled. | `FILL B3 S3 100 3`, `FILL B3 S4 100 2` | `{99:[B1:6], 98:[B2:2]}` / `{100:[S4:3], 102:[S2:4], 105:[S1:2]}` |
| 8 | `X S4` | Cancels partially filled `S4` (3 remaining). Exhausts and removes ask level 100; best ask promotes to 102. | `CANCEL S4 3` | `{99:[B1:6], 98:[B2:2]}` / `{102:[S2:4], 105:[S1:2]}` |
| 9 | `L B4 B 102 6` | Seq 8. Crosses promoted ask 102. Fills `S2` (4, removes ask 102). Remaining 2 rests at bid 102. | `FILL B4 S2 102 4`, `REST B4 102 2` | `{102:[B4:2], 99:[B1:6], 98:[B2:2]}` / `{105:[S1:2]}` |
| 10 | `M M1 S 0 11` | Seq 9. Sweeps bids `102` (`B4:2`), `99` (`B1:6`), `98` (`B2:2`). Total filled 10; expires 1. All 3 bid levels removed. | `FILL M1 B4 102 2`, `FILL M1 B1 99 6`, `FILL M1 B2 98 2`, `EXPIRE M1 1` | `{}` / `{105:[S1:2]}` |
| 11 | `L B5 B 97 1` | Seq 10. Best ask 105 > 97. Rests on bid 97. | `REST B5 97 1` | `{97:[B5:1]}` / `{105:[S1:2]}` |
| EOF | — | Open orders in original arrival order: `S1` (seq 1), `B5` (seq 10). | `OPEN S1 S 105 2`, `OPEN B5 B 97 1` | — |

## Share Conservation Check

- Accepted: `2 + 4 + 3 + 5 + 6 + 2 + 5 + 6 + 11 + 1 = 45` shares
- Traded (both sides): `2 × (3 + 2 + 4 + 2 + 6 + 2) = 2 × 19 = 38` shares
- Cancelled: `3` shares (`S4`)
- Expired: `1` share (`M1`)
- Open at EOF: `2 + 1 = 3` shares (`S1`, `B5`)
- Sum: `38 + 3 + 1 + 3 = 45` shares (exact).
