# Phase 1C.4.6 - Local corporate-action intake and coverage

## Decision and source rights

Acquisition is blocked on authorized local delivery. The importer has no HTTP
client, session initialization, downloader, account or subscription requirement.
See [source investigation](corporate_action_design.md) for the calendar schema.

- [NSE Corporate Actions](https://www.nseindia.com/companies-listing/corporate-filings-actions)
  exposes Equities, Custom and Download (.csv). The displayed date controls
  and export affordance do not establish five-year retention or export limits.
- [NSE terms](https://www.nseindia.com/static/nse-terms-of-use), items 8-9,
  restrict copying/storage and prohibit systematic or automated collection.
  A manual click alone does not establish permission for a recurring archive.
  Obtain written authorization covering acquisition, storage, replay, research
  use and the proposed date partitions, or request direct official file delivery.
  Never automate the UI, replay requests, change hosts or supply browser cookies.
- Issuer investor relations and permitted BSE notices can substantiate individual
  terms and amendments. A BSE date does not certify an NSE session. A licensed
  or openly authorized flat file is usable only within its documented scope.
  No unrestricted complete no-account five-year delivery was established.
  No vendor or payment is required to run the offline tools.

## Snapshot at this checkpoint

Target all 60 historical slots, including three quarantines. Inclusive window
2021-01-01 through 2025-12-31, 1,826 calendar dates, 1,240 trading sessions.
The approved identity counts remain 57 retrospective, 56 full strict PIT, one
partial ATGL and three fully isolated histories. All approved evidence spans,
including prior symbols and the four isolated ISIN edges, remain read-only.

| Year | Target calendar days | Accepted files / rows | Acquired full-scope days | Verified complete | Missing delivery days |
|---|---:|---:|---:|---:|---:|
| 2021 | 365 | 0 / 0 | 0 | 0 | 365 |
| 2022 | 365 | 0 / 0 | 0 | 0 | 365 |
| 2023 | 365 | 0 / 0 | 0 | 0 | 365 |
| 2024 | 366 | 0 / 0 | 0 | 0 | 366 |
| 2025 | 365 | 0 / 0 | 0 | 0 | 365 |

All five years have unknown event completeness. Missing delivery means no
accepted file covering the target scope. It never means zero events occurred.
No source is certified. The ledger has zero action receipts, zero evidence
PDFs and zero accepted observations. No historical source files were submitted
for production validation, so there are no observed production parser errors
or reimports. Unknown availability rates for the target universe are unmeasured.

### Held material

Under research/data/raw/corporate_actions/ the ignored manifest.json is the
accepted receipt index. The ignored pending.json inventories the existing
single-day probe in place and the outstanding circular. Permission for reusing
the probe is undocumented. No event receipt or object copy was issued.
The prior response (September 12, 2024) has SHA-256
`c05173e3cdafc0129320a22273219e8045e1db7dfaf36afc1f6242d7042e48d7`.
It is the earlier investigation's 35 market-wide EQ rows, 31 identifier groups
and 35 distinct full objects. Four groups have separate meeting and cash
rows. All 35 have unknown broadcast, 28 lack a record date, and the sample
supplies no distinct announcement or publication field. These diagnostic counts
are outside the accepted coverage table. The recorded host clock and server
Date are acquisition labels. No historical availability follows from either.
The pending inventory stores hashes of the body, metadata and profile, with no
fabricated digest for a file that has not arrived. It is separate from the
receipt index so permission review does not silently change source status.

### VBL, CML63833

[Listing circular NSE/CML/63833, ref 1680/2024, page 1](https://nsearchives.nseindia.com/content/circulars/CML63833.pdf)
was inspected in the public document viewer. A local original PDF was not
available. A text rendering cannot reproduce the original bytes. Its binary
SHA-256 and archival receipt remain pending permission and local delivery.

| Question | Finding |
|---|---|
| Historical notice date | 2024-09-09 on the notice. Original intraday dissemination unknown. |
| Predecessor ISIN | Omitted. There is only a new-ISIN column. |
| Successor | INE200M01039, VBL equity. |
| Trading boundary | New identifier applies to trades from ex-date 2024-09-12. |
| Quantity | Nominal INR 5 to INR 2 explicitly. Five new for two old follows from those amounts, with no explicit share-count pair printed. |

The approved [historical evidence report](historical_identity_evidence_report.md)
shows INE200M01021 through September 11 and INE200M01039 from September 12.
The [September 2 issuer filing](https://www.varunbeverages.com/wp-content/uploads/2024/09/Intimation_RecordDate_Split-1.pdf)
sets the September 12 record date. The circular separately establishes the
exchange boundary and successor. The day probe reports INE200M01013, an older
identifier preserved for diagnostics. The circular strengthens the second
transition but does not explicitly link the two adjacent ISINs. VBL, AFFLE
and NAVA remain fully quarantined. No historical availability, transition,
factor or identity promotion follows from this intake.

## Manual delivery checklist

1. Obtain a written grant first. If the exchange restricts the export, request
   an authorized batch delivery with a source control total and correction
   history. Stop when permission, an archive year or a required scope is
   unavailable. Do not use an undocumented endpoint to fill gaps.
2. In a normal browser open the NSE Corporate Actions page linked above.
   Select Equities, leave company, symbol, purpose and series unrestricted,
   choose Custom, set both dates, apply the displayed search and inspect the
   scope. Use Download (.csv) only under the grant. No ticker-by-ticker screen.
   Keep all share classes, BE and other series, meetings, revisions, cancellations,
   ambiguous rows and non-price actions. Request undated and withdrawn actions
   and publication histories separately when the ex-date export omits them.
3. Use these inclusive targets, one file per authorized window. If the permitted
   export rejects a year or truncates, obtain authorized monthly partitions
   from the first through last calendar day of each month including leap day.
   Keep any incomplete delivery labelled and reconcile counts before release.

| From | To | Local filename |
|---|---|---|
| 01-01-2021 | 31-12-2021 | NSE_CA_20210101_20211231.csv |
| 01-01-2022 | 31-12-2022 | NSE_CA_20220101_20221231.csv |
| 01-01-2023 | 31-12-2023 | NSE_CA_20230101_20231231.csv |
| 01-01-2024 | 31-12-2024 | NSE_CA_20240101_20241231.csv |
| 01-01-2025 | 31-12-2025 | NSE_CA_20250101_20251231.csv |

4. Save unedited bytes under
   `research/data/raw/corporate_actions/inbox/` relative to the repository.
   Create the directory if needed. Use the same convention for narrower
   windows, e.g. NSE_CA_20240201_20240229.csv. Preserve revisions under fresh
   names such as NSE_CA_20240201_20240229_r02.csv. Never resave in Excel.
   An authorized, already delivered JSON array may use the same stem and
   .json extension. Save its metadata separately as <stem>.receipt.json.
5. For the single authorized circular use the exact CML63833 link above,
   save the original PDF as CML63833.pdf in inbox and compare its visible
   header, issuer and table to the assessment. Do not print to PDF. Use
   Get-FileHash -Algorithm SHA256 on the saved file. Record the actual digest
   and download clock in CML63833.receipt.json. Never substitute a viewer
   capture, issuer letter or text digest. The pending list is a frozen
   checkpoint inventory. Keep the new verified receipt as the delivery record.
6. Create each metadata file from the template below. Replace all example
   values with real provenance. Set reported to null unless the provider
   explicitly states the delivered interval. A browser filter belongs to
   requested. Use date_basis ex and scope all_equities_all_actions only
   when both are supported by delivery evidence. Otherwise use unknown.
   A permission reference records the operator's review. It cannot authenticate
   permission itself. Do not put secrets in metadata.

```json
{
  "source": "NSE equity corporate actions",
  "url": "https://www.nseindia.com/companies-listing/corporate-filings-actions",
  "permission": "<written-grant-reference>",
  "acquired_at": "<actual UTC timestamp YYYY-MM-DDTHH:MM:SSZ>",
  "format": "csv",
  "requested": ["2021-01-01", "2021-12-31"],
  "reported": null,
  "scope": "unknown",
  "date_basis": "unknown",
  "revision": "initial delivery",
  "sha256": "<actual 64 lowercase hexadecimal characters>"
}
```

For the PDF use format pdf, its public source URL, null requested and reported,
source NSE/CML/63833 and note containing the dated page citation. For provider
data use the documented public HTTPS landing URL without query, fragment or
credentials. Optional column_map maps original headings to semantic names.
An externally provided SHA-256 should be preferred. A self-computed checksum
only pins the bytes received.

From the repository root, in PowerShell:

```powershell
$ca = 'research/data/raw/corporate_actions/inbox'
$pythonExe = '.venv/Scripts/python.exe'
$module = 'research.data_pipeline.corporate_action_sources'
New-Item -ItemType Directory -Force -Path $ca
& $pythonExe -B -m $module init
& $pythonExe -B -m $module import "$ca/NSE_CA_20210101_20211231.csv" "$ca/NSE_CA_20210101_20211231.receipt.json"
& $pythonExe -B -m $module import "$ca/CML63833.pdf" "$ca/CML63833.receipt.json"
& $pythonExe -B -m $module verify
& $pythonExe -B -m $module coverage
& $pythonExe -B -m $module diagnose
& $pythonExe -B -m $module pending
```

Repeat the local import command for each actual delivery using its own
filenames. PDF intake and verification require a local pypdf reader (tested
with 7.3.1). The repository virtual environment here lacks it. Use an approved
interpreter with both the repository dependencies and pypdf available before
importing any PDF. No online installation or provider credentials are required
for CSV/JSON replay. The optional pending command requires a local hold list.


## Offline interface and data guarantees

The input to ingest(path, meta, root=STORE) is a trusted local file plus a
declaration of permission. The operator must authenticate the grant, issuer,
scope and file provenance. A nonempty field is a required reference, never
proof of legal rights. Do not store secrets, signed URLs or personal credentials.
Reference letters may remain in the appropriate restricted records system.
The importer accepts local paths only. Use a controlled local directory,
never an untrusted network share or user-controlled symlink tree.

* Format CSV: UTF-8 with optional BOM, comma separated, unique nonempty
  headings, exact record widths and strict quoting. JSON: UTF-8 array of
  objects with unique keys at every depth. Invalid constants, markup,
  empty exports, missing identifiers, invalid dates and unsupported
  structures fail the whole delivery. No partial ledger update.
* Header comparison removes spacing and punctuation and lowercases English
  text. SYMBOL, PURPOSE or SUBJECT, and EX-DATE headings are required.
  A row needs a nonblank purpose and at least one symbol or ISIN. A missing
  ex-date value remains undated. Ex and record accept DD-Mmm-YYYY or ISO
  YYYY-MM-DD. A changed export must be reviewed before adapting.
  Example column_map for a permitted provider:
  `{"Instrument":"symbol","Text":"subject","Day":"ex"}`.
  Other supported semantic keys are comp, series, isin, announcement,
  publication, broadcast and record. Preserve extensions, raw order and
  provider strings. Unsupported envelopes require a reviewed adapter.
  Accept PDF evidence only after PDF signature, terminator and structural
  checks. No PDF event extraction or signature authenticity claim.
* Keep the receipt key and one-based data ordinal as observation coordinates.
  observations() returns the original row and a separate projection. No
  filtering based on event class or series. Only diagnostic tokens strip
  surrounding whitespace and map blanks, nulls and hyphens to unknown.
  Unknown dates remain unknown. Announcement, publication, broadcast,
  record, ex-date and acquired_at have distinct meanings. Preserve
  unparsed timing text and revisions verbatim. The profile counts missing
  fields, not historical PIT eligibility. A populated broadcast string
  still needs timestamp and source validation before future PIT work.
* HistoricalScope uses all approved and isolated spans. Both reported
  identifiers are compared on ex-date where available. Recycled symbols,
  stale ISINs, undated events and multi-candidate results stay visible.
  An empty hit set retains the raw occurrence. The diagnose command emits
  receipt, ordinal and zero or more candidates. The label belongs to the
  selection slot. No resolution decision or eligibility override occurs.
* The content store is objects/sha256/<first two hex characters>/<digest>.
  Immutable by application policy, with SHA-256 over original bytes, up
  to 32 MiB per file. A verified object may serve several dated receipts.
  Identical bytes, filename and metadata yield the same canonical key
  without another manifest publication. A changed delivery label, timestamp
  or provider revision produces another receipt. Preserve same-day events,
  exact repeats, superseded terms, withdrawals and unclear descriptions.
  Count source observations by receipt, never equate these with distinct
  economic actions. No automatic cancellation inference.
* Verify rechecks the canonical manifest, each receipt digest, length,
  blob digest and parser profile. Index and object writes reuse the
  BhavCopy local writer lock and atomic file helper. Publish the verified
  object first and replace the manifest last under lock. Normal interruption
  can leave an unreferenced object. Reimport the original bytes and identical
  metadata to adopt a matching orphan. Never treat directory contents as
  receipts. Existing corrupt objects and invalid indices fail closed.
  Recover from an independently pinned backup, verify and replay. Never
  reset a missing index over existing objects. A manifest checksum detects
  accidental damage. It cannot prove authenticity against an adversary
  rewriting the whole store or detect rollback of a valid snapshot.
  Retain a separate protected digest and backup after each release.
  No distributed locking, WORM hardware or guaranteed power-loss durability.
* Fresh offline replay uses an empty isolated root, the exact original
  basenames, bytes and frozen metadata, plus the same schema/parser and
  reader versions. Sort order and receipt hashes do not use the machine
  clock. Do not modify receipt metadata just to retry.

## Reading coverage

The target window is separate from the requested intervals of submitted
files. No five-year request was sent. Requested and reported day counts
are unions per year; neither is inferred from minimum/maximum row dates.
Observed days count distinct populated ex-dates across receipts. Undated
and outside-window observations are separate. Only declared all-equities,
all-purpose ex-date deliveries contribute to the acquired target. Count
explicit reported days and observed ex-days for those deliveries. An
unreported gap between two observations has no delivery evidence.
Acquired days remain unknown for completeness. Missing days have no
full-scope delivery evidence. No verified-complete day is possible in this
phase. Unknown plus missing therefore equals the full calendar window.
A PDF adds zero market-day coverage. Reports for a narrow symbol/filter
cannot certify universe delivery.

Any later certification needs issuer and historical interval reconciliation,
all action classes, independent venue counts, pagination checks, suspended
and non-session diagnostics, zero-event attestations, revision and cancellation
chains and an explicit availability review. Include pre-window filings
affecting the window and separate later corrections from the historical
information set. Retain complete historical aliases and explain any provider
scope differences. Until then every selected history has unknown completeness.

## Verification

Run from the root with the repository test environment:

```powershell
.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider -q research/tests/test_corporate_action_sources.py
.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider -q research/tests tests
```

The permanent suite uses synthetic fixtures and the frozen tracked configuration.
The focused suite passed 37 tests. A separate offline synthetic single-page
PDF import and replay succeeded with pypdf 7.3.1. A damaged PDF failed.
The historical identity and market-data backfills were not executed.

The single full regression passed 335 tests and 53 subtests in 192.08 seconds.
Both new Python files passed Python 3.10 grammar checks. Runtime verification on
Python 3.10 remains separate. Baseline SHA-256 checks against the historical
resolution report matched, including the identity mapping, existing production
modules, BhavCopy manifest, calendar, universe and exchange README.
