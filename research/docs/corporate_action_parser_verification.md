# Phase 1C.4.7 - Corporate-action parser and validation

The output is an evidence ledger for review. The parser accepts local observations,
makes no network calls and never computes a price series, volume series or position.
All examples below are synthetic. [Acquisition](corporate_action_acquisition.md)
remains gated on authorized delivery. No held probe, issuer PDF or production
corporate-action history was used for this verification.

## Call sequence

Run with repository dependencies from the root. A standalone diagnostic:

```python
from datetime import date
from research.data_pipeline.corporate_actions import ActionParser, Evidence, candidates
from research.data_pipeline.corporate_action_sources import canonical, digest

parser = ActionParser()
row = dict(symbol="INFY", isin="INE009A01021", series="EQ",
           subject="Bonus 2:3", exDate="12-Sep-2024", caBroadcastDate=None)
review = Evidence(("synthetic:notice/page-1",), available_on=date(2024, 9, 10),
                  boundary=date(2024, 9, 12), confirmed=True)
event = parser.parse(row, source="synthetic", checksum=digest(canonical(row)),
                     ordinal=1, evidence=review)
assert event.ratio.numerator == 5 and event.ratio.denominator == 3
assert event.broadcast is None
assert not candidates([event], as_of=date(2024, 9, 11), parser=parser)
```

- `classify(subject, orientation=None)` returns frozen Terms with category,
  exact ratio if recognized, diagnostic and compound component labels.
- `ActionParser.parse` takes one original row, source namespace, source body
  checksum, one-based ordinal, optional receipt ID, intake column map, Evidence
  and optional cutoff. The synthetic example uses its fixture checksum. For
  real data use the original delivery hash and receipt via replay. Direct
  parse checks reference shape. It cannot authenticate an external attestation.
- `parser.replay(root, reviews=...)` uses the accepted offline store. It
  verifies receipts, reads CSV and JSON through the existing intake adapter
  and attaches external reviews by (receipt ID, one-based record number).
  No implicit use of held inputs or PDF text. An absent decision gives an
  observation reference only. Never supply approval from a prose classifier.
- `reconcile(observations)` returns a sorted retrospective audit with one
  result per occurrence. `snapshot(originals, cutoff, parser)` returns the
  eligible-time review set. `candidates(originals, as_of=cutoff, parser=parser)`
  returns only validated share terms in that snapshot. These diagnostics do
  not grant permission to trade or apply a factor. Supply the full original
  ledger, including negative notices. With a cutoff, replay already returns a
  reconciled snapshot. Do not feed that result into another replay.
- Direct parse with as_of can return None for an unobservable row. It is
  a single-row diagnostic. To evaluate a chain, retain the complete originals
  and use snapshot so an already known postponement can block the old date.

## Contracts and classification

The frozen Event contains provider ID, deterministic root and version IDs,
receipt, source SHA-256, ordinal, immutable raw mapping, historical symbol,
ISIN, security ID if resolved, series, original purpose, terms, separate
dates, evidence references, lifecycle state, predecessor, status and reasons.
The raw mapping is recursively copied into read-only mappings and tuples.
The original object bytes in the receipt store retain exact formatting,
including whitespace, extension fields and null markers. Canonical projection
does not write back to the source. Date-only syntax follows intake. Offset
timestamps with seconds are converted to the India calendar date. Naive
timestamps receive diagnostics. No intraday availability claim.

Conservative full-string English grammars, case and whitespace normalized for
classification only. A nominal value is parsed through Decimal into Fraction.
Share counts are integers. The output ratio always means total shares after
per original share. No float, inferred direction or observed market jump.

| Input | Interpretation | Exact ratio |
|---|---|---:|
| Face value split from Rs.10 to Rs.5 | Old nominal divided by new nominal | 2/1 |
| Face value split from Rs.5 to Rs.2 | Inverse of nominal-value change | 5/2 |
| Stock split 2:1 (new:old) | Directed share count | 2/1 |
| Stock split 1:2 old:new | Invert the explicitly directed pair | 2/1 |
| Consolidation from five old shares into one new share | One successor unit per five | 1/5 |
| Bonus 1:1, 3:1, 2:3 | Add the extra entitlement to the old holding | 2/1, 4/1, 5/3 |

A bare split ratio needs a reviewed orientation of new:old or old:new.
Contradictory statement and review directions fail. Bonus A:B means A extra
for B held. Bounds are 2,048 subject characters, six ASCII integer digits,
up to four decimal places for face values and 999,999 maximum term including
post-bonus quantity. One through ten are recognized in the old/new share
sentence. Dashes inside rupee notation do not separate events. Negative,
zero, unit, missing, unbalanced, conflicting, out-of-range, nonfinite,
scientific and unsupported grouped terms cannot pass automatically.
Additional dedicated ratio fields with unresolved semantics block selection.
The parser does not infer from faceVal alone or combine components.

Ordinary and special cash, rights, demerger, merger, capital reduction,
meetings, recognized other actions and unknown descriptions remain visible.
Multiple action clauses carry a component tuple and go to review as one
parent. There is no automatic child entitlement. Quarantined records can
retain parsed terms for diagnostics. Never use the presence of a ratio alone
as a decision. Unsupported templates require an explicit future rule and
independent review. Earlier schema and structural errors remain intake
failures, distinct from per-notice classification issues.

## Binding, time and relationship policy

1. The selected history diagnostics examine all spans. No assignment by
   current label. Require one compatible historical NSE EQ symbol/ISIN on
   the reviewed trading boundary, or use ex only for diagnostic lookup.
   IdentityRegistry enforces date validity, registry evidence and strict PIT
   on historical replay. Missing identifiers, competing hits, series mismatch,
   incorrect ISIN, missing ex, session/calendar issues, invalid dates and
   contradictory boundaries block candidacy. No date shifting or security
   repair. Preserve the source pair even on a conflict. AFFLE, NAVA and VBL
   stay quarantined including all four unresolved cross-ISIN links.
   The LTI/LTIM transition uses historical symbols. ATGL after its rename
   can resolve retrospectively but lacks strict historical evidence.
2. Distinguish announcement, publication, broadcast, ex, record, reviewed
   trading boundary and availability. No ex-to-effective inference, acquisition
   timestamp substitution or assumed listing date. A day reviewed in Evidence
   must cover all supporting evidence and the review decision under the chosen
   policy. The caller supplies only reviews actually knowable at the chosen
   vintage. A missing publication or broadcast stays null even when other
   evidence establishes an availability date. Contradictory release dates
   invalidate the claimed availability. Unknown availability alone permits
   retrospective inspection but never strict admission. A VALID event can
   still be ineligible for PIT.
3. PIT filters unavailable versions before comparing announcements. It
   enforces the observation and boundary dates and rechecks strict identity.
   A known future revision can stop an obsolete predecessor without making
   the new terms effective early. An unpublished later revision has no
   earlier effect. A record date can follow the ex-date. Calendar-day
   knowledge does not establish same-close execution. No model of trading
   suspension, positions or portfolio income is supplied.
4. Event root is a SHA-256 digest of source namespace and explicit root
   reference or notice ID. Without one the root is provisional and derived
   from the version. Version hashes include the typed raw content and source,
   sorting object keys while preserving list order and decimal values. Receipt
   and ordinal locate occurrences. The event ID does not depend on arrival
   order, local path, review clock or current ticker. A provisional root can
   change on correction. Require express reference to the original before
   linking it. Providers with reused identifiers need their own vetted namespace.
5. Exact repeats keep their coordinates. One deterministic representative
   remains and the rest carry duplicate status. Conflicting reviews block
   promotion. Different roots on one day survive. Multiple simultaneous share
   claims remain unresolved even with different roots. A separate cash notice
   remains a separate review item. No automatic cross-provider reconciliation.
6. Whole-notice revision and cancellation prefixes or explicit lifecycle tags
   identify changes. Reconciliation needs an original, direct root references
   or a consistent reused ID, compatible identity, strictly increasing known
   availability and no tied versions. Do not interpret file order, a revision
   number, a URL or a meeting withdrawal as sufficient proof. Isolate indirect
   references, orphan notices, invalid successors, after-cancellation changes
   and inconsistent announcements. Unknown-order changes cannot supersede
   earlier evidence retrospectively. A cancellation voids its linked version
   only. No delivery disappearance is interpreted as cancellation.

## Verification protocol

All tests use synthetic descriptions, fixture-only receipts and the approved
tracked registry/calendar. The local permission hold, identity raw archive,
normalization cache and approved audit outputs are not parser fixtures.
Run in the repository environment from the project root:

```powershell
$python = '.venv/Scripts/python.exe'
$run = Join-Path $env:TEMP 'singularity-corp47.coverage'
& $python -B -m coverage run --data-file=$run --branch --source=research.data_pipeline.corporate_actions -m pytest -q -p no:cacheprovider research/tests/test_corporate_actions.py
& $python -B -m coverage report --data-file=$run -m
& $python -B -m pytest -p no:cacheprovider -q research/tests tests --tb=short
```

| Check | Result |
|---|---|
| Focused module | 112 passed including four properties |
| Hypothesis, deterministic | 300 passing examples, zero failing or invalid examples |
| Independent comparison | 100 integer-unit ledgers and 100 integer nominal-value comparisons, zero discrepancies |
| Rejection properties | 50 signed/nonpositive and 50 oversized/unsupported cases |
| Parser-only coverage | 466 statements, 242 branches, zero missed, zero partial (100%) |
| Python 3.10 grammar | Both new Python files passed ast.parse with feature_version=(3, 10) |

Reference calculations count additional shares and compare integer products
against the returned fraction's numerator and denominator. For nominal changes,
construct decimal strings from integer minor units and verify the equality of
old and new nominal totals by integer cross-multiplication. Neither reference
uses parser helpers, floating point, a price change or another adjustment
engine. Unit, malformed and conflicting examples exercise the failure path.
The synthetic lifecycle fixtures check permutations, duplicates, contested
reviews, cancellations, later availability, postponements and blocked mappings.

The single post-change full regression passed **447 tests and 53 subtests**
in 188.31 seconds, including all 112 focused cases on top of the 335-test
baseline. Runtime: Python 3.14.4, pytest 9.2.0, Hypothesis 6.168.5 and coverage
7.16.2. Branch coverage applies to the parser file alone. No mutation campaign
or stress benchmark was executed.

### Read-only integrity checks

All ten frozen SHA-256 entries in the approved
[resolution report](historical_identity_resolution_report.md) matched after
regression, including exchange/README.md, the registry and its JSON, calendar,
universe, normalization, acquisition and BhavCopy manifest. Direct byte hashing
matched all 1,240 local archive digests. No historical resolution rerun.
The action intake manifest still holds zero accepted receipts. The separate
pending index and its three local byte digests verified. The circular remains
undelivered and the historical availability and quarantine decisions stand.

Local SHA-256 over checkpoint worktree bytes, before any Git line-ending conversion:

- research/data_pipeline/corporate_actions.py d18138d473f796a1ec7e2cd04ad7a39d2da6b63e49f32f014f27e107f535737b
- research/tests/test_corporate_actions.py 718447f9233c282e36f0d154b7ad531d512826fcc1cf91c7d0c736ea93bbb7ca
- requirements-pdf.txt be543c7ca3733b46d4c0097cbac7e5003296117f586c94e87c1e2ba0564741c9

## Optional evidence reader

The approved intake requires pypdf only for PDF imports and replay containing
PDF receipts. Local distribution metadata declares pypdf 7.3.1 requires
Python >=3.10 and typing_extensions >=4.0 below 3.11. The separate
[optional pins](../../requirements-pdf.txt) specify pypdf 7.3.1 and
typing_extensions 4.16.0 below 3.11. Both support Python 3.10 by metadata.
No install performed. The base repository environment lacks the reader.
Parser CI runs with tracked inputs, existing Hypothesis and coverage pins and
no reader or network. If PDF work is separately authorized, provision matching
approved wheels locally alongside the baseline dependencies. In an activated
environment use `python -m pip install --no-index --find-links wheelhouse -r requirements-pdf.txt`
only from a trusted offline wheel cache. Retain wheel hashes independently.
No paid subscription or user credentials are needed.

## Release limits

English fixture grammars and reviewer inputs remain uncalibrated on permitted
historical deliveries. Evidence references identify a decision, not a signature
or an independently verified entitlement. The synthetic checks do not establish
provider coverage, completeness, cross-ISIN continuity, or eligibility for a
point-in-time backtest. Actual Python 3.10 runtime testing and independent
review remain pending. No production adjustment, backfill or export is part
of this checkpoint.
