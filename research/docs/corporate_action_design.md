# Phase 1C.4.5 - Corporate-action sources and adjustment design

**Decision: keep the NSE calendar as a discovery source. Historical completeness,
collection permission and version history remain open.** No factor is authorized
by this investigation. The initial proposed allowlist is pure subdivisions,
consolidations and bonus shares. No total-return calculation or export.

## 1. Field investigation

One read-only application request with default redirect handling and no retries. [Requested URL](https://www.nseindia.com/api/corporates-corporateActions?index=equities&from_date=12-09-2024&to_date=12-09-2024).
The client reported a final URL on www.nseindia.in with the same path and
parameters. It used Accept application/json and an identifying research user
agent, no referrer, login, warmup, token, prior cookies or persistent session.
HTTP 200 returned JSON (10,823 bytes) and set a cookie. A cold GET worked
once. Requirements for other windows, clients or subsequent calls are unknown.

The [NSE website terms, item 9](https://www.nseindia.com/static/nse-terms-of-use)
prohibit automated collection. Direct probing stopped at that point. Disable
scheduled retrieval until a permitted channel and usage rights are established.
Use authorized local snapshots or an approved exchange delivery method. No
attempts to defeat challenges, vary identities or rotate addresses. No numeric
rate quota was established. A CSV option on the [official UI](https://www.nseindia.com/companies-listing/corporate-filings-actions)
does not grant automation rights or guarantee a stable API contract.

Ignored directory `research/data/raw/corporate_actions/` contains
`vbl-day.json` (request, final URL, sampled headers and capture clock),
`vbl-day.body` (exact response bytes) and `vbl-day.profile.json` (counts and
one-based example positions). Body SHA-256
`c05173e3cdafc0129320a22273219e8045e1db7dfaf36afc1f6242d7042e48d7`.
Use the recorded UTC clock only as a local probe label. This is acquisition metadata,
never historical publication evidence. To audit offline, hash the body first,
decode as UTF-8 JSON, compare key sets, count null/blank/dash per key, then
group by the keys below. Preserve raw strings before any normalization.

### Observed wire contract

Bare array of 35 objects, each with the same 14 keys. No envelope, cursor,
document identifier, explicit action code, numerical ratio or revision state.
The recorded header subset is limited. Absence of pagination metadata in the body cannot rule out response caps.

| Keys | Actual values and meaning |
|---|---|
| symbol, comp, series, isin | Strings. 35 EQ, 31 unique ISINs, no empty ISIN. Company text includes internal extra spaces. No claim that all series or old symbols are available. |
| subject | Free text. 21 AGM alone, seven AGM plus dividend, five standalone dividends, one bonus and one subdivision. |
| faceVal | Numeric text. VBL has "2" even though the subject starts from five. Do not use it alone to infer terms. |
| exDate, recDate | English DD-Mmm-YYYY strings. All 35 ex-dates 12-Sep-2024. Seven matching record days, 28 literal hyphens. |
| bcStartDate, bcEndDate | Book closure, 28 populated pairs and seven hyphen pairs. SPIC AGM spans Sep 13-19. |
| ndStartDate, ndEndDate, ind | All hyphens. Keep opaque when semantics are undocumented. |
| caBroadcastDate | JSON null in all 35. No separate publication timestamp observed. |

Illustrative projection from row 16:

```json
{"symbol":"BIGBLOC","series":"EQ","isin":"INE412U01017","subject":"Bonus 1:1","faceVal":"2","exDate":"12-Sep-2024","recDate":"12-Sep-2024","caBroadcastDate":null}
```

All 35 full objects distinct. Grouping by symbol, series, ISIN and ex-date
leaves 31 keys. SPIC, BHARATRAS, ELDEHSG and GULPOLY each have a separate
meeting and dividend. Including subject restores 35. Equal amounts across
issuers also occur. Neither day nor subject uniquely identifies an event.

### Coverage verdict

| Year | Historical evidence available to design | Endpoint coverage established |
|---|---|---|
| 2021 | AFFLE subdivision and effective/record distinction | Untested |
| 2022 | IOC bonus with different ex and record dates | Untested |
| 2023 | HDFC amalgamation and Reliance spin-off | Untested |
| 2024 | VBL split, BIGBLOC bonus, SPIC dividend and AGM | One equal-bound day only |
| 2025 | Vertoz consolidation and TCS special dividend | Untested |

Only the inclusive single-day case is confirmed. All returned ex-dates fit
that day despite later book closures. This cannot distinguish all filter
semantics. Earliest retained date, maximum range, pagination, ordering, caps,
silent omissions, null ISIN frequency elsewhere, historical rename handling,
revisions and cancellations in this feed remain unknown. No previous probe
was counted as a fresh observation. Never treat empty arrays or 200 as proof.

If authorized later, use a bounded plan agreed with the provider: one known
positive per year, then one adjacent pair and its union, plus a dense window
with independently counted notices. Compare multisets and follow documented
continuations. Test inclusive boundaries, non-EQ rows, changed symbols, a known
withdrawal and a corrected date. Compare with the exchange export and circular
inventory, including events with no ex-date. Equal counts can conceal shared
omissions. Require date/issuer reconciliation and explicit open gaps. Do not
probe for a throttling threshold.

For an authorized offline comparison over delivered data, build one coverage
row per expected trading session plus a separate undated/non-session bucket.
Track counts by series, unique class, normalized event, status, conflicting
dates and stale identifier. Verify 1,240 distinct expected dates independently
of action count. Empty verified dates need affirmative delivery metadata.
Coverage of the trading calendar is not coverage of the event ledger.

## 2. Evidence and classification

Source priority depends on the fact. Use NSE cash trading notices for venue
boundaries, issuer filings for entitlements and later corrections, and official
depository or exchange links for exact ISIN replacement. BSE notices provide
cross-checks on the same class. A BSE date cannot set the NSE boundary.
An issuer copy on two hosts is one evidence family. PDFs require preserving
the number, department, date, section/page, scope, all amendments and byte
digest. Subjects below are observed examples or summaries of filing terms.
Only the sample rows are asserted to be literal endpoint descriptions.

| Class and real evidence | Required fields, identity and handling |
|---|---|
| Split, row 32 VBL, face value INR 5 to 2 | Parse directed old/new face value and confirm shares per old, paid-up class, ex-session and both identity legs. Conditional eligibility only. [VBL issuer notice](https://www.varunbeverages.com/wp-content/uploads/2024/09/Intimation_RecordDate_Split-1.pdf) fixes the record date. [NSE CML63833](https://nsearchives.nseindia.com/content/circulars/CML63833.pdf) fixes the trading date and new ISIN. Quarantine applies. |
| Consolidation, Vertoz, ten INR 1 shares into one INR 10 | Confirm old shares surrendered, new quantity, fractions and any suspension. [Issuer report](https://nsearchives.nseindia.com/annual_reports/AR_31800_VERTOZ_2024_2025_A_18147264_08092025192828.pdf#page=14) and [NSE CML69016](https://nsearchives.nseindia.com/content/circulars/CML69016.pdf) distinguish approval and July 11, 2025 BE resumption. Conditional only with verified continuing class and boundary. BE stays excluded. |
| Bonus, BIGBLOC row 16, Bonus 1:1 | Confirm additional fully paid shares per existing share of same class, entitlement basis and ex-date. [IOC circular](https://nsearchives.nseindia.com/content/circulars/FAOP52803.pdf) illustrates one extra per two, ex June 30 and record July 1, 2022. Derivative contract terms are corroboration only. Conditional. |
| Ordinary cash, SPIC row 6 INR 1.50 per share | Bind entitlement class, currency, amount, gross/net, approval, ex, record and pay dates. Retain cash leg for review. No share multiplier. |
| Special cash, [TCS filing](https://nsearchives.nseindia.com/corporate/TCS_CORPCS_09012025161251_SE_Letter-_financialssigned.pdf), January 2025 | Separate INR 66 special and INR 10 interim components for the same share. Check payment and withholding terms. Flag material cash gap. No automatic cash adjustment. |
| Rights, [Bharti Airtel 2021 allotment](https://nsearchives.nseindia.com/corporate/BHARTIARTL_01112021105319_STXIntimationBasisOfAllotment.pdf) | INR 535 partly paid rights. Need ratio, application instalment, calls, entitlement ISIN, expiry, exercise or disposal, market inputs and funding. Separate parent, rights and partly paid legs. Manual. |
| Demerger, [Reliance/Jio Financial, July 2023](https://nsearchives.nseindia.com/web/sites/default/files/2023-08/PR_cc_17072023.pdf) | Parent survives and child trades separately. Need sanctioned scheme, entitlement, price discovery, cost allocation and actual child listing. Index treatment is context only. Quarantine affected return boundary. |
| Merger, [HDFC Bank allotment](https://nsearchives.nseindia.com/corporate/HDFCBANK_14072023103007_SEIntimationforEquitysharesandWarrants140723.pdf) | 42 bank shares per 25 HDFC shares, July 13, 2023 record. Separate absorbed and surviving IDs, effective date, cash, warrants and fractional treatment. Never splice prices by exchange ratio. |
| Capital reduction, [Tata Motors A ordinary cancellation](https://nsearchives.nseindia.com/corporate/TATAMOTORS_02092024162805_NSEBSELETTER.pdf), 2024 | Identify extinguished class, surviving ordinary class, scheme terms, payout and tax. Block generic consolidation inference and require class-specific review. |
| Revision, [SOLEX filing](https://nsearchives.nseindia.com/corporate/SOLEX_12092024163242_Intimation_of_Revised_record_date.pdf) | September 2024 bonus 1:4 record moved from 13th to 20th subject to approval. Retain both versions against one event. Reverify ex and final sanction. |
| Withdrawal, [EASTSILK](https://nsearchives.nseindia.com/corporate/EASTSILK_03122024121606_Cancellation_of_record_date.pdf) | December 6, 2024 write-off record date withdrawn December 3. Void the date only. [Godrej Consumer](https://nsearchives.nseindia.com/corporate/GODREJCP_14052020101953_SE_cancellation_of_record_date.pdf) illustrates a board declining a dividend and cancelling dates in 2020, outside the window. Verify cancellation scope before reversing anything. |
| Unknown or compound, SJVN row 4 | AGM plus INR 0.65 dividend. Split into meeting and cash children sharing one citation. Reject unknown residual text or partial ratio parse to review. No genuinely opaque subject appeared in this sample. A meeting alone has no factor. |

[BSE notice 20250319-43 attached to the issuer filing](https://www.bseindia.com/xml-data/corpfiling/AttachHis/7166e474-2db1-43de-b351-0798a0bed8a1.pdf#page=2)
identifies Shukra Pharmaceuticals code 524632, new INE551C01044, INR 10 to 1
and trading from March 21, 2025. It references an earlier notice. Follow the
chain and check both ISINs. A new-ISIN-only notice leaves one side open.
[Affle issuer notification](https://nsearchives.nseindia.com/corporate/AFFLE_24092021101121_IntimationofRecorddate.pdf)
specifies October 8, 2021 record. The existing [evidence ledger](historical_identity_evidence_report.md)
records October 7 as NSE effective and October 8 as first new ISIN. Preserve
the discrepancy and hold the history.

[Yahoo VBL.NS statistics](https://finance.yahoo.com/quote/VBL.NS/key-statistics/)
reported 5:2 on September 12, 2024 in indexed results. This is a useful
independent display check, with potential shared upstream data. Latest split
statistics cannot validate earlier completeness. If available compare individual
split markers in [history](https://finance.yahoo.com/quote/VBL.NS/history/) by
venue, historical listing, local date and ratio direction. No Yahoo bulk history
was obtained. [Yahoo adjusted close](https://in.help.yahoo.com/kb/adjusted-close-sln28256.html)
incorporates splits and distributions. Treat even displayed close as potentially
split-scaled. Never infer raw NSE OHLCV, execution levels, authoritative publication
or exact ISIN continuity from vendor prices. A missing marker is inconclusive.

### Minimal checks before classifying

Row 6 is a separate cash disclosure from row 7 despite matching identity
and ex-date. Rows 4 and 32 respectively require multiple clauses and an
identifier conflict check. Use fully anchored grammars for a pure face-value
change, a count of new shares per existing holding or a bonus entitlement.
Require untranslated original text alongside normalized tokens. Check for
exceptions and superseding notices before treating any ratio as final.
Only discover and queue events at this phase.

## 3. Event ledger and joins

Proposed logical schema, version 1. Use ISO dates in Asia/Kolkata for sessions,
UTC instants with original timezone text for dissemination and intake. Store
nullable values with a reason (dash, empty, absent, explicit null, invalid,
withheld). Retain raw payload and unknown fields for every outcome.

| Relation | Columns and constraints |
|---|---|
| snapshot | snapshot_id, source, venue, retrieval_id, body_sha256, locator, byte_count, content_type, acquired_utc, source_clock, request_key, parser_version, permission_reference |
| observation | snapshot_id + ordinal or PDF page/table, raw_row_digest, source_notice_id, source_url, reported_symbol, reported_isin, reported_name, reported_series, indicator, face_value_text, subject_verbatim, raw_dates, schema_fingerprint |
| event | event_id, issuer_key, class_key, venue, original_notice_anchor, component_key, parent_group, category, mapping_state |
| version | event_id, version_digest, predecessor_version, status (proposed, conditional, confirmed, revised, withdrawn, cancelled, disputed), decision_scope, terms_hash, parse_rule, review_reason, reviewer, decision_time, evidence_refs[] |
| terms and legs | leg_id, event_id, class, predecessor and successor identifiers, old_qty, new_qty, bonus_extra, basis_qty, old/new nominal Decimal, currency, amount_per_unit, subscription and fraction rules, optional related security, adjustment_allowed |
| timing | announcement_date, board_date, publication_at, broadcast_raw, first_seen_at, ex_date, record_date, closure and no-delivery intervals, scheme_effective_date, first_ex_session, last_cum_session, first_successor_observation, credit_date, payment_date, basis and confidence for each |
| binding | event_version, security_id nullable, selection_slot, historical pair on each side, calendar and registry hashes, policy, decision_cutoff, verified_from, verified_to, link_evidence, reason, review_state |
| decision | snapshot_set_digest, event_id, version, policy, cutoff, basis_session, eligible, rational price and volume numerator/denominator, included components, blockers, coverage_state, computation_version |

Use unsigned positive integer terms with explicit direction. Preserve original
numerals, face units, currencies and denominators. Interpret dashes as missing,
never as zero. Parse English month tokens strictly and reject impossible dates.
Do not coerce weekends to Mondays. An ISIN format/check-digit pass only verifies
syntax. Split multi-purpose text into independently adjudicated components,
keeping the parent for atomic review. Reject unsupported clauses, provisional
board language, conflicting ratio directions, nonpositive terms and approximate
ratios. A slash inside rupee notation is part of a quantity.

### Identity gate

1. Retrieve candidate intervals by historical pair, venue, class, series and
   relevant dates across the full window, including old listings and all
   isolated spans. Current labels only index output slots. A stale symbol or
   missing ISIN starts an evidence case, never a guessed join. Confirm against
   the last valid predecessor and first valid successor intervals separately.
2. Resolve each actual observation with the approved IdentityRegistry.resolve
   and its own symbol, ISIN and trading series. Use strict_pit=True and the
   requested as_of for PIT, rejecting dates after the cutoff. Require eligible
   EQ, a unique resolved security and the same approved continuing claim.
   Review suspended gaps, symbol recycling, competing share classes, partial
   paid status and conflicting venues. Never activate a future observation.
3. A different ISIN requires an approved explicit continuity transition at
   the correct date, available under the same policy. A rename alone grants
   no cross-ISIN permission. Keep AFFLE, NAVA and VBL fully isolated (four
   edges). Record NAVA's rename separately. Preserve LTI and LTIM under LTM.
   ATGL's successor has unknown historical publication. No retrospective
   fallback. No new circular discovered here changes the approved registry.
4. Resolve the first NSE session trading in new units from explicit venue
   instructions and the frozen TradingCalendar. A verified boundary can fall
   inside a BE run or suspension. Keep the first observed successor separately.
   Never shift the event to the next eligible EQ by default. When evidence
   cannot settle the boundary, mark affected instruments and intervals
   blocked. For a potentially material unmatched action, flag every plausible
   selection slot or the unresolved coverage partition. Do not approve clean
   continuity through an unreviewed structural break.

## 4. Exact arithmetic and availability

Let q be new units per one existing unit. For a pure subdivision or
consolidation q = old face / new face after confirming equal paid-up capital
and class. For b extra shares per h held, q = (h+b)/h. Store reduced integer
pairs with positive denominators. Parse monetary strings as Decimal then
convert exactly to fractions. Never use binary float. Reject invalid ratios
before forming products.

| Terms | Price factor | Volume factor |
|---|---:|---:|
| Two for one | 1/2 | 2 |
| One bonus for one held | 1/2 | 2 |
| Three bonus for one held | 1/4 | 4 |
| Five old consolidated into one | 5 | 1/5 |
| One extra for two held | 2/3 | 3/2 |

For historical session t and target basis session B, multiply q once for
each eligible component with t < boundary <= B, giving Q. Adjust each
historical open, high, low and close by 1/Q and matched volume by Q. Do
not blindly transform a prior-close field carried on an ex-session: resolve
its own basis separately. Preserve original OHLCV and series. For example,
a 2-for-1 then a 3:1 bonus gives Q of 8 before both, 4 between, 1 from
the second boundary. Use one composite per ordered, verified event group.
If a same-day bonus is specified on original units rather than resulting
shares, derive final units from the documented base. Hold when order or
base is unclear. A standalone cash distribution has no share multiplier.

Store adjusted volume as integer numerator/denominator with integral flag.
Seven old units after 5-to-1 become 7/5 equivalent units. Never truncate or
silently round. Use the same rational representation for repeating prices,
with an optional explicitly rounded Decimal display and recorded precision,
scale and rounding mode. Fractional entitlements, sale proceeds and cash
in lieu belong in the position ledger. Equivalent volume is not an order size.
The product of exact adjusted price and inverse-scaled volume preserves the
corresponding raw price-times-volume measure, which is not actual turnover.

### Worked boundary: Varun Beverages, September 2024

September 2 issuer notice, September 12 record date. NSE CML63833 issued
September 9 independently makes September 12 the ex-trading boundary.
Five new shares replace two old shares: two times INR 5 equals five times
INR 2. Thus q = 5/2, price multiplier 2/5 and volume multiplier 5/2.
For illustrative September 11 inputs INR 1,500 and 101 shares, the September
12 basis gives INR 600 and 505/2 equivalent shares. No September 12 bar is
scaled by this action. These inputs are hypothetical, the event is real.

**Identity failure in the actual sample:** VBL row 32 carries INE200M01013.
The frozen diagnostic intervals have INE200M01021 on September 11 and
INE200M01039 on September 12. The trading notice names the latter only.
The calendar field points two spans back. Neither the subject nor agreement
on the factor overrides this mismatch. Keep this a quarantined arithmetic
fixture. No lookup by current ticker, no inferred ISIN substitution.

### Two views and downstream use

- Retrospective: pin the latest reviewed versions at a named research vintage
  and terminal basis B. Corrections may restate earlier derived views. Retain
  the old vintage. Exclude events beyond B. Never mutate the source candles.
- PIT: restrict t <= B <= requested cutoff and use the latest version actually
  knowable by that cutoff, after applying publication, amendment, cancellation,
  identity and venue gates. An announced future split stays unapplied. Bound
  knowledge by the latest required public evidence time. For exact instants
  require exchange dissemination timestamps. For date-only sources use a
  documented session-close proxy only when explicitly permitted and label it.
  A local first-seen snapshot proves access by that observation at most.
  An undated current table cannot certify earlier availability. Retain actual
  system ingestion/approval clocks for operational replay. Distinguish a
  public-information simulation from what this system had ingested.
- Preserve end-of-day snapshot vintages. A later correction cannot overwrite
  a prior cutoff. An unresolved effective event blocks affected comparisons
  rather than supplying factor one. If discovered late, record a subsequent
  quality incident separately from the historical information set. No future
  facts may generate a historical signal, retroactive veto or eligibility.
- Use adjusted units for research features and raw, contemporaneous market
  prices and liquidity for execution models with separate slippage and fees.
  Maintain an entitlement ledger for positions, receivables, delayed bonus
  credits, fractional settlements and order changes. Prevent double-counting
  by applying a unit change once to inventory and using raw marks for P&L.
  Never credit a dividend based on a split-adjusted quote. Cash events remain
  tagged, so split-only price returns cannot be sold as total returns.

## 5. Proposed local pipeline

Under the ignored corporate_actions root use objects/sha256/<prefix>/<digest>
for immutable bodies and separate dated receipts for request outcomes. Sandbox
HTML/denial responses outside the accepted store. Record method, approved host,
final URL, request parameters and timezone, sanitized headers, status, response
date, start/end UTC, byte size, SHA-256, content signature, schema version,
record count, min/max dates, null profile, source version, permission, linkage
to preceding receipt and retry disposition. Never retain tokens or cookie
values. Record PDF retrieval and text-extraction hashes separately. Redact
session parameters. Validate venue, redirects and size before parsing.

Borrow source specifications, local manifests, atomic writes, writer lock,
hash checks and Retry-After semantics from research/data_pipeline/bhavcopy.py.
Keep endpoint-specific validation separate. A date window can change under
the same URL. Preserve every observation receipt, share identical bytes by
hash, publish the index only after validation, recover interrupted writes and
reject conflicting concurrent publications. Pin the originals. No changes to
the ZIP validator or the existing manifest.

Default to offline reads. A missing blob, digest mismatch, invalid row,
challenge page, incompatible schema, absent continuation or unexplained count
drop yields an incomplete partition. If licensed, one request at a time at
the approved minimum spacing, with a conservative delay and at most two
bounded retries on timeouts or transient server failures. Respect Retry-After
as a lower bound. Halt on 401/403/429, challenge, redirects outside approved
hosts or unclear terms. Do not automatically switch vendors. Cache exact
responses by request and vintage. Never replace an earlier success with an
empty or failed refresh.

Use canonical UTF-8 JSON with sorted keys and typed normalized dates, amounts
and ratios. Retain original text and parse offsets. Distinguish:

1. Observation ID = SHA-256 of source, body hash, row locator and component.
2. Economic ID = SHA-256 of venue, durable issuer/class, root reference and
   component discriminator. Avoid mutable dates and ratios as sole keys.
   Without a stable notice root, create a provisional fingerprint of source,
   historical pair, date, action kind and terms. Require a reviewed alias
   to a stable root on change. Preserve alias decisions as versioned evidence.
3. Version ID = SHA-256 of economic ID, normalized economics, status, dates
   and supersession links. Associate repeated publication evidence separately.
   Retain every raw occurrence. Collapse exact repeats at application time.
   Additional confirmations never multiply entitlements. Never collapse solely
   on equal dates, amounts or series. Corrections create successors. Withdrawals
   are scoped tombstones. Disappearance alone creates a review task.

Track coverage by session, action class, venue and source with expected vs
observed inventory and unresolved exceptions. For sanctioned incremental
deliveries recheck an approved overlap, previously open events, cancellations,
late notices and effective boundaries. Reconcile announced actions well before
the start that trade inside the window and review later corrections separately.
Rebuild only affected derived vintages and affected earlier factor prefixes.
Release only a pinned snapshot with source hashes, configuration, calendar,
policy, review decisions, raw row references, code revision and stable sorted
output digests. Archive time and memory metrics separately from content.
Offline replay must fail on any missing dependency without requesting a URL.

## 6. Proposed files and acceptance tests

Future files only, subject to authorization:

- research/data_pipeline/corporate_action_sources.py - offline intake and receipts.
- research/data_pipeline/corporate_actions.py - lossless parsing and version ledger.
- research/data_pipeline/action_mapping.py - temporal joins and review gates.
- research/data_pipeline/action_factors.py - rational plans and policy projections.
- research/tests/test_corporate_actions.py and test_action_factors.py - synthetic fixtures.
- research/tests/historical_action_audit.py - separate offline reference and exception summary.
- research/config/corporate_action_policy.json - reviewed source rights, scope and thresholds.

| Test family | Independent expected result |
|---|---|
| Arithmetic | Hand-compute all table cases and VBL. Check inverse products, exact Decimal conversion, OHLC ordering, zero volume, 7/5 volume, large integers and repeating prices. Compare prefix logic with a separately written forward share-count ledger using integer cross-products. |
| Temporal | Verify before/on/after, first later EQ, BE suspension, holidays and a record date distinct from ex. An event after cutoff contributes nothing. A late available event cannot authorize an earlier PIT view. Unknown availability fails closed. |
| Composition | Sequential factors 8, 4, 1. Test old-base vs post-split bonus, ambiguous compound, two equal cash legs and repeated notices in shuffled order. Contradictory ratios block. |
| Parser | Exercise dash, null, missing, unparseable dates, zero/negative ratios, decimal rupees, slash punctuation, unknown languages, new keys, truncated JSON and HTML success. Preserve unmatched fragments and reason codes. |
| Lifecycle | Replay SOLEX revision and EASTSILK withdrawal before and after their publication. Check no double application, no inferred deletion, dated cancellation vs scheme cancellation, source outages and out-of-order amendments. |
| Identity | Test LTI/LTIM and rename reuse, mismatched ISIN, exact pair across EQ/BE, predecessor ATGL and unknown successor, VBL stale ID and all four isolated links. Verify quarantine never fabricates approved prices. |
| Preservation | Rehash raw archives and baseline, assert byte stability, compare original EQ and adjusted views independently, replay with network disabled, reordered snapshots, identical repeated loads and damaged-cache rejection. |
| Completeness | Compare multi-window sets with splits into days and independent signed references under permission. Any unexplained gap blocks completeness. Flag unusual return jumps solely for investigation. |

## 7. Approval boundary

Keep the approved registry, research/config/identity_mappings_2021_2025.json,
its quarantine and the approved raw archive hashes as read-only dependencies.
Manual sign-off must identify the notice and its specific clause, record any
counterevidence, name the reviewer, timestamp the decision and state the
affected dates. Maintain a separate review queue for cancellations, conflicting
terms, unresolved economic events, unsupported continuity, unknown availability
and incomplete source coverage. Never assume that approved identity alone
implies approved adjustment.


Maintain [the approved checkpoint](historical_identity_resolution_report.md)
at 60 selected, 57 retrospective, 56 complete strict PIT, 63,483 retrospective
and 62,429 strict PIT EQ observations over 1,240 sessions. ATGL has 1,054
unavailable EQ observations. AFFLE, NAVA and VBL remain isolated. Preserve 493
BE-only sessions. The previous 298 tests and 53 subtests stand. Current-universe
survivorship and selection bias remain. No repeat audit or executable change.

Before backfill obtain a permitted reproducible source for the whole period,
demonstrate completeness against independently enumerated actions, archive
revision chains and availability evidence, and approve the parser fixtures and
boundary policy. Unresolved histories require separate continuity evidence.
Only after review should a separate implementation phase be considered.
