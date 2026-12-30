# Phase 1C.4.8 - Exact research adjustment views

This phase constructs synthetic research views only. The [intake checkpoint](corporate_action_acquisition.md)
has zero authorized historical receipts. The [parser](corporate_action_parser_verification.md)
owns the subject grammar, evidence normalization and event relationships.
Coverage, identity and economics are separate decisions. No network access,
market-price ingestion, execution, position adjustment or export occurs here.

## Public interface

Import from research.data_pipeline.adjustments. Build a separate AdjustmentBook
for each mode, information vintage and trading basis. Supply the full set of
original parser Event observations, including negative and unsupported notices.
The default registry and exchange calendar come from ActionParser. The book
does not accept a custom identity dictionary. It consumes the notice stream once
and builds its index before returning any bar.

```python
from datetime import date
from research.data_pipeline.adjustments import AdjustmentBook, Mode

basis = date(2024, 9, 12)
retro = AdjustmentBook([], mode=Mode.RETROSPECTIVE, horizon=basis, as_of=None)
pit = AdjustmentBook([], mode=Mode.PIT, horizon=basis, as_of=basis)
```

Both examples intentionally have unknown coverage. No evidence here certifies
any real history. The construction inputs are trusted parser outputs and
external decisions. The book validates their consistency but cannot verify
signatures or confer source rights. Only use receipts and reviews vetted for
the intended study.

| Interface | Contract |
|---|---|
| Provenance(archive, sha256, row, evidence) | Immutable source name, lowercase SHA-256, positive ordinal and identity references. |
| RawBar(security_id, historical_symbol, historical_isin, universe_ticker, trading_date, ohlcv, provenance, series="EQ") | One approved, unadjusted EQ observation. A direct caller supplies the provenance. The engine revalidates the historical identity. |
| RawBar.from_cell(cell, mode=...) | Reads one resolved historical audit cell, isolates the single EQ row and retains archive/row and evidence IDs. A BE-only, missing or unresolved cell fails before use. |
| AdjustmentBook(events, mode=..., horizon=..., as_of=..., coverage=(), reviews=()) | A fixed-vintage snapshot. Supply original observations, never a filtered winners-only feed or a pre-reconciled ledger. |
| book.adjust(raw) | One immutable ResearchBar carrying the original raw object. |
| book.stream(iterable) | Single forward pass over arbitrary row order. Stop on invalid input. A rejected row cannot become a future observation in a result. |
| book.unassigned | Visible notices with no possible selection slot. Conservatively warn the unresolved partition. |
| display(value, precision=..., rounding=...) | Explicit rational-to-Decimal display, precision 1 through 100 significant digits and a named decimal rounding constant. |

The direct input uses positive, finite exact O/H/L/C within the reported
low/high range, nonnegative whole raw units and no unsupported series.
Use int, Decimal or Fraction. Float, bool, NaN, infinity, mutable arrays,
malformed sources and inconsistent ranges are rejected. Keep the original
tuple, including the original decimal scale. The research output uses a distinct
immutable tuple type. Sending an adjusted result or its research tuple back as
raw fails. Deliberately relabelled data cannot be detected by arithmetic alone.
Authenticate the original archive outside this module. Replay always starts
from its original bytes.

## Trading clock and knowledge clock

All decision cutoffs are exchange calendar days, with the approved day-level
knowledge policy. The basis H must be a trading session. The observation t
must be a trading session with t <= H. The parser stores the announcement,
publication, broadcast, record, ex, separately reviewed trading boundary B
and availability. Keep their distinct meanings. A record date, an issuer
announcement or the first later EQ print cannot independently establish B.

- Retrospective mode requires as_of=None. Reconcile the complete supplied
  research vintage using the parser's reconcile. Apply only eligible winning
  observations with B <= H. Corrections or withdrawals in this research
  vintage may restate earlier terms. A confirmed original may have unknown
  historical availability. A sequence of versions without order is unresolved.
- Strict PIT requires a date K with H <= K. Use snapshot on original events.
  Exclude unknown and later availability, later publication, announcement and
  dissemination before reconciling the remaining versions. Identity binding
  uses strict as_of=K. The chronology supports corrections known by K for an
  earlier basis H. Pin H=K for a single session-close simulation. To replay
  consecutive knowledge dates, construct separate books. An announcement
  alone contributes no pre-effective change. A known postponement can block
  the predecessor while the replacement remains future-dated.
- A future bar fails closed. A PIT stream should be upstream-filtered to
  t <= H. Unknown or future observations suppressed by snapshot cannot even
  supply retrospective diagnostic IDs in an earlier view. Inspect a separate
  retrospective ledger for quality issues. Knowledge inputs must include review
  time and all dependencies. An unavailable correction cannot establish order.
  The reviewed availability is independent of file time and record-date labels.
- The default boundary policy permits only a parser-confirmed, matched ex-date
  and effective session that the frozen exchange calendar recognizes. A
  weekend, holiday or disagreement requires new adjudicated evidence. This
  engine never rolls notices forward implicitly, even when an EQ observation
  is absent on the ex-session. No manual override of a quarantined notice.
  There is no intraday execution claim.

## Security gates

For each event recheck NSE EQ at its verified boundary. For each observation
recheck the actual symbol and ISIN on that day through the approved registry.
The stable resolved ID must match the selected slot. The universe label must
also agree on input. No use of the current symbol as an identity shortcut.
Candidate matches can receive warnings only. Security factors are isolated by
stable ID. LTI and LTIM can denote the approved LTM history in their own
intervals. ATGL's post-rename interval remains unavailable in strict PIT.
Its predecessor remains independently valid. AFFLE, NAVA and VBL remain
entirely blocked across their four unverified ISIN edges. Neither an event
notice nor a same-day certificate can approve an identity transition.

## Economic and version gates

Only parser-validated splits, reverse splits or consolidations, and bonus
terms qualify. Retain evidence and refer back to the original parser ledger
for the full notice chain. Exact duplicates retain one representative.
Superseded and cancelled notices contribute no terms. A valid revision
replaces its predecessor. Tied versions, unknown ordering, orphans, ambiguous
relationships and contradictory evidence cannot supply a factor. Group
versions before horizon filtering. Never resurrect an earlier date just
because a correction moves the boundary outside the current basis.

Simultaneous share changes need a separate SameDayReview. This is an external
attestation of independent legs and the legal basis on which each is stated.
The ordered_legs tuple contains exact (event_id, version_id, Fraction) triples.
The attestation binds one stable ID, one boundary and the entire live set,
with an evidence reference and a knowable date. Require one unique review
matching all roots exactly and available after or on each leg's knowledge
date. PIT also requires review availability by K. Duplicate copies of one
review agree. Stale versions, competing reviews, changed ratios, unexplained
legs or reviews made before their inputs fail closed.

Only the isolated same-day relationship diagnostic is reviewable here.
Every affected original notice family is replayed separately using the same
parser policy. Each must have exactly one approved winner matching the
reviewed version. Every winner must independently pass its identity and
boundary checks. The whole group passes or the whole group is withheld.
Two notices for equal ratios do not establish independence. Require explicit
evidence of different entitlements. If one bonus references the pre-split
base instead of the post-split base, a sequential-unit review is invalid.
Hold the case for separate economic analysis. The book does not derive an
alternative composite or silently impose arithmetic on an original-base claim.

## Exact factors and worked cases

For one owner let q be total resulting shares per existing share. Multiply
eligible legs for t < B <= H exactly once. With Q their product the historical
research price factor P is 1/Q and equivalent volume factor V is Q.
Scale each open, high, low and close by P and volume by V. The empty product
equals one. Row date B excludes that action, including all its simultaneous
legs, while any later action can still apply.

| Example | Q | P | Old open 100 becomes | Old quantity 7 becomes |
|---|---:|---:|---:|---:|
| Two-for-one split | 2 | 1/2 | 50 | 14 |
| Five-for-two split | 5/2 | 2/5 | 40 | 35/2 |
| Three additional per one | 4 | 1/4 | 25 | 28 |
| Two additional per three | 5/3 | 3/5 | 60 | 35/3 |
| Five old into one | 1/5 | 5 | 500 | 7/5 |
| Two-for-one followed by three additional per one | 8 | 1/8 | 25/2 | 56 |

The last example has Q=4 between boundaries and Q=1 on the last boundary.
A verified share change still appears in the applied list even if a later
inverse change returns the product to one. Positive scaling preserves OHLC
order and each exact price-times-quantity product, including when volume is
zero. This algebraic invariant does not measure actual exchange turnover.

The engine uses Fraction throughout factor composition and bar calculation.
Decimal input is converted exactly. Decimal display uses an isolated context
and an explicit precision and rounding direction. Equivalent quantities can
be fractional. Do not infer lot counts, deliverable entitlements or cash in
lieu. Never write rounded values back into the source or reuse a display
value in another adjustment. Downstream schemas should carry exact signed
integer numerator and positive denominator per value, a unit convention and
a rounding disclosure for display-only projections. Reject incompatible
integer widths. Do not silently cast to float or truncate the denominator.

## Result and review contract

ResearchBar.raw retains the exact RawBar with source metadata. adjusted_ohlcv
has open, high, low, close and volume as Fractions. price_factor and
volume_factor describe the view. applied is ordered by boundary then verified
same-day order, with root and winning version IDs, ratio, category, availability,
source checksum, receipt coordinate, evidence and relationship reference.
event_ids is a convenience projection. mode, horizon, as_of, status, reasons,
issues, coverage and coverage_refs travel with each view.

| State | Meaning |
|---|---|
| BLOCKED | Preserve the submitted row as evidence only. No research prices, volume or factors. |
| PARTIAL | Outstanding diagnostics, possibly with known share factors. Never infer a continuous clean history. |
| UNVERIFIED | Missing inventory attestation. Known eligible legs may be present. |
| ADJUSTED | At least one approved applicable leg with attested coverage and no open findings. |
| NO_ACTION | Attested scope and no applicable leg or open finding for this row and basis. |

CoverageProof is a separately reviewed, security-specific assertion of
all-category inventory for a closed interval. Require one consolidated
attestation per slot, covering t through H. Attestation cannot predate its
own interval end. In PIT it must also be available by K and refer to that
knowledge vintage. Never generate one from event count, a file hash, a
successful request or a gap-free manifest. These are trusted inputs and
the caller must independently audit their truth. Unknown timing cannot support
a historical completeness claim. The current store cannot supply such proofs.

Known material non-share events, ambiguous descriptions and open diagnostics
are review findings, including dividends, rights and reorganizations. Warnings
are conservative at the whole issuer/vintage level, including on later rows.
A notice outside all candidate slots creates an inventory-wide warning.
A blocked row carries only its own identity diagnostics. Coverage completeness
and economic resolution are orthogonal, so a proved inventory with a known
unresolved action remains PARTIAL. No dividend reinvestment, structural
continuity inference or entitlement allocation.

## Complexity, limits and downstream use

Cap each input iterable (notices, attestations, relationship reviews) at 4,096
records and each joint review at 16 legs. Raw exact values must fit 256 bits
per reduced numerator and denominator. Decimal input additionally permits
up to 70 digits and absolute exponent 70. Every suffix numerator and
denominator must fit 512 bits. Reject the vintage on overflow even when
later cross-cancellation would reduce a larger suffix. Materialized products
are bounded by 768 bits per limb. The optional display precision is 1..100
significant digits. There is no fallback to rounded arithmetic.

For a fixed vintage with E observations the parser resolves and sorts the
ledger once, with additional disjoint family checks for simultaneous claims.
The approved registry is finite. Stable sorting plus a reverse suffix pass
costs O(E log E) time and O(E) factor storage under the caps. Each raw row
costs a registry lookup and O(log n) boundary search for n actions on that
security. Copying k applied evidence entries and m diagnostics costs O(k+m).
The single-pass stream never accumulates raw history. The caller controls
whether to retain the returned views. Abort consumption on validation errors.

Raw EQ observations remain the execution-model inputs. Research views support
feature construction only. Use raw prices, cash, share inventory and separate
corporate-action bookkeeping for execution simulation. A terminal-basis
research series can encode future splits relative to a historical signal.
It must never be substituted for a historical PIT snapshot. Current-universe
survivorship, data rights and disclosure granularity remain limitations.
Implementation stops before any export, adjustment of historical production
records or corporate-action portfolio accounting.
