# Exact adjustment verification - Phase 1C.4.8

**Disposition: synthetic verification only.** No historical action window has been
certified. No sanctioned action backfill, price adjustment of a historical raw
dataset, institutional export or actual trading is claimed. This checkpoint
covers the new engine, [focused fixtures](../tests/test_adjustments.py) and
[separate unit ledger](../tests/support/reference_adjustments.py).
See the [design and contracts](adjustment_engine_design.md) for policy.

## Results

| Check | Observation |
|---|---|
| Focused pytest under branch instrumentation | 55 passed in 3.40 seconds |
| Hypothesis | 285 passing examples across five properties, zero failing and zero discarded examples |
| Cross-check | 65 generated six-action ledgers, 1,040 exact factor and OHLCV comparisons, zero mismatches |
| Engine module | 361 executable statements and 138 branch destinations, zero missed, zero partial, 100% combined |
| Full regression, once | 502 passed and 53 subtests passed in 175.13 seconds |
| Prior baseline | 447 tests and 53 subtests |
| Python 3.10 syntax | All three new Python files parsed with the 3.10 grammar |
| Runtime | Python 3.14.4, pytest 9.2.0, Hypothesis 6.168.5, coverage 7.16.2 |

Coverage is for research.data_pipeline.adjustments alone. Direct helper
checks exercise the defensive duplicate-root rejection and joint-review
guard when a selector gives no valid winner. Coverage percentages do not
establish absence of defects. Runtime testing on Python 3.10 is pending.

## How to reproduce offline

From the repository root in the installed test environment, keep coverage
data outside the project. Use a fresh temporary file for a separate run.

```powershell
$pythonExe = '.venv/Scripts/python.exe'
$run = Join-Path $env:TEMP 'singularity-adjustments.coverage'
& $pythonExe -B -m coverage run --data-file=$run --branch --source=research.data_pipeline.adjustments -m pytest -q -p no:cacheprovider research/tests/test_adjustments.py --tb=short --hypothesis-show-statistics
& $pythonExe -B -m coverage report --data-file=$run -m
& $pythonExe -B -m pytest -p no:cacheprovider -q research/tests tests --tb=short
```

No live events, authorization-held objects or exchange requests are needed.
The parser uses frozen public configuration keys as identifiers for wholly
synthetic arithmetic fixtures. Donor security names in unit tests are fixture
labels. The notices and prices are not historical issuer claims.

## Comparison evidence

| Permanent property | Examples | Check |
|---|---:|---|
| Unit conservation | 55 | Products for all four fields, exact inverse factors, nonnegative volume, unchanged raw data and range order |
| Composition | 55 | Three sequential changes, removal of the first at the boundary and a reverse split |
| Time windows | 55 | Cutoff before, at and after release and boundary. Future observation rejection. |
| Ordering | 55 | Shuffled components, duplicate notice, unrelated cash review, verified same-session composition |
| Independent ledger | 65 | Two securities, three boundaries per security, variable counts, absent or delayed historical evidence and both knowledge modes |

The test-only ledger imports only Fraction. It does not use the parser's
terms, winning candidate list, production products, index or date lookup.
The randomized fixture first specifies independent integer counts, then
constructs descriptions. The ledger loops directly over the count pairs
for each synthetic observation. It retains old and new totals separately
and computes a final rational for each expected field. No approximation
or tolerance. Each history evaluates two owners, four observation dates
and two knowledge policies. Thus 65 x 2 x 4 x 2 = 1,040 whole results,
each comparing both factors and the five values. These comparisons are
inside the 285 generated examples. Relationship adjudication is tested
separately through the real parser rather than inferred by the unit ledger.

| Manual case, open price 100, volume 7 | Expected adjusted open | Expected adjusted volume |
|---|---:|---:|
| 2 for 1 | 50 | 14 |
| 5 for 2 | 40 | 35/2 |
| Bonus 3:1 | 25 | 28 |
| Bonus 2:3 | 60 | 35/3 |
| 5 into 1 | 500 | 7/5 |
| 2 for 1 followed by bonus 3:1 | 25/2 | 56 |

## Focused findings

- One plus one bonus followed by three additional per one gives cumulative
  units 8, 4, 1 across the three intervals. Each ex-session excludes its own
  terms. Publication, record, availability and trading days are separate.
  No automatic movement of weekend boundaries.
- Day-level views reject invalid mode/date combinations and future raw
  observations. Postponement blocks an obsolete original. A later withdrawal
  changes subsequent knowledge snapshots only. Unknown time and tied versions
  cannot decide a correction chain. Exact duplicates retain a single applied root.
- Joint review covers the complete approved set only. Missing, competing,
  premature or stale evidence blocks the group. A version change invalidates
  a previous ordered-leg attestation.
- Historical label and ISIN reuse, malformed IDs, changes in issuer symbol,
  isolated histories, unknown successor evidence and cross-security attempts
  were exercised with the approved registry. No factor passes to a different
  resolved security. No event can authorize an identity replacement.
- Unknown vs explicitly reviewed coverage, dividends and unsupported actions,
  incomplete terms, source row adapter, provenance immutability and accidental
  repeated adjustment all have fixed regression examples. Research outputs
  and their directly reused OHLCV tuple are refused as engine inputs.
- Zero volume is preserved. Fractional volume remains rational. A tiny
  ambient decimal precision and inexact trap do not change internal results.
  Large terms exercise the bounded chain and stream count guards. Errors
  abort the vintage before a partial factor can be published.

## Modest performance smoke

One local strict PIT stream on Python 3.14.4, with allocation tracing enabled.
Use the first 200 approved 2024 sessions (January 1 to October 18) and the
first 20 unblocked slots with one span covering that window. Generate nine
synthetic 1:1 bonuses per slot at zero-based session offsets 20,40,...,180,
all confirmed and known on the first session. Give each a unique source ID.
Set both horizon and as_of to the last session. Generate one synthetic EQ
tuple (100,125,75,110,7) per slot per session. This uses only fixture data
and trading-calendar labels. Exclude notice parsing and fixture preparation
from timing. Start tracemalloc before the constructor. Time construction and
then consume the generator, checking reciprocal factors and summing leg counts.
Keep no list of result rows.

| Measurement | Value |
|---|---:|
| Notices / streamed bars | 180 / 4,000 |
| Applied-leg occurrences | 18,000 |
| Index build | 0.0427 s |
| Streaming incl. synthetic row creation and checks | 0.4154 s |
| Observed throughput | 9,630 bars/s |
| Peak Python allocations under tracing | 513,739 bytes |

The allocation sample excludes earlier imports and prebuilt observations.
It is not process RSS, a sustained performance target or a stress study.

## Integrity and stopping point

SHA-256 verification matched ten frozen worktree entries from the historical
identity resolution report and all six checkpoints in the two existing
ignored audit directories. All 1,240 local ZIPs matched the unchanged archive
manifest. The parser, permanent parser tests and optional PDF pins matched
the prior verification ledger. The intake still verified zero accepted
receipts and four pending entries. No edits to the frozen identity or
BhavCopy inputs, pending evidence, exchange README or historical audit files.
No historical audit replay, mutation run, stress campaign, price export,
staging or commit was performed.

The smoke and tests address software mechanics only. Actual terms, venue
continuity, dated disclosure evidence, independently certified inventories
and same-day basis attestations still need authorized evidence and review.
Stop here for approval before the next phase.
