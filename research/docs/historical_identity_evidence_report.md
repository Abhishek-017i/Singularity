# Historical Security Identity Evidence Report (Phase 1C.4.4.1)

## 1. Scope

- Window: `2021-01-01` through `2025-12-31` inclusive (`1,240` expected sessions).
- All local archive observations verified directly against the immutable 1,240 NSE BhavCopy archives.
- The production configuration covers 60 selected slots. Its event references point to archived primary documents. The local cache remains outside Git.

## 2. `AFFLE` 65-Session Discrepancy — **RESOLVED LOCALLY**

Direct scan of all 1,240 immutable BhavCopy archives completely accounts for all `1,240` sessions:

| Symbol | ISIN | Series | Sessions | Observed Span |
|---|---|---|---:|---|
| `AFFLE` | `INE00WC01019` | `EQ` | 125 | `2021-01-01..2021-10-07` |
| `AFFLE` | `INE00WC01019` | `BE` | **65** | `2021-06-09..2021-09-09` |
| `AFFLE` | `INE00WC01027` | `EQ` | 1,050 | `2021-10-08..2025-12-31` |
| `AFFLE` | `INE00WC01027` | `BL` | 1 | `2022-10-03` (concurrent with `EQ`) |
| **Total (distinct dates)** | — | `EQ + BE` | **1,240** | **`125 + 65 + 1,050 = 1,240`** |

The 65-session earlier-window discrepancy was **exclusively `BE`-series trading** under pre-split ISIN `INE00WC01019` from `2021-06-09` through `2021-09-09`.

## 3. Non-EQ-Only Session Reconciliation (All `BE` Series)

| Ticker | ISIN | EQ Sessions | `BE`-Only Sessions | `BE` Date Span | Total |
|---|---|---:|---:|---|---:|
| `AFFLE` (pre-split) | `INE00WC01019` | 125 | 65 | `2021-06-09..2021-09-09` | `1,240` (w/ `1,050` post-split EQ) |
| `ATGL` | `INE399L01023` | 1,062 | 178 | `2021-06-09..2022-02-25` | `1,240` |
| `TECHNOE` | `INE285K01026` | 1,177 | 63 | `2024-06-07..2024-09-06` | `1,240` |
| `PFOCUS` | `INE367G01038` | 1,124 | 116 | `2021-04-27..2024-10-07` | `1,240` |
| `TRIDENT` | `INE064C01022` | 1,179 | 61 | `2022-01-21..2022-04-22` | `1,240` |
| `JUBLINGREA` | `INE0BY001018` | 1,177 | 10 | `2021-03-19..2021-04-05` | 1,187 |

The first 53 window sessions precede JUBLINGREA observations. The BE rows precede
the first EQ row on April 6. The table counts observed sessions.

Note: `BE` sessions are excluded from the EQ-only price dataset by eligibility policy.

## 4. Final primary-source evidence closure (1C.4.4.1.2)

The nine rows use the prior BhavCopy audit for ISINs and observed dates. None of the event notices supplies the complete ISIN link. Issue dates proxy availability at day precision. Exact dissemination times remain unknown.

| Relationship | Document | Issued | Document date of effect or record | First observed new identity |
|---|---|---|---|---|
| ZOMATO -> ETERNAL INE758T01015 | nse/CML67420.pdf | 2025-04-03 | 2025-04-09 | 2025-04-09 |
| MINDAIND -> UNOMINDA INE405E01023 | nse/CML53163.pdf | 2022-08-01 | 2022-08-05 | 2022-08-05 |
| LTI -> LTIM INE214T01019 | nse/CML54604.pdf | 2022-11-25 | 2022-12-05 | 2022-12-05 |
| ADANIGAS -> ATGL INE399L01023 | symbolchange.csv | Unknown | 2021-01-13 | 2021-01-13 |
| NBVENTURES -> NAVA INE725A01022 | nse/CML53058.pdf | 2022-07-25 | 2022-07-29 | 2022-07-29 |
| NAVA INE725A01022 -> INE725A01030 | nse/CML66079.pdf | 2025-01-10 | 2025-01-20 | 2025-01-20 |
| VBL INE200M01013 -> INE200M01021 | VBL23.pdf | 2023-06-05 | 2023-06-15 | 2023-06-15 |
| VBL INE200M01021 -> INE200M01039 | VBL24.pdf | 2024-09-02 | 2024-09-12 | 2024-09-12 |
| AFFLE INE00WC01019 -> INE00WC01027 | nse/CML49759.pdf | 2021-09-29 | 2021-10-07 | 2021-10-08 |

NSE symbol history independently matches all five renames. The ATGL row lacks a publication date, so point-in-time availability remains unresolved. Bounded searches covered NSE, BSE, issuers and depositories. The exchange CSV and issuer notices closed the event gaps.

VBL notices give record dates and face values INR 10 to 5 and 5 to 2, implying 2:1 and 5:2. AFFLE changed INR 10 to 2 on October 7 while the old ISIN persisted through that session. October 8 is the observed switch. NAVA changed INR 2 to 1. CML73700 issued April 10, 2026 changes only the company name on April 17 under LTM. CML54604 links LTI to LTIM only.

## 5. Phase 1C.4.4.2.2 approval

57 full production histories (61 EQ mappings) resolve retrospectively. Of these,
56 resolve throughout their observed spans under the day-end policy and ATGL
has partial PIT coverage through January 12, 2021. Zero partial production
histories. Three entire histories remain quarantined. All five rename events
are verified, including the isolated NAVA rename. All four replacement links
remain unresolved despite confirmed split events. See identity_mapping.md for policy.
The two VBL record dates carry no independent ex-date assertion.

The five-name configuration subtotal of 483 plus 10 JUBLINGREA sessions gives **493 BE-only sessions**. Concurrent BL (317) and T0 (12) are diagnostics. AFFLE BL overlaps EQ and adds zero eligible rows.
The earlier candidate SHA-256 was 89ab4cdcc72e609e0aa4587e069b92066d26105b53fabb209f8a5473171d3095.
Both final builds of identity_mappings_2021_2025.json produced bac4df544959a6ac8e212817a2365d6e384eca80048a5f182fc647262fac1df8.

| ID | Selected | Readiness | Inclusive EQ identity spans (series exclusions above) |
|---|---|---|---|
| SEC_0001 | ADANIPORTS | strict_pit | ADANIPORTS INE742F01042 2021-01-01..2025-12-31 |
| SEC_0002 | ASIANPAINT | strict_pit | ASIANPAINT INE021A01026 2021-01-01..2025-12-31 |
| SEC_0003 | BHARTIARTL | strict_pit | BHARTIARTL INE397D01024 2021-01-01..2025-12-31 |
| SEC_0004 | DLF | strict_pit | DLF INE271C01023 2021-01-01..2025-12-31 |
| SEC_0005 | EICHERMOT | strict_pit | EICHERMOT INE066A01021 2021-01-01..2025-12-31 |
| SEC_0006 | ETERNAL | strict_pit | ZOMATO INE758T01015 2021-07-23..2025-04-08, ETERNAL INE758T01015 2025-04-09..2025-12-31 |
| SEC_0007 | GAIL | strict_pit | GAIL INE129A01019 2021-01-01..2025-12-31 |
| SEC_0008 | GRASIM | strict_pit | GRASIM INE047A01021 2021-01-01..2025-12-31 |
| SEC_0009 | HDFCAMC | strict_pit | HDFCAMC INE127D01025 2021-01-01..2025-12-31 |
| SEC_0010 | HINDALCO | strict_pit | HINDALCO INE038A01020 2021-01-01..2025-12-31 |
| SEC_0011 | INFY | strict_pit | INFY INE009A01021 2021-01-01..2025-12-31 |
| SEC_0012 | ITC | strict_pit | ITC INE154A01025 2021-01-01..2025-12-31 |
| SEC_0013 | LT | strict_pit | LT INE018A01030 2021-01-01..2025-12-31 |
| SEC_0014 | LTM | strict_pit | LTI INE214T01019 2021-01-01..2022-12-02, LTIM INE214T01019 2022-12-05..2025-12-31 |
| SEC_0015 | MAXHEALTH | strict_pit | MAXHEALTH INE027H01010 2021-01-01..2025-12-31 |
| SEC_0016 | POLYCAB | strict_pit | POLYCAB INE455K01017 2021-01-01..2025-12-31 |
| SEC_0017 | POWERGRID | strict_pit | POWERGRID INE752E01010 2021-01-01..2025-12-31 |
| SEC_0018 | SOLARINDS | strict_pit | SOLARINDS INE343H01029 2021-01-01..2025-12-31 |
| SEC_0019 | TITAN | strict_pit | TITAN INE280A01028 2021-01-01..2025-12-31 |
| SEC_0020 | VBL | quarantined | VBL INE200M01013 2021-01-01..2023-06-14, VBL INE200M01021 2023-06-15..2024-09-11, VBL INE200M01039 2024-09-12..2025-12-31 |
| SEC_0021 | ATGL | retrospective_only | ADANIGAS INE399L01023 2021-01-01..2021-01-12, ATGL INE399L01023 2021-01-13..2025-12-31 |
| SEC_0022 | BERGEPAINT | strict_pit | BERGEPAINT INE463A01038 2021-01-01..2025-12-31 |
| SEC_0023 | GODREJIND | strict_pit | GODREJIND INE233A01035 2021-01-01..2025-12-31 |
| SEC_0024 | INDUSTOWER | strict_pit | INDUSTOWER INE121J01017 2021-01-01..2025-12-31 |
| SEC_0025 | JSWINFRA | strict_pit | JSWINFRA INE880J01026 2023-10-03..2025-12-31 |
| SEC_0026 | KEI | strict_pit | KEI INE878B01027 2021-01-01..2025-12-31 |
| SEC_0027 | LAURUSLABS | strict_pit | LAURUSLABS INE947Q01028 2021-01-01..2025-12-31 |
| SEC_0028 | MPHASIS | strict_pit | MPHASIS INE356A01018 2021-01-01..2025-12-31 |
| SEC_0029 | NAM-INDIA | strict_pit | NAM-INDIA INE298J01013 2021-01-01..2025-12-31 |
| SEC_0030 | NH | strict_pit | NH INE410P01011 2021-01-01..2025-12-31 |
| SEC_0031 | NHPC | strict_pit | NHPC INE848E01016 2021-01-01..2025-12-31 |
| SEC_0032 | NYKAA | strict_pit | NYKAA INE388Y01029 2021-11-10..2025-12-31 |
| SEC_0033 | PAGEIND | strict_pit | PAGEIND INE761H01022 2021-01-01..2025-12-31 |
| SEC_0034 | PRESTIGE | strict_pit | PRESTIGE INE811K01011 2021-01-01..2025-12-31 |
| SEC_0035 | RADICO | strict_pit | RADICO INE944F01028 2021-01-01..2025-12-31 |
| SEC_0036 | RVNL | strict_pit | RVNL INE415G01027 2021-01-01..2025-12-31 |
| SEC_0037 | SAIL | strict_pit | SAIL INE114A01011 2021-01-01..2025-12-31 |
| SEC_0038 | SHREECEM | strict_pit | SHREECEM INE070A01015 2021-01-01..2025-12-31 |
| SEC_0039 | SRF | strict_pit | SRF INE647A01010 2021-01-01..2025-12-31 |
| SEC_0040 | UNOMINDA | strict_pit | MINDAIND INE405E01023 2021-01-01..2022-08-04, UNOMINDA INE405E01023 2022-08-05..2025-12-31 |
| SEC_0041 | ACC | strict_pit | ACC INE012A01025 2021-01-01..2025-12-31 |
| SEC_0042 | AFFLE | quarantined | AFFLE INE00WC01019 2021-01-01..2021-10-07, AFFLE INE00WC01027 2021-10-08..2025-12-31 |
| SEC_0043 | AVANTIFEED | strict_pit | AVANTIFEED INE871C01038 2021-01-01..2025-12-31 |
| SEC_0044 | CANHLIFE | strict_pit | CANHLIFE INE01TY01017 2025-10-17..2025-12-31 |
| SEC_0045 | GRANULES | strict_pit | GRANULES INE101D01020 2021-01-01..2025-12-31 |
| SEC_0046 | IGIL | strict_pit | IGIL INE0Q9301021 2024-12-20..2025-12-31 |
| SEC_0047 | INDIAMART | strict_pit | INDIAMART INE933S01016 2021-01-01..2025-12-31 |
| SEC_0048 | JAINREC | strict_pit | JAINREC INE0YD401026 2025-10-01..2025-12-31 |
| SEC_0049 | JUBLINGREA | strict_pit | JUBLINGREA INE0BY001018 2021-04-06..2025-12-31 |
| SEC_0050 | KAJARIACER | strict_pit | KAJARIACER INE217B01036 2021-01-01..2025-12-31 |
| SEC_0051 | MGL | strict_pit | MGL INE002S01010 2021-01-01..2025-12-31 |
| SEC_0052 | NAVA | quarantined | NBVENTURES INE725A01022 2021-01-01..2022-07-28, NAVA INE725A01022 2022-07-29..2025-01-17, NAVA INE725A01030 2025-01-20..2025-12-31 |
| SEC_0053 | PFOCUS | strict_pit | PFOCUS INE367G01038 2021-01-01..2025-12-31 |
| SEC_0054 | RAILTEL | strict_pit | RAILTEL INE0DD101019 2021-02-26..2025-12-31 |
| SEC_0055 | SIGNATURE | strict_pit | SIGNATURE INE903U01023 2023-09-27..2025-12-31 |
| SEC_0056 | SUNTV | strict_pit | SUNTV INE424H01027 2021-01-01..2025-12-31 |
| SEC_0057 | SYRMA | strict_pit | SYRMA INE0DYJ01015 2022-08-26..2025-12-31 |
| SEC_0058 | TECHNOE | strict_pit | TECHNOE INE285K01026 2021-01-01..2025-12-31 |
| SEC_0059 | TENNIND | strict_pit | TENNIND INE19RI01016 2025-11-19..2025-12-31 |
| SEC_0060 | TRIDENT | strict_pit | TRIDENT INE064C01022 2021-01-01..2025-12-31 |

## 6. Official evidence ledger and offline reproduction

Paths below are relative to `research/data/raw/identity_evidence/`.
Use original bytes. A live history CSV can change after this snapshot.
Compare SHA-256 before accepting a source. The 2026 name-only notice is
context only. The nine in-window sources establish the events. None supplies
an authoritative predecessor/successor pair for the four split links.

| File | Official URL | SHA-256 |
|---|---|---|
| nse/CML67420.pdf | <https://nsearchives.nseindia.com/content/circulars/CML67420.pdf> | `f0ee1ddfa019753b0c04718e3e55761e74dafef34c5763be3d28000e9759afd4` |
| nse/CML53163.pdf | <https://nsearchives.nseindia.com/content/circulars/CML53163.pdf> | `53d56c25673a8c239141333ef2190ce9aace2de13451d29ba601b2ad74add009` |
| nse/CML49759.pdf | <https://nsearchives.nseindia.com/content/circulars/CML49759.pdf> | `f307c61311991c8073571222b3164d4c8eb7b6b84424b088832d777fb212748e` |
| nse/CML54604.pdf | <https://nsearchives.nseindia.com/content/circulars/CML54604.pdf> | `98be3caf9cfcfbf06467ee7ba982b33109443578ac611266af0dc700ee17652f` |
| nse/CML73700.pdf | <https://nsearchives.nseindia.com/content/circulars/CML73700.pdf> | `6322997fa8b184600457f083d92f5ebb2bf945c3965d2af49363cf27f4aedcd9` |
| nse/CML66079.pdf | <https://nsearchives.nseindia.com/content/circulars/CML66079.pdf> | `2a4a0c44a5c080ebd4088bf3358c5f8f43d193c7de24122ec0a067d95b2987ff` |
| nse/CML53058.pdf | <https://nsearchives.nseindia.com/content/circulars/CML53058.pdf> | `10680bbcfe2df972a3fbbaa0f3ce1a92bef2c5f75c67e92265eee67c5ad9e78f` |
| VBL23.pdf | <https://www.varunbeverages.com/wp-content/uploads/2023/06/16-Intimation_RecordDate_Split.pdf> | `854d219e5d670e704b3898e93bf7cb08374906972481ac6d4518f0b513302f00` |
| VBL24.pdf | <https://www.varunbeverages.com/wp-content/uploads/2024/09/Intimation_RecordDate_Split-1.pdf> | `5f8fe9dd43254964d2677cae41b6dcb19fa18cf6d2fc3878392ac2d68af5b5d8` |
| symbolchange.csv | <https://nsearchives.nseindia.com/content/equities/symbolchange.csv> | `eafee4aa676b6f55aca204c3e3d9752c97af506a2b7ca40b35824ef855fe8f1c` |

### Local evidence audit and configuration rebuild

From the repository root use the same cached BhavCopy manifest and the
identity_evidence directory. The two ignored metadata files are required for
a full local rebuild. To reconstruct their consumed fields from the ledger:

1. In manifest.json, documents entries need filename, url, sha256, description
   (the exact reference text before the SHA256 suffix), publication_date
   (null for ATGL) and effective_date (document date in section 4).
2. In evidence_inventory.json, transitions entries need ticker, filename,
   sha256, effective_date (observed successor date), date_type (record for
   VBL, effective otherwise) and either from/to/isin for renames or
   from_isin/to_isin for splits. Use the observed intervals above.
   Restore non_eq_only as the four ATGL, TECHNOE, PFOCUS and TRIDENT entries
   with BE and span, and affle_resolution.INE00WC01019_BE with sessions and
   span, using the frozen configuration's be_only metadata. Keep the later
   JUBLINGREA diagnostic separate to preserve the approved bytes.
3. Verify the nine source byte digests and compare the dated spans with the
   matching BhavCopy manifest archive hashes. The following command checks
   event digests against both metadata files and compares the regenerated
   configuration with the pinned LF serialization without writing it.

```python
import hashlib
import json
from research.tests.build_identity_config import build

data = (json.dumps(build(), indent=2) + "\n").encode("utf-8")
assert hashlib.sha256(data).hexdigest() == 'bac4df544959a6ac8e212817a2365d6e384eca80048a5f182fc647262fac1df8'
```

Run `python -B -m research.tests.build_identity_config` to write the configuration
only during an authorized rebuild. Ordinary CI reads the tracked JSON and checks
its digest and registry behavior offline. It does not validate local PDF bytes.

Current-universe survivorship and selection bias remain. The day-level proxy
does not establish intraday availability or a fully PIT universe. Actual
Python 3.10 execution and independent teammate validation are pending.
