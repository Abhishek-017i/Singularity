# Phase 1C.4.9 - Integrated corporate-action advanced verification

**Outcome scope: offline synthetic mechanics.** The accepted historical action
inventory remains empty. No phase result certifies historical prices. All
notices, approvals, entitlement counts, certificates, sources, positions and
OHLCV in these tests are synthetic. The frozen calendar and security mappings
supply permissible keys and session membership. There was no market data
fetch, true historical-price adjustment, final export or historical identity
reconstruction. The blocked historical deliveries remain a separate decision.

## Interfaces and scope

| File | Role |
|---|---|
| [Integration suite](../tests/test_corporate_action_integration.py) | Permanent temporary-store regressions, receipt corruption, strict replay, relationship and security safeguards |
| [Verification runner](../tests/corporate_action_verification.py) | Deterministic offline differential and scale commands |
| [Independent ledger](../tests/support/reference_adjustments.py) | Extended test-only integer count ledger, family version oracle and canonical identifier specification |
| [Targeted mutants](../tests/corporate_action_mutations.py) | Numbered substitutions with clean control, fresh subprocesses and bounded time |
| [Source intake](../data_pipeline/corporate_action_sources.py) | Prevent labelled test material reaching production |
| [Parser](../data_pipeline/corporate_actions.py) | Ignore unpopulated notice aliases before checking for competing populated fields |
| [Research book](../data_pipeline/adjustments.py) | Limit complete-inventory attestation to explicitly marked test inputs |

The focused suite ran temporary, unmodified synthetic CSV and JSON bytes through
delivery, ingest, receipt validation, hashed object verification and ActionParser
replay with reviewed evidence keyed by receipt and ordinal. The actual historical
registry and exchange calendar validated symbol, ISIN, series, date and strict
availability. Original observations went to AdjustmentBook. Retrospective
reconciliation and strict snapshot selection ran inside the engine. Cases check
raw identity, ordinals, SHA-256, receipt links, evidence references, applied
versions, exact economics and independent coverage flags. No event parser or
adjustment method is replaced in the end-to-end path. Tests deliberately inject
filesystem faults and a missing optional dependency at their respective seams.

## Reproduced defects and safeguards

1. **CSV cancellation was column-order dependent.** In an export containing
   both cancellation and supersession columns, a valid cancellation supplied
   its parent and an empty supersession cell. The empty cell caused an
   ambiguous-parent error. The original, correction and withdrawal were
   treated as conflicting. Differential seed 1 in retrospective mode exposed
   this on the second issuer. The proper final result had no active term.
   The parser now discards blank and dash placeholders before alias collision
   checks. Two populated aliases still require quarantine. Original fields
   and their typed content hashes remain unchanged. The CSV and JSON tests
   replay the same family across successive cutoffs.
2. **Uncontained synthetic delivery.** With a temporary stand-in for the
   production destination, a synthetic source and fixture permission formerly
   produced a new receipt. The importer now checks the resolved target before
   initialization, locking or object creation. Reserved source/permission terms
   and test locator namespaces fail inside the store and descendants. The
   verification runner separately refuses to generate files anywhere inside
   the project raw directory. The destination tests redirect only to temporary
   locations. No test tries a write against the real raw store.
3. **A free-text assertion could certify historical absence.** An empty book
   with arbitrary proof text and unrelated provenance returned a verified
   no-action state. At this phase only the reserved fixture: or synthetic:
   proof namespace together with exclusively fixture-labelled raw evidence can
   exercise qualified coverage. Security, whole-interval and available-day
   checks still apply. A non-fixture or mixed-provenance vintage stays unknown.
   A verified synthetic inventory can exercise the zero-applicable-action branch.
   No authorized historical certification path exists. Labels prevent accidental
   misuse, not deliberate forgery. An independently authenticated inventory and
   provenance authority are still prerequisites for historical use.

The above are small local fixes to existing uncommitted implementations.
No approved identity rule or cross-ISIN link changed. No paid service or
market provider was added.

## Adversarial and temporal findings

| Challenge | Observed outcome |
|---|---|
| Invalid bytes, HTML, invalid dates, duplicate JSON keys, short CSV and bad provider checksum | Failure without replacing the previous valid replay |
| Envelope digest only, altered metadata with recomputed envelope, modified object, bytes changed between validation and replay | Rejected at independent integrity gates |
| Failure before manifest publication | Zero public receipts, matching orphan adopted on retry. Inconsistent orphan remains untouched and unpublished |
| Repeated body and simultaneous notices | Repeat ingestion idempotent. Shared bytes with separate receipt histories retain provenance. Replayed repeats contribute one winning leg. Distinct cash notices and meetings survive |
| Same-day split and bonus | Neither leg qualifies without a matching full version/basis review. Prior, future, wrong-security and dissenting reviews fail. The verified group retains both ordered references |
| Revisions, cancellation and postponement | Known correction changes the selected version. Cancellation removes the active leg. A postponement blocks obsolete terms. Same-day ties, orphan changes and unknown ordering remain unresolved |
| Unknown availability, future public evidence or future ex-session | Earlier PIT receives no contribution from hidden information. Date equality and the exclusive trading boundary were checked separately |
| Historical ticker and identity | Earlier LTI rows and LTIM on the valid successor span resolve under LTM. Current label, wrong historical pair and conflicting evidence cannot establish a binding |
| Quarantine and PIT | AFFLE, NAVA and VBL return blocked observations. ATGL's unavailable mapping stays blocked in strict PIT |
| Unsupported and conflicting economics | Cash, meetings, conflicting dedicated ratios and compound or ambiguous notices surface as review diagnostics. No silent factor for them |
| Exact units | Reversal, nonintegral quantities, products, zero volume and large factors stay exact. No adjusted input substitution. Raw object, price order, evidence and source coordinate retained |

## Independent differential computation

The ledger imports only standard-library modules. First draw integer share
counts, owner, original root, revision operation, publication evidence day and
trading day. Render those inputs as subjects for the real CSV/JSON intake.
The reference never reads parser terms, winners, registry results or production
factor tables. It independently encodes the specified notice and typed version
IDs for flat fixture rows, checks those IDs at replay, and solves visibility
and supersession using the generated claims. The ledger deduplicates versions
within a root, compares known publication order, handles cancellations, competing
same-day proposals and cash reviews, and independently derives expected leg
eligibility for each observation. It multiplies integer initial and final
counts separately and constructs exact rational results only at the end.

Seeds 0..999 alternate JSON and CSV. They include 1,000 independently replayed
deliveries, 500 per format, 9,600 notice occurrences, three active selection
slots plus one isolated control, 14 session dates and two modes per history.
Dates span September 2..19, 2024. A later test date falls beyond the vintage.
Counts come from the increment after an exact equality check for each real
result. The independent public projection includes state, coverage, ordered
root and version IDs, eligibility by boundary, ratios, unresolved root/version
pairs, reciprocal factors and all five exact values. It also verifies raw
object retention and policy cutoff. It does not independently certify real
listing histories. Ordering basis reviews, renames, provenance fields and
publication edge cases are separately exercised in permanent tests.

| Executed result | Count |
|---|---:|
| Retrospective | 56,000 |
| Strict PIT | 56,000 |
| Completed comparisons | 112,000 |
| Different projections after fix | 0 |
| Applied-leg occurrences | 51,227 |
| Blocked | 28,000 |
| Unresolved | 29,400 |
| Unknown inventory without another blocker | 33,600 |
| Synthetic reviewed with change | 10,838 |
| Synthetic reviewed without applicable change | 10,162 |

Elapsed 133.426 seconds for the complete run. SHA-256 of the ordered oracle-checked
projection stream (LF after each repr):
`c0ad06a6112549a6340a27331e583a54877a91e356b2c378adbe1dd423b5c0a5`.
The oracle is bounded to the generator's direct-root version grammar. Unsupported
free-form schemes require separate human decisions. Zero discrepancies in the
final campaign do not establish that the grammar captures all exchange practice.

## Targeted mutation campaign

Sixty deliberate, single-site substitutions. No generated equivalence padding.
The runner first checks a clean subprocess, requires unique anchors, compiles a
single replacement in memory, then runs a focused pytest selection in a fresh
interpreter without writing mutant files. Two workers maximum, 40-second timeout
per child, first failed test stops the child. Test-call failures have witnesses.
A compiler/anchor failure is invalid. Setup or collection failure, abnormal
process status or missing verdict is infrastructure error. Neither these nor
timeouts count as kills. The clean control passed in both passes.

| Scope | IDs | Killed | Survived | Confirmed equivalent | Invalid | Timeout | Infrastructure |
|---|---|---:|---:|---:|---:|---:|---:|
| Intake | S01..S15 | 14 | 1 | 0 | 0 | 0 | 0 |
| Parser | P16..P36 | 21 | 0 | 0 | 0 | 0 | 0 |
| Adjustments | A37..A60 | 24 | 0 | 0 | 0 | 0 | 0 |
| **Total** | **60 distinct** | **59** | **1** | **0** | **0** | **0** | **0** |

Final observed detection rate 59/60 (98.33%). First pass 183.13 seconds.
The bounded follow-up took 63.48 seconds for 12 selected cases, including
timing controls. Repeated trials do not increase the denominator.
Full substitution pairs are in the runner. The first pass identified gaps
around the outer manifest checksum (S02), a missing trailing optional CSV
cell (S10), denied permission references (S15), unseparated compound notices
(P19) and selection mismatch attribution (A52). Permanent tests now detect
each. For A52 the original second identity check also blocked the mislabeled
bar. The new test distinguishes an invalid universe label from a later
identifier failure. P28..P33 were also confirmed individually on replay.

**Survivor S07:** skips the early direct comparison of an orphan's bytes.
The original and variant both reject a corrupt unreferenced blob before
committing a receipt. A second independent digest check still blocks it.
The permanent orphan test checks refusal, unchanged bytes and empty verified
inventory. An observable difference may require a collision or external race.
We retain the earlier guard and leave the mutant classified as survived,
without claiming formal equivalence or counting an exception message as a kill.
No critical survivor demonstrated a factor, PIT, or integrity bypass.

## Synthetic scale and limits

A local temporary delivery contained four labelled synthetic notices for
each of the 60 approved selection slots. The session iterator uses the
1,240 frozen exchange dates. Slots outside an approved span get a negative
control with an invalid identifier. Inside spans the units and prices are
constant synthetic inputs. There is no underlying market observation, BE
scan or real event assertion. This explains why these diagnostic counts
differ from the historical audit. Both modes used the final session as the
basis. Strict mode used that same date as cutoff. Missing and late evidence
were injected. All 74,400 cells per view retained unknown coverage.

| View / event order | Build s | Stream s | Rows/s | Python peak bytes | Blocked | Other unknown | Legs |
|---|---:|---:|---:|---:|---:|---:|---:|
| Retrospective / forward | 0.0370 | 14.0584 | 5,292 | 535,834 | 10,499 | 63,901 | 127,782 |
| Strict PIT / forward | 0.0427 | 12.4944 | 5,954 | 470,269 | 11,731 | 62,669 | 37,587 |
| Strict PIT / reverse | 0.0311 | 12.5581 | 5,924 | 470,240 | 11,731 | 62,669 | 37,587 |

The retrospective reverse run also matched the forward digest, 74,400 cells
and 127,782 legs. Its index took 0.0273 s. The first measured stream in each
mode includes generator construction of observations, identity lookup, exact
reciprocity assertions and hashing. Reversing the same receipt-backed event
list for the second construction produced the same whole-output digest within
each policy. Reversing delivery byte order would legitimately change provenance.

- Retrospective: `26d95b04ad3922900f80711132ee31999535fe8e06d72b6a7862c955b0f98e8b`.
- Strict PIT: `cd045bc1562968bc7a0545253c61290f776fb37b6b31585359ac1991c2a22602`.

Digests use UTF-8 repr of each complete immutable output and LF in session,
slot order. Reproduction assumes matching runtime, configuration and serialization.
Peak is tracemalloc starting before construction, excluding imports and earlier
receipt preparation. Forward live allocation readings at 24,800 / 49,600 / 74,400
cells were 431,659 / 432,208 / 432,469 bytes retrospectively and
350,628 / 351,065 / 351,326 bytes in PIT. Output size increased threefold from
the first checkpoint with 810 and 698 extra live bytes respectively. This
supports bounded streaming under the tested policy, not a general RSS guarantee.
No per-session list was materialized. Concurrent CPU load affects timings.

Twenty repeated identical imports took 0.6349 seconds and left one manifest
receipt. The dense fixture reproduced an exact 2^500 share count. The 512-leg
2-for-1 chain hit the 512-bit limit (2^512 requires 513 bits) and was refused
before any result. There was no large-scale mutation sweep or market backfill.


## Coverage, CI and final regression

The final offline focused branch run of the four corporate-action files passed
**251 tests in 15.12 s**: 37 receipt checks, 112 parser checks, 55 engine
checks and 47 new permanent integration cases. The mutation children are not
counted in coverage or clean regression totals.

| Production module | Statements executed | Branches exercised | Partial branches | Combined |
|---|---:|---:|---:|---:|
| corporate_action_sources.py | 273/323 | 135/174 | 21 | 82.09% |
| corporate_actions.py | 467/467 | 242/242 | 0 | 100% |
| adjustments.py | 364/364 | 140/140 | 0 | 100% |
| Combined | 1,104/1,154 | 517/556 | 21 | 94.80% |

Total statement coverage 95.67%, branch coverage 92.99%. The source report
has 50 uncovered statements, including the optional successful PDF path,
CLI dispatch, inventory edge cases, and some path, schema and read-back errors.
The separate installed-reader smoke is outside these numbers. No production
branches were removed or excluded for this measurement.

The one full repository regression passed **549 tests and 53 subtests**
in 182.69 seconds on CPython 3.14.4. This matches 502 prior checks plus 47 new
ones. The integrated pytest file uses only synthetic deliveries in isolated
stores. The large differential and scale commands are explicit jobs outside
test discovery.

Python launcher inventory exposed Python 3.14 and 3.11. No Python 3.10
interpreter was found. Python 3.10 grammar checks passed on the three reviewed
pipeline modules, both runners, the integrated tests and the independent
ledger. This is not execution on 3.10. The existing CI targets Python 3.10.
Its normal workflow provisions dependencies using pip. A fully disconnected
runner would need a pre-provisioned environment or trusted local wheelhouse.

The separate [PDF pins](../../requirements-pdf.txt) still specify pypdf
7.3.1 and typing_extensions 4.16.0 below Python 3.11. Local wheel distribution
metadata declares Python >=3.10 for the former and >=3.9 for the latter.
The reader depends on typing_extensions >=4.0 below 3.11. Base environment:
reader absent, explicit error when PDF validation requires it, synthetic CSV
and JSON still work. In a separate one-process check the existing optional
local reader accepted a synthetic single-page document, replayed its checksum
and profile with zero action rows and rejected a damaged PDF. No evidence PDF,
package installation or dependency change was needed.

## Reproduction from the repository root

Use the project test environment. The commands below are separate verification
jobs. They need no network. Use temporary output outside the historical store
if you want to capture the printed JSON or mutation witnesses.

```powershell
$pythonExe = '.venv/Scripts/python.exe'
& $pythonExe -B -m pytest -p no:cacheprovider -q research/tests/test_corporate_action_integration.py
& $pythonExe -B -m research.tests.corporate_action_verification differential
& $pythonExe -B -m research.tests.corporate_action_verification stress
& $pythonExe -B -m research.tests.corporate_action_mutations
& $pythonExe -B -m research.tests.corporate_action_mutations --only 2 7 10 15 19 28 29 30 31 32 33 52

$run = Join-Path $env:TEMP 'singularity-phase49.coverage'
$modules = 'research.data_pipeline.corporate_action_sources,research.data_pipeline.corporate_actions,research.data_pipeline.adjustments'
& $pythonExe -B -m coverage run --data-file=$run --branch --source=$modules -m pytest -q -p no:cacheprovider research/tests/test_corporate_action_sources.py research/tests/test_corporate_actions.py research/tests/test_adjustments.py research/tests/test_corporate_action_integration.py
& $pythonExe -B -m coverage report --data-file=$run -m
& $pythonExe -B -m pytest -p no:cacheprovider -q research/tests tests --tb=short
```

One campaign on the final suite suffices for future reviews. The selective
list records the bounded investigation performed here. Each mutation line
reports its ID, outcome, witness or cause, and elapsed seconds. The campaign
requires the exact frozen source anchors. A moved anchor must be reviewed.
All-subprocess control success uses the runner's literal "survived" label
for index -1 and does not enter the 60-mutant denominator.

## Integrity and stopping point

Read-only post-regression checks matched all ten frozen SHA-256 entries in
the [identity checkpoint](historical_identity_resolution_report.md), the six
prior audit artifacts across the two ignored audit directories, and all
1,240 historical ZIP checksums in the frozen manifest. No historical adjustment,
new historical issuer observation or normalization rerun. The intake index
verifies zero authorized deliveries. The separate four pending items verify,
including the held body, receipt and profile. Prior parser test, adjustment
test and optional dependency hashes agree with their approved checkpoints.

The two safety guards and CSV correction intentionally change three
uncommitted module digests. The worktree also extends the independent test
ledger. The ledger preserves its initial arithmetic interface. Prior reports
describe their checkpoint versions. Current SHA-256 values below cover the
local worktree before line-ending conversion. They are not staged Git objects.


- research/data_pipeline/corporate_action_sources.py 56df928033b3fb5a0c295f6eb8daffefbc033e29004161a346bcf9a3b96c7068
- research/data_pipeline/corporate_actions.py f87dcf5c7dfdfd207f67c486294cc2b2c553525b1a313a42ee6cc24b026d8e3e
- research/data_pipeline/adjustments.py 896c475bdd1f5f89212a765e5bb5ab86cde3918c934b865bfd4d9833284a7526
- research/tests/test_corporate_action_integration.py 200bf88c7a957ca5e2466118aaa0435d6f9b0894418406afebc782550b44b51f
- research/tests/corporate_action_verification.py f1d237da338e1619df71ac1c3bfb4eb30eca6232b982e27550d1eaeb64e16405
- research/tests/corporate_action_mutations.py b9eb358e7504d7ec33bc8a3a11e97eb01b863100c9ce179d636890cd32906c1a
- research/tests/support/reference_adjustments.py 4f8c324cad09cdb60187afef45ca32c8969644c77cf98a9d342b92c2a9d04bd9

Checkpoint: research/data-pipeline ahead 20, HEAD unaltered at 9cc1ca1.
No index entries staged. The existing modified exchange README, earlier
untracked intake, parser, adjustment work and restricted untracked directory
remain in place. No restricted subtree was opened. Only the existing working
branch was used. No merge, push or switch. Stop here pending approval.
