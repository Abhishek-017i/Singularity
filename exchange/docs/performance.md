# Phase 1B.4.6 | Single-stock stress and performance

**Local verdict — PASS for the executed cases.** All planned workloads completed. No production correctness failure was observed. The sharpest latency increase came from sweeping a large number of prices. The same 10,000 fills took about 32 times as long across 10,000 prices as at a single price. Independent human validation remains pending.

## Reproduce the campaign

Run from the repository root in the project environment, with Python assertions enabled. The default campaign is explicit and opt-in. The JSON report goes to stdout, progress to stderr.

```powershell
python exchange/benchmark_runner.py --workload all --events 100000 --seed 42 --warmup 1 --repetitions 3 > "$env:TEMP\singularity-146-report.json"
python exchange/benchmark_runner.py --workload fifo --depths 100 1000 5000 10000
python exchange/benchmark_runner.py --workload cancel --cancels 2500 --depth 10000
python exchange/benchmark_runner.py --workload sweep --depth 10000
python exchange/benchmark_runner.py --workload memory --events 100000
python -m pytest exchange/tests/test_stress.py -q
```

Use `--help` for the selectable workloads. `--events` controls the mixed stream, `--depths` controls the size grids, and `--depth` controls the sweep and distributed-cancellation sizes and sets the lifetime floor above 10,000. The four memory/history sizes stay fixed. One timing array per operation and repetition holds [sample count, total seconds, calls/s, mean µs, p50 µs, p95 µs, p99 µs, maximum µs]. The special loop_wall row contains one elapsed loop sample; use event count divided by its seconds for wall throughput.

### Environment and interpretation

- Windows-11-10.0.26300-SP0, Intel Core i5-13420H, 3.14.4 CPython x64, 7.64 GiB OS-visible RAM, approximately 503 MiB free at the preflight sample. Background activity and CPU frequency were uncontrolled. The complete opt-in job took 40.986 s including generation, verification, setup, warm-up, tracing and summarization. Other regression campaigns ran separately.
- One full warm-up then three measured repetitions per timing case, fresh book for each replay. Seed 42. Normal GC enabled, explicit collection before each measured repetition. The mixed book persists across all 100,000 events within a replay. No alternate data structure, I/O, oracle, report formatting, scans for correctness or allocation tracing inside the API timers. Timing uses perf_counter_ns from just before the call through return or receipt of ValueError. Result disposal is outside the sample. No clock cost was subtracted. GC and scheduling can affect tails.
- API duration sums per-call samples. Rates divide calls by that sum. The wall loop also includes iteration, sample storage and disposal. Nearest rank uses sorted sample number ceil(percentile × n / 100), starting at 1. For each group below, the summary row uses the repetition with median throughput unless specified otherwise. Single-call sweeps show all three durations; tails over only three observations have little statistical meaning. All values describe this local run.
- The generated campaign uses bounded liquidity bursts and retains the entire registry. It deliberately exaggerates several rejection paths and empty-side market expiries. It excludes parsing, network and client latency. The numbers cannot establish production capacity.

## Mixed book

| Sample | n/run | API s | calls/s | mean µs | p50 µs | p95 µs | p99 µs | max µs | Wall s | Wall events/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Run 1 | 100,000 | 0.317898 | 314,567 | 3.18 | 2.40 | 7.20 | 14.20 | 6232.20 | 0.346143 | 288,898 |
| Run 2 | 100,000 | 0.316846 | 315,611 | 3.17 | 2.40 | 7.20 | 14.20 | 5853.30 | 0.345675 | 289,289 |
| Run 3 | 100,000 | 0.314722 | 317,741 | 3.15 | 2.40 | 7.60 | 14.40 | 5755.80 | 0.342748 | 291,760 |

Median API throughput **315,611 events/s**. Median measured loop throughput **289,289 events/s**. The largest individual pause was 6232.2 µs. The run did not attribute individual spikes to a specific GC or scheduling event.

| Sample | n/run | API s | calls/s | mean µs | p50 µs | p95 µs | p99 µs | max µs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| limit | 60,000 | 0.172658 | 347,507 | 2.88 | 2.40 | 4.00 | 6.50 | 5755.80 |
| duplicate | 4,000 | 0.004374 | 914,578 | 1.09 | 1.00 | 1.40 | 2.80 | 79.50 |
| invalid | 4,000 | 0.004670 | 856,513 | 1.17 | 1.10 | 1.30 | 1.60 | 134.40 |
| unknown | 4,000 | 0.003674 | 1,088,702 | 0.92 | 0.90 | 1.10 | 1.70 | 12.50 |
| market | 20,000 | 0.118331 | 169,018 | 5.92 | 3.70 | 13.80 | 16.10 | 1569.60 |
| cancel | 4,000 | 0.007048 | 567,569 | 1.76 | 1.60 | 2.10 | 3.70 | 76.10 |
| repeat | 4,000 | 0.003577 | 1,118,349 | 0.89 | 0.90 | 1.00 | 1.20 | 67.80 |

The following counts describe one continuous replay. Repetitions were not added to inflate coverage.

| Observed event or outcome | Count |
| --- | ---: |
| differential | 1,000 |
| RESTING | 56,446 |
| partial_maker | 21,718 |
| duplicate | 4,000 |
| invalid | 4,000 |
| unknown | 4,000 |
| FILLED | 15,554 |
| repeat | 4,000 |
| EXPIRED | 8,000 |
| checks | 4 |
| limits | 60,000 |
| limit_buy | 30,495 |
| buy | 40,360 |
| accepted_qty | 4,699,268 |
| non_crossing | 54,827 |
| markets | 20,000 |
| market_sell | 10,135 |
| sell | 39,640 |
| trades | 63,305 |
| shares | 489,241 |
| value | 489,204,557 |
| filled | 68,000 |
| cancels | 4,000 |
| limit_sell | 29,505 |
| exact_cross | 5,173 |
| exhausted | 32,352 |
| multi_level | 7,345 |
| recreated | 32,322 |
| partial_incoming | 9,619 |
| expired | 8,000 |
| market_buy | 9,865 |
| accepted | 80,000 |
| cancelled_qty | 46,361 |
| expired_qty | 3,674,425 |
| open_qty | 0 |

The stream contains 4,000 seeded 25-event bursts. Each begins with ten same-side limits across five prices. Prices, sides and sizes vary. Two large markets clear residual liquidity, then a small exact pair rebuilds and removes a price. Only liquidity drains. The registry, sequences and accepted-ID reservations continue across bursts. Every 25th event checks that all local balances and queues are empty. The four 25,000-event checkpoints verify all historical records and storage, including the final checkpoint. This stresses history growth with bounded live depth; the wide and deep tests exercise much larger simultaneous liquidity separately.

An untimed ledger uses submitted terms to independently rank eligible makers and calculate share allocations, expiry, cancellation amounts, lifecycle and quantities on all 100,000 events. It retires local matching candidates only after proving there are no outstanding shares, preserving global registration sequences. A separate flat-list reference model also checks the first 1,000 events, including snapshots and results after every event. These overlap the 100,000. The remaining 99,000 have ledger checks. Mixed rejections are checked for expected acceptance and resulting accounting, with full-history scans at checkpoints. Full storage and record-identity comparisons immediately before and after rejected cancellations run separately in the cancellation plans.

Conservation in shares: **4,699,268 accepted = 2 × 489,241 traded + 46,361 cancelled + 3,674,425 expired + 0 open**. Both parties contribute shares to the input ledger. Traded value counts each execution once.

## Structured correctness replays

All structured event plans have a separate untimed replay. Maker IDs, quantities and prices are specified by the constructed inputs, including post-cancellation survivors and price ordering. The audit compares every fill in order, incoming IDs, terminal and remaining quantities, original record attributes, FIFO membership, sequence and share conservation. It checks storage at key promotions, partial fills, recreations, drains and final states. Timed repetitions replay the same inputs without the ledger. Lookup and snapshot probes are timing-only apart from basic setup and remainder sanity checks. The OPEN probe reproduces the CLI's snapshot, filtering and string generation in memory, excluding printing and file access.

- FIFO on each side: N makers × 3 at 100, one share taken from head, then cancel middle, last and partially consumed head. Drain the remaining N−3 makers in exact order, remove the level, recreate and consume it. At N=10,000 this is 10,007 events and 29,993 traded shares per side.
- Wide on each side: insert N distinct noncrossing prices starting at 100, worst first. Exhaust the best and check promotion. Cancel an interior level, reinsert it, cancel it and recreate it again. Sweep the other N−1 makers in price order. At N=10,000 this is 10,006 events per side, 10,000 traded shares, zero live records.
- Lifetime: original bid 99 × 7 partially fills by two shares, then remains through 5,000 pairs at 101 (10,000 new accepted orders). Verify original price, side, sequence 1 and balance 5 ahead of a later same-price bid. The next sell takes three from the older bid. Cancel its remaining two, then fill the later order. The 10,006 events yield 10,005 accepted orders, 5,009 shares traded and an empty book.
- Cancellation: four fixed depths × 2,500 deletions with replacement, plus 10,000 successful removals across 100 prices of depth 100. Total **20,000 successful deletions**, 5,000 per position label, and 20 rejections (ten repeated and ten unknown). Each rejected deletion compares full internal values and original record references. A random target can coincide with a named position. The distributed run has 30,004 events and ends with 10,000 active orders across 100 levels.
- Sweep: 10,000 one-share asks at 100 or at 100…10,099. One incoming buy per case. Check every maker ID, execution price, share and remainder. Across the eight verification runs 79,998 executions were checked. The one-share shortage leaves the last ask, equality empties both sides, the oversized market expires one and the oversized limit rests one bid at 100 + level count.

## Depth, breadth and cancellation

Entries below are medians of three per-run p50s in µs unless marked otherwise. B and S identify the resting side. FIFO placements see an empty opposite side. The drain column times one order taking N−3 makers after the three cancellations. Head time in the cancel table includes lookup, validation, unlinking and cancellation-result construction. A deque head pop alone is not a public API call.

| N | Side | FIFO insert µs | FIFO drain ms | Drain ns/fill | Wide insert µs | Best price µs | Opposing limit µs | Promote µs | Wide drain ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | B | 2.00 | 0.097 | 1004 | 2.10 | 0.80 | 2.80 | 9.00 | 0.163 |
| 100 | S | 2.00 | 0.102 | 1051 | 2.10 | 0.70 | 2.70 | 9.40 | 0.171 |
| 1000 | B | 2.00 | 1.837 | 1842 | 2.00 | 7.00 | 9.40 | 18.70 | 5.217 |
| 1000 | S | 2.00 | 2.224 | 2231 | 2.00 | 6.30 | 8.50 | 22.60 | 5.415 |
| 5000 | B | 2.00 | 5.133 | 1027 | 2.10 | 35.40 | 38.00 | 77.20 | 104.191 |
| 5000 | S | 2.10 | 5.160 | 1033 | 2.10 | 31.30 | 33.70 | 64.00 | 102.280 |
| 10000 | B | 2.30 | 10.963 | 1097 | 2.10 | 71.00 | 76.70 | 127.60 | 395.018 |
| 10000 | S | 2.10 | 10.767 | 1077 | 2.10 | 61.70 | 68.30 | 144.10 | 397.879 |

Best-price probes repeat 200 times per side per run with N live opposite prices. The 200 subsequent noncrossing submissions each face all N opposite prices. The same-side insertion case scans an empty opposite side. Wide drains use N−1 prices after promotion, whereas the separate sweep grid below starts at N.

### Cancellation position

Each fixed-depth position receives 625 samples per run. The distributed case receives 2,500 per position. Deletion and replacement alternate. Target list maintenance is done while generating events. Registration, replacement and invalid operations are excluded from position latency.

| Depth × levels | Position | Calls/run | Mean µs | p50 µs | p95 µs | p99 µs | Max µs | Calls/s runs 1 / 2 / 3 | Median/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 × 1 | head | 625 | 1.27 | 1.20 | 1.40 | 1.60 | 5.50 | 767530 / 792343 / 788843 | 788843 |
| 100 × 1 | middle | 625 | 2.16 | 2.10 | 2.30 | 3.90 | 7.60 | 462792 / 447355 / 468446 | 462792 |
| 100 × 1 | tail | 625 | 2.78 | 2.70 | 2.90 | 3.80 | 45.40 | 359982 / 369801 / 334565 | 359982 |
| 100 × 1 | random | 625 | 2.16 | 2.10 | 2.70 | 3.20 | 15.40 | 436453 / 466941 / 464029 | 464029 |
| 1000 × 1 | head | 625 | 1.31 | 1.30 | 1.60 | 2.60 | 5.80 | 755652 / 761359 / 768947 | 761359 |
| 1000 × 1 | middle | 625 | 8.27 | 7.90 | 9.10 | 20.20 | 133.30 | 124878 / 115156 / 120904 | 120904 |
| 1000 × 1 | tail | 625 | 13.39 | 13.10 | 15.90 | 25.30 | 61.10 | 75318 / 71427 / 74704 | 74704 |
| 1000 × 1 | random | 625 | 7.95 | 7.90 | 13.10 | 16.10 | 55.20 | 125856 / 120922 / 126418 | 125856 |
| 5000 × 1 | head | 625 | 1.55 | 1.40 | 2.10 | 4.00 | 7.90 | 651789 / 645261 / 575931 | 645261 |
| 5000 × 1 | middle | 625 | 35.41 | 33.60 | 43.30 | 66.80 | 174.50 | 28308 / 28073 / 28240 | 28240 |
| 5000 × 1 | tail | 625 | 59.50 | 59.00 | 78.70 | 118.30 | 236.40 | 16892 / 16506 / 16808 | 16808 |
| 5000 × 1 | random | 625 | 34.53 | 35.70 | 61.20 | 99.50 | 133.00 | 28961 / 28243 / 29056 | 28961 |
| 10000 × 1 | head | 625 | 1.58 | 1.50 | 2.20 | 3.60 | 6.10 | 631824 / 616249 / 638994 | 631824 |
| 10000 × 1 | middle | 625 | 69.86 | 67.40 | 81.00 | 125.20 | 242.90 | 14315 / 14224 / 14351 | 14315 |
| 10000 × 1 | tail | 625 | 118.11 | 117.80 | 164.10 | 234.20 | 338.10 | 8336 / 8467 / 8474 | 8467 |
| 10000 × 1 | random | 625 | 69.85 | 72.80 | 122.70 | 171.30 | 312.70 | 14317 / 14302 / 14602 | 14317 |
| 100 × 100 | head | 2500 | 1.59 | 1.40 | 1.80 | 2.80 | 103.90 | 623877 / 644895 / 630533 | 630533 |
| 100 × 100 | middle | 2500 | 2.49 | 2.40 | 3.10 | 4.40 | 41.40 | 377918 / 401929 / 406412 | 401929 |
| 100 × 100 | tail | 2500 | 3.17 | 2.90 | 4.10 | 5.80 | 49.00 | 299807 / 315784 / 325775 | 315784 |
| 100 × 100 | random | 2500 | 2.54 | 2.40 | 3.50 | 5.90 | 43.40 | 379484 / 394086 / 396278 | 394086 |

## Single incoming sweeps

Durations exclude the 10,000 maker placements. Each repetition has **one incoming call**. Fills/s divides executed maker count by that call's elapsed time. A book recreated for every sweep avoids reusing exhausted liquidity.

| Levels | Type | Requested | Fills | ms run 1 / 2 / 3 | Median ms | Fills/s at median | Outcome |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | M | 9999 | 9999 | 10.349 / 10.438 / 11.409 | 10.438 | 957960 | 1 ask |
| 1 | M | 10000 | 10000 | 10.597 / 10.872 / 11.040 | 10.872 | 919786 | flat |
| 1 | M | 10001 | 10000 | 11.528 / 10.881 / 10.768 | 10.881 | 919025 | 1 expired |
| 1 | L | 10001 | 10000 | 10.788 / 10.369 / 11.110 | 10.788 | 926930 | 1 bid |
| 10000 | M | 9999 | 9999 | 348.665 / 349.946 / 352.289 | 349.946 | 28573 | 1 ask |
| 10000 | M | 10000 | 10000 | 349.635 / 349.634 / 342.766 | 349.634 | 28601 | flat |
| 10000 | M | 10001 | 10000 | 373.150 / 480.800 / 353.920 | 373.150 | 26799 | 1 expired |
| 10000 | L | 10001 | 10000 | 352.190 / 351.901 / 353.144 | 352.190 | 28394 | 1 bid |

## Historical records, snapshots and reporting

A separate synthetic book holds 10% live bids on ten levels with the other 90% expired. The selected ID is the earliest accepted order. Per repetition: 500 detached single-record reads, 20 bid snapshots, five ID snapshots, three registry copies and three complete OPEN materializations. Values are median p50s. Tiny sample counts limit tail inference.

| Accepted | Live | Single µs | Bid queues µs | IDs ms | Registry ms | OPEN ms | OPEN records/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1000 | 100 | 1.30 | 1.40 | 0.004 | 1.357 | 1.351 | 74008 |
| 10000 | 1000 | 1.30 | 4.20 | 0.099 | 13.296 | 14.766 | 67724 |
| 50000 | 5000 | 1.30 | 16.00 | 1.169 | 77.921 | 78.261 | 63889 |
| 100000 | 10000 | 1.30 | 39.70 | 2.746 | 156.096 | 161.396 | 61959 |

### Per-run primary and setup-inclusive event totals

Engine totals include the prefill calls in the structured replays. Durations are the three sums of call times per workload. The sample statistics are from the median-throughput run. These totals describe the complete API stream, so use the single-call sweep table above for taker latency.

| Workload | N events | API ms 1 / 2 / 3 | Events/s 1 / 2 / 3 | Median/s | Mean µs | p50 µs | p95 µs | p99 µs | Max µs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| mixed | 100000 | 317.898 / 316.846 / 314.722 | 314567 / 315611 / 317741 | 315611 | 3.17 | 2.40 | 7.20 | 14.20 | 5853.30 |
| life | 10006 | 29.526 / 29.733 / 30.644 | 338887 / 336523 / 326527 | 336523 | 2.97 | 2.80 | 3.20 | 4.50 | 2102.20 |
| fifo-B-100 | 107 | 0.360 / 0.350 / 0.594 | 297387 / 306064 / 180226 | 297387 | 3.36 | 2.00 | 5.00 | 16.10 | 96.10 |
| wide-B-100 | 106 | 0.426 / 0.427 / 0.436 | 248826 / 248011 / 243287 | 248011 | 4.03 | 2.10 | 4.90 | 17.60 | 163.10 |
| fifo-S-100 | 107 | 0.692 / 0.409 / 0.354 | 154535 / 261678 / 301834 | 261678 | 3.82 | 2.00 | 5.10 | 48.10 | 100.50 |
| wide-S-100 | 106 | 0.440 / 0.437 / 0.545 | 240909 / 242341 / 194388 | 240909 | 4.15 | 2.10 | 4.60 | 17.00 | 172.10 |
| cancel-100 | 5104 | 12.416 / 13.248 / 12.180 | 411096 / 385260 / 419034 | 411096 | 2.43 | 2.10 | 2.80 | 4.90 | 1081.90 |
| fifo-B-1000 | 1007 | 4.031 / 3.914 / 4.544 | 249833 / 257295 / 221601 | 249833 | 4.00 | 2.00 | 2.40 | 7.30 | 1836.90 |
| wide-B-1000 | 1006 | 8.354 / 8.948 / 8.558 | 120421 / 112432 / 117545 | 117545 | 8.51 | 2.00 | 2.50 | 14.50 | 5535.10 |
| fifo-S-1000 | 1007 | 4.530 / 4.461 / 4.526 | 222311 / 225739 / 222473 | 222473 | 4.49 | 2.00 | 2.40 | 6.90 | 2224.10 |
| wide-S-1000 | 1006 | 8.423 / 8.938 / 8.678 | 119431 / 112557 / 115923 | 115923 | 8.63 | 2.00 | 2.50 | 10.30 | 5593.20 |
| cancel-1000 | 6004 | 28.693 / 30.869 / 29.550 | 209250 / 194499 / 203179 | 203179 | 4.92 | 2.20 | 13.50 | 16.00 | 1841.70 |
| fifo-B-5000 | 5007 | 17.965 / 18.409 / 18.152 | 278710 / 271988 / 275833 | 275833 | 3.63 | 2.00 | 2.60 | 6.90 | 5202.40 |
| wide-B-5000 | 5006 | 118.724 / 121.079 / 117.034 | 42165 / 41345 / 42774 | 42165 | 23.72 | 2.10 | 2.80 | 13.30 | 104191.20 |
| fifo-S-5000 | 5007 | 17.670 / 18.588 / 18.006 | 283354 / 269364 / 278072 | 278072 | 3.60 | 2.10 | 2.50 | 5.50 | 5040.90 |
| wide-S-5000 | 5006 | 117.113 / 116.707 / 116.123 | 42745 / 42894 / 43109 | 42894 | 23.31 | 2.10 | 2.70 | 8.10 | 101854.10 |
| cancel-5000 | 10004 | 102.184 / 104.267 / 102.469 | 97902 / 95946 / 97629 | 97629 | 10.24 | 2.20 | 55.10 | 65.00 | 1725.30 |
| fifo-B-10000 | 10007 | 37.540 / 91.599 / 47.940 | 266570 / 109248 / 208742 | 208742 | 4.79 | 2.30 | 5.10 | 7.10 | 10817.30 |
| wide-B-10000 | 10006 | 421.539 / 422.540 / 431.638 | 23737 / 23681 / 23181 | 23681 | 42.23 | 2.10 | 2.70 | 6.80 | 393473.80 |
| fifo-S-10000 | 10007 | 35.801 / 36.125 / 36.497 | 279517 / 277009 / 274188 | 277009 | 3.61 | 2.10 | 2.60 | 5.80 | 10766.70 |
| wide-S-10000 | 10006 | 424.863 / 427.102 / 424.220 | 23551 / 23428 / 23587 | 23551 | 42.46 | 2.10 | 2.70 | 6.90 | 397878.90 |
| cancel-10000 | 15004 | 195.761 / 195.807 / 194.102 | 76644 / 76627 / 77300 | 76644 | 13.05 | 2.10 | 96.30 | 127.20 | 1923.80 |
| distributed | 30004 | 77.290 / 74.719 / 75.270 | 388198 / 401559 / 398616 | 398616 | 2.51 | 2.20 | 3.10 | 4.80 | 2636.50 |
| sweep-1-M--1 | 10001 | 35.298 / 35.110 / 36.946 | 283334 / 284849 / 270691 | 283334 | 3.53 | 2.10 | 2.50 | 4.30 | 10348.80 |
| sweep-1-M-0 | 10001 | 34.954 / 35.817 / 36.426 | 286115 / 279222 / 274554 | 279222 | 3.58 | 2.10 | 2.50 | 4.60 | 10872.10 |
| sweep-1-M-1 | 10001 | 36.248 / 35.782 / 36.300 | 275907 / 279498 / 275510 | 275907 | 3.62 | 2.10 | 2.50 | 5.20 | 11528.40 |
| sweep-1-L-1 | 10001 | 35.336 / 34.899 / 36.383 | 283027 / 286567 / 274883 | 283027 | 3.53 | 2.10 | 2.50 | 4.00 | 10788.30 |
| sweep-10000-M--1 | 10001 | 375.392 / 376.093 / 378.673 | 26641 / 26592 / 26411 | 26592 | 37.61 | 2.20 | 2.80 | 5.90 | 349946.40 |
| sweep-10000-M-0 | 10001 | 376.223 / 377.024 / 368.587 | 26583 / 26526 / 27133 | 26583 | 37.62 | 2.20 | 2.80 | 6.70 | 349635.30 |
| sweep-10000-M-1 | 10001 | 399.173 / 512.559 / 382.505 | 25054 / 19512 / 26146 | 25054 | 39.91 | 2.20 | 2.60 | 5.00 | 373150.20 |
| sweep-10000-L-1 | 10001 | 378.381 / 379.023 / 379.524 | 26431 / 26386 / 26351 | 26386 | 37.90 | 2.20 | 2.80 | 7.00 | 351900.70 |

## Allocation runs

Each row starts a new tracemalloc session with a fresh book after collection. Live order IDs are created within the traced population loop. All history records retain a unique string ID. Terminal orders are expired buy markets against an empty sell side. Resting orders are buy limits spread over ten levels. Current and construction peak are sampled before taking any copied registry. Extra registry is incremental live memory of one detached orders snapshot. Residual is the change after deleting both objects and collecting. MiB uses 1,048,576 bytes.

| Accepted = reserved | Live | Terminal | Levels | Current MiB | Peak MiB | Extra registry MiB | Residual bytes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1000 | 0 | 1000 | 0 | 0.245 | 0.246 | 0.148 | 96 |
| 1000 | 100 | 900 | 10 | 0.261 | 0.261 | 0.148 | 96 |
| 1000 | 1000 | 0 | 10 | 0.294 | 0.295 | 0.148 | 128 |
| 10000 | 0 | 10000 | 0 | 2.664 | 2.665 | 1.419 | 96 |
| 10000 | 1000 | 9000 | 10 | 2.713 | 2.714 | 1.419 | 128 |
| 10000 | 10000 | 0 | 10 | 3.252 | 3.253 | 1.419 | 128 |
| 50000 | 0 | 50000 | 0 | 13.734 | 13.735 | 7.938 | 96 |
| 50000 | 5000 | 45000 | 10 | 14.282 | 14.282 | 7.938 | 128 |
| 50000 | 50000 | 0 | 10 | 16.134 | 16.135 | 7.938 | 128 |
| 100000 | 0 | 100000 | 0 | 27.485 | 27.486 | 15.875 | 96 |
| 100000 | 10000 | 90000 | 10 | 28.074 | 28.074 | 15.875 | 128 |
| 100000 | 100000 | 0 | 10 | 32.278 | 32.279 | 15.875 | 128 |

In the terminal-only case, retained memory increased from 0.245 to 27.485 MiB, about 288.2 bytes per accepted ID at 100k, including records and indexes. The all-resting case at the same size added 4.793 MiB for active storage and differing record fields. The reserved-ID set and dictionary share ID strings. Adding their deep sizes together would double-count objects. Container capacity changes in steps.

A separate trace attributed **24.601 MiB** to the 100,000 prebuilt input records. Holding a 10,000-fill result cost approximately **1.069 MiB** over the post-release state. Its traced high-water mark above that final state was 1.150 MiB. The generated plan and samples are harness overhead. These figures use separate allocation windows and cannot be summed to infer process memory. Audit ledgers, interpreter memory and allocator slack also contribute to process usage.

### Process memory (separate from traced allocations)

Windows GetProcessMemoryInfo working set in a fresh untraced process, using populate(N, 10) successively, releasing the previous book and collecting before the next one. Initial working set was 19.750 MiB. The last two columns show shallow sys.getsizeof container storage, excluding referenced strings and records.

| N | Working set MiB | Registry table bytes | Reserved set bytes |
| --- | ---: | ---: | ---: |
| 1000 | 19.973 | 26032 | 32984 |
| 10000 | 22.543 | 207616 | 524504 |
| 50000 | 34.176 | 1922480 | 2097368 |
| 100000 | 48.031 | 3844864 | 4194520 |

Whole-campaign Windows peak working set was 115.055 MiB, including correctness, tracing, workload construction and interpreter overhead. No attribution of that peak solely to the engine is warranted. Intentional registry and ID retention explains the approximately linear traced growth. Small traced residuals after dropping the book are consistent with releasing the book. This experiment cannot prove absence of leaks over unbounded operation.

## Measured constraints for future design

1. **Opposite price scans.** The best-price functions scan dictionary keys with min/max, O(P) for P prices. Visiting V exhausted levels and making F fills costs O(F + (V + 1)P) in the worst case. Exhausting P distinct levels repeatedly scans shrinking dictionaries, with a quadratic price-selection term. One-level matching uses deque head access and popleft, average O(1) per maker plus trade allocation. A 10k-level exact market sweep took 32.2× the one-level time. A busy TCP event loop would hold up all following requests during that single sweep. First evaluate a best-price index with explicit removal and recreation tests, such as a heap plus live-level map or sorted prices. Check stale-key accumulation before adopting a heap.
2. **Registry copies and retained history.** Lookup by ID averages O(1) plus one detached record. Queue snapshots scale with live orders and prices. The orders property allocates a copy of every accepted order. OPEN filtering and formatting incur O(H + R) at H history and R resting records; permanent membership storage is O(H). A market-making client requesting frequent full snapshots would repeatedly copy inactive records. Consider a separate arrival-ordered live index or incremental depth updates and a documented historical retention policy. Preserve duplicate protection.
3. **Position-dependent cancellation.** The registry points to the exact order in average O(1), but deque membership and removal both scan from the front, O(K) at queue depth K. The tail penalty in the measured 10k queue is large compared with head removal. For frequent quote withdrawals, evaluate an ordered mapping keyed by ID or linked nodes with a location index. Measure extra storage, partial-fill priority and cleanup behavior before changing representation.

These runs cover a deterministic, single-threaded stock on one local machine. Price distribution, ID lengths, history mix, allocator state, power policy, scheduler activity and Python version affect the numbers. No networking, concurrency, persistence, multi-symbol routing or live feed was measured. No timing thresholds are imposed in CI.

## Regression and compatibility record

The short cases in test_stress.py add 18 checks, including hand-checked endpoint and quantity cases, both directions of priority, seeded mixed generation, an unfinished burst at a checkpoint, and the percentile convention. They impose no minimum speed. The full runner is separate from test discovery.

| Verification | Result |
|---|---|
| Exchange / repository | 305 / 317 passed, including the previous 287 / 299 |
| Official CLI byte comparisons | Main, empty, no_cross, fifo, levels, cancel and sweep all identical |
| Seeded invariants | 0–999, 100,000 events, zero violations |
| Differential order API | 0–1,999 at 100 events and 2,000–2,019 at 1,000 events, zero mismatches |
| Differential CLI | 100 files, 11,700 rows, raw stream and exit checks passed |
| Bounded enumeration | 134,748 / 134,748 verified transitions across the five declared profiles |
| Worksheet | SHA-256 unchanged, `6993a5f9488430aea870d300a6517d0cb3cc95b48517044df37e23fb11967992` |

For the API and fixture replays, use the previous campaign commands below. Run in a separate process from latency measurement. Use the virtual environment interpreter. Keep the local labs outside pytest discovery.

```powershell
python -m pytest exchange/tests -q
python -m pytest -q
python exchange/verify_fixtures.py research/labs/week1/Guide02
python exchange/randomized_runner.py --seed 0 --sequences 1000 --events 100 --profile all
python exchange/differential_runner.py --seeds 2000 --events 100
python exchange/differential_runner.py --seed 2000 --seeds 20 --events 1000
python exchange/differential_runner.py --cli-files 100
python exchange/exhaustive_runner.py --profile all
```

The recursive inventory includes 20 Python files (9 top-level, 10 direct tests and one nested support file). Excluding only the two new stress files gives 18, and excluding the two exhaustive files as well gives 16. The old count of 13 cannot be reproduced by that rule. No historical inventory establishes exactly which files were missed. Python 3.10 grammar parsing succeeded for all 20. Runtime testing on Python 3.10 remains pending CI. To repeat the recursive check:

```powershell
@'
import ast
from pathlib import Path
paths = sorted(Path("exchange").rglob("*.py"))
for path in paths:
    ast.parse(path.read_text(encoding="utf-8-sig"), feature_version=(3, 10))
    print(path.as_posix())
print(len(paths))
'@ | python -B -
```
