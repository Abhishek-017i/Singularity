# Phase 1C.4.4.3 - Historical identity resolution

From 2021-01-01 through 2025-12-31 the calendar supplied 1,240 sessions.
Local manifest validation covered 1,240 ZIPs. 3,134,307 source rows =
2,274,816 accepted + 859,491 excluded + 0 rejected. Zero fatal failures.
The approved configuration and selection order were frozen.

## Coverage and limitations

Of 60 current selections, 57 have approved retrospective histories. Within
observed EQ spans 56 have full strict PIT coverage and ATGL has partial coverage.
Three histories are quarantined. Current selection introduces survivorship and
selection bias. Session-level availability proxies do not establish an investable
point-in-time universe. Actual Python 3.10 runtime verification and independent
teammate review are pending. See [the source ledger](historical_identity_evidence_report.md)
for official URLs, checksums and the difference between split evidence and exact
ISIN continuity.

## Policies and reconciliation

Each selected slot has a date and stable ID. Treat the slot, universe label and
audit evidence as retrospective metadata. Only a resolved policy flag authorizes
an EQ identity. Never feed the complete matrix into a price series. Registry
lookup uses the historical pair with no cutoff for retrospective mode and
strict as_of equal to the session date for PIT. Registry availability uses
document issue and first EQ observation day proxies at session close.
No intraday dissemination or execution claim. No historical universe selection
claim. Initial absence precedes first observed selected trading in any series,
without inferring a listing date. The configured LTM label spans LTI and LTIM.

Precedence is whole-history quarantine, then EQ lookup (resolved or unknown
evidence), then non-EQ only, then absence before first observation or subsequent
missing. Duplicate, unsupported and conflicting selected keys abort the run.
Non-EQ requires selected ISIN and matching symbol. A shared symbol alone can
also identify debt. Pre-EQ non-EQ rows retain only diagnostic associations.

| Status | Retrospective | Strict PIT |
|---|---:|---:|
| Resolved EQ | 63,483 | 62,429 |
| Quarantined | 3,720 | 3,720 |
| Non-EQ only outside quarantine | 428 | 428 |
| Before observation | 6,769 | 6,769 |
| Evidence unavailable | 0 | 1,054 |
| Missing after observation | 0 | 0 |
| Ambiguous or conflicting | 0 | 0 |
| Total | 74,400 | 74,400 |

ATGL has eight predecessor EQ sessions. Its successor has no known original
publication day. All 1,054 successor EQ observations fail closed in PIT.
AFFLE 65, ATGL 178, TECHNOE 63, PFOCUS 116 and TRIDENT 61 give the original
five-name subtotal of 483 BE-only sessions. JUBLINGREA adds 10 before its April 6, 2021 EQ start.
All 493 remain in diagnostics, including 65 inside quarantine. 317 BL and
12 T0 accompany EQ, including AFFLE BL on 2022-10-03. No secondary row
enters the EQ counts. Quarantine preserves AFFLE 1,175 EQ and 65 BE,
NAVA 1,240 EQ and VBL 1,240 EQ. Four ISIN links remain unresolved.
NAVA's same-ISIN rename remains distinct from its later split.

## Individual counts

Every row spans 1,240 sessions. EQ includes quarantined and unavailable
observations. Secondary series columns count rows. Before counts absent sessions.
All missing-after-first counts are zero. Q counts whole isolated sessions.

| Universe | EQ | BE | BL | T0 | Before | Retro resolved | PIT resolved | PIT unavailable | Q |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| ACC | 1240 | 0 | 6 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| ADANIPORTS | 1240 | 0 | 10 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| AFFLE | 1175 | 65 | 1 | 0 | 0 | 0 | 0 | 0 | 1240 |
| ASIANPAINT | 1240 | 0 | 14 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| ATGL | 1062 | 178 | 6 | 0 | 0 | 1062 | 8 | 1054 | 0 |
| AVANTIFEED | 1240 | 0 | 3 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| BERGEPAINT | 1240 | 0 | 6 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| BHARTIARTL | 1240 | 0 | 24 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| CANHLIFE | 51 | 0 | 1 | 0 | 1189 | 51 | 51 | 0 | 0 |
| DLF | 1240 | 0 | 12 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| EICHERMOT | 1240 | 0 | 11 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| ETERNAL | 1103 | 0 | 34 | 0 | 137 | 1103 | 1103 | 0 | 0 |
| GAIL | 1240 | 0 | 6 | 6 | 0 | 1240 | 1240 | 0 | 0 |
| GODREJIND | 1240 | 0 | 2 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| GRANULES | 1240 | 0 | 3 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| GRASIM | 1240 | 0 | 11 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| HDFCAMC | 1240 | 0 | 3 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| HINDALCO | 1240 | 0 | 9 | 2 | 0 | 1240 | 1240 | 0 | 0 |
| IGIL | 256 | 0 | 0 | 0 | 984 | 256 | 256 | 0 | 0 |
| INDIAMART | 1240 | 0 | 2 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| INDUSTOWER | 1240 | 0 | 7 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| INFY | 1240 | 0 | 14 | 2 | 0 | 1240 | 1240 | 0 | 0 |
| ITC | 1240 | 0 | 12 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| JAINREC | 62 | 0 | 0 | 0 | 1178 | 62 | 62 | 0 | 0 |
| JSWINFRA | 559 | 0 | 0 | 0 | 681 | 559 | 559 | 0 | 0 |
| JUBLINGREA | 1177 | 10 | 2 | 0 | 53 | 1177 | 1177 | 0 | 0 |
| KAJARIACER | 1240 | 0 | 2 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| KEI | 1240 | 0 | 3 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| LAURUSLABS | 1240 | 0 | 4 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| LT | 1240 | 0 | 12 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| LTM | 1240 | 0 | 7 | 1 | 0 | 1240 | 1240 | 0 | 0 |
| MAXHEALTH | 1240 | 0 | 5 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| MGL | 1240 | 0 | 2 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| MPHASIS | 1240 | 0 | 4 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| NAM-INDIA | 1240 | 0 | 1 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| NAVA | 1240 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1240 |
| NH | 1240 | 0 | 1 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| NHPC | 1240 | 0 | 1 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| NYKAA | 1029 | 0 | 5 | 0 | 211 | 1029 | 1029 | 0 | 0 |
| PAGEIND | 1240 | 0 | 5 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| PFOCUS | 1124 | 116 | 3 | 0 | 0 | 1124 | 1124 | 0 | 0 |
| POLYCAB | 1240 | 0 | 4 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| POWERGRID | 1240 | 0 | 8 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| PRESTIGE | 1240 | 0 | 2 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| RADICO | 1240 | 0 | 2 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| RAILTEL | 1201 | 0 | 0 | 0 | 39 | 1201 | 1201 | 0 | 0 |
| RVNL | 1240 | 0 | 0 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| SAIL | 1240 | 0 | 0 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| SHREECEM | 1240 | 0 | 7 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| SIGNATURE | 562 | 0 | 0 | 0 | 678 | 562 | 562 | 0 | 0 |
| SOLARINDS | 1240 | 0 | 4 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| SRF | 1240 | 0 | 5 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| SUNTV | 1240 | 0 | 1 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| SYRMA | 831 | 0 | 4 | 0 | 409 | 831 | 831 | 0 | 0 |
| TECHNOE | 1177 | 63 | 0 | 0 | 0 | 1177 | 1177 | 0 | 0 |
| TENNIND | 30 | 0 | 0 | 0 | 1210 | 30 | 30 | 0 | 0 |
| TITAN | 1240 | 0 | 9 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| TRIDENT | 1179 | 61 | 3 | 1 | 0 | 1179 | 1179 | 0 | 0 |
| UNOMINDA | 1240 | 0 | 5 | 0 | 0 | 1240 | 1240 | 0 | 0 |
| VBL | 1240 | 0 | 9 | 0 | 0 | 0 | 0 | 0 | 1240 |

## Independent checks and reproducibility

Run from the root with python -B -m research.tests.historical_identity_audit UNIQUE_RUN_NAME.
The runner creates a fresh subdirectory under research/data/raw/audit. Names used
here were identity_443_one and identity_443_two. The reference reads raw CSV
columns directly and joins explicit approved and isolated intervals without
calling IdentityRegistry. Shared inputs include the frozen intervals and calendar.
It compares the row number, symbol, ISIN, series, EQ Decimal OHLCV and both cell
statuses. All 74,400 paired cells agreed, covering 67,138 EQ rows and 822 other
selected observations. No duplicate approved pairs, substitutions, price changes,
unclassified cells, unsupported merges, missing provenance or PIT discrepancies.
This verifies agreement under the accepted evidence policy. It cannot independently
prove the links held in quarantine.

matrix.jsonl stores rows by selected slot and policy flags. Each observation
carries archive path, SHA-256, row and evidence. OHLCV is unadjusted.
quarantine.jsonl starts with the candidate histories and unresolved links,
followed by the isolated cells. summary.json gives aggregates and the policy.
Both completed runs produced identical SHA-256 values.

- matrix.jsonl 100f02e34b63132488f5e5b58da00ce08373f771b5338cf4fbf745afce339829
- quarantine.jsonl 650115d433a835792c62f458e947d0b8fb1f54684847217b7431d99f2afbd887
- summary.json 807878b4df71a406fda553443363a47c9a3d0d562de7955c72f3bd23f77cf81d

Concurrent runs took 72.34 and 68.33 seconds respectively. Process peak
working sets were 48,865,280 and 49,184,768 bytes as sampled after hashing.
All six focused tests passed. Three new Python files passed Python 3.10
grammar checks. All 1,240 local archive SHA-256 values matched the manifest.
The calendar module reference comes from bhavcopy_verification.md.

## Frozen SHA-256 values checked before and after

- research/data_pipeline/bhavcopy.py 75f77c9ce740733fc0cca590d5bdcd2dd0847dd48e040a4ae3982a7a5e93ce4d
- research/data_pipeline/identity.py 60ae6bac129fd2110dec3d3865f2f4e4738fb3dec6ecbfbb6ab0edfda3588fdc
- research/data_pipeline/normalization.py 0223cde646b4d408c92a3839f2330777cf15797eaf4ab292c04f47aa631b548b
- research/data_pipeline/trading_calendar.py d9eba63157db2bfbd713868e9133407e52f0de3038ede897fff545449bef8d0a
- research/data_pipeline/universe.py 931b78f02d671cb4cd3f0d1a820695139267affac2e17cfd906ae50f4eb682cd
- research/config/identity_mappings_2021_2025.json bac4df544959a6ac8e212817a2365d6e384eca80048a5f182fc647262fac1df8
- research/config/nse_calendar_2021_2025.json 045367a2d6d906ab52d572bf8e3612a942f9ab623b2b6199ca2445b5c3a9f82d
- research/config/universe.csv ae6c71323ce72b7e7357f23b20e834d72aa2fea46ec0051742d93d4efa0873a2
- research/data/raw/bhavcopy/manifest.json 505a2f76aaf52a4ca12cf26d30736ab33a11dacb271b22d9834a0deee13eccf6
- exchange/README.md b0b6500319975606c67c242cee9cad84a404991f96f69b4b33fb660ea8ca73ba

## Historical observation boundaries

First and last observations may include intervening gaps. Counts are raw series observations.

| Label | Symbol | ISIN | Series | First | Last | Rows |
|---|---|---|---|---|---|---:|
| ACC | ACC | INE012A01025 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| ADANIPORTS | ADANIPORTS | INE742F01042 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| AFFLE | AFFLE | INE00WC01019 | EQ | 2021-01-01 | 2021-10-07 | 125 |
| AFFLE | AFFLE | INE00WC01019 | BE | 2021-06-09 | 2021-09-09 | 65 |
| AFFLE | AFFLE | INE00WC01027 | EQ | 2021-10-08 | 2025-12-31 | 1050 |
| ASIANPAINT | ASIANPAINT | INE021A01026 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| ATGL | ADANIGAS | INE399L01023 | EQ | 2021-01-01 | 2021-01-12 | 8 |
| ATGL | ATGL | INE399L01023 | EQ | 2021-01-13 | 2025-12-31 | 1054 |
| ATGL | ATGL | INE399L01023 | BE | 2021-06-09 | 2022-02-25 | 178 |
| AVANTIFEED | AVANTIFEED | INE871C01038 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| BERGEPAINT | BERGEPAINT | INE463A01038 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| BHARTIARTL | BHARTIARTL | INE397D01024 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| CANHLIFE | CANHLIFE | INE01TY01017 | EQ | 2025-10-17 | 2025-12-31 | 51 |
| DLF | DLF | INE271C01023 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| EICHERMOT | EICHERMOT | INE066A01021 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| ETERNAL | ZOMATO | INE758T01015 | EQ | 2021-07-23 | 2025-04-08 | 922 |
| ETERNAL | ETERNAL | INE758T01015 | EQ | 2025-04-09 | 2025-12-31 | 181 |
| GAIL | GAIL | INE129A01019 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| GODREJIND | GODREJIND | INE233A01035 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| GRANULES | GRANULES | INE101D01020 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| GRASIM | GRASIM | INE047A01021 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| HDFCAMC | HDFCAMC | INE127D01025 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| HINDALCO | HINDALCO | INE038A01020 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| IGIL | IGIL | INE0Q9301021 | EQ | 2024-12-20 | 2025-12-31 | 256 |
| INDIAMART | INDIAMART | INE933S01016 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| INDUSTOWER | INDUSTOWER | INE121J01017 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| INFY | INFY | INE009A01021 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| ITC | ITC | INE154A01025 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| JAINREC | JAINREC | INE0YD401026 | EQ | 2025-10-01 | 2025-12-31 | 62 |
| JSWINFRA | JSWINFRA | INE880J01026 | EQ | 2023-10-03 | 2025-12-31 | 559 |
| JUBLINGREA | JUBLINGREA | INE0BY001018 | BE | 2021-03-19 | 2021-04-05 | 10 |
| JUBLINGREA | JUBLINGREA | INE0BY001018 | EQ | 2021-04-06 | 2025-12-31 | 1177 |
| KAJARIACER | KAJARIACER | INE217B01036 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| KEI | KEI | INE878B01027 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| LAURUSLABS | LAURUSLABS | INE947Q01028 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| LT | LT | INE018A01030 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| LTM | LTI | INE214T01019 | EQ | 2021-01-01 | 2022-12-02 | 476 |
| LTM | LTIM | INE214T01019 | EQ | 2022-12-05 | 2025-12-31 | 764 |
| MAXHEALTH | MAXHEALTH | INE027H01010 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| MGL | MGL | INE002S01010 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| MPHASIS | MPHASIS | INE356A01018 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| NAM-INDIA | NAM-INDIA | INE298J01013 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| NAVA | NBVENTURES | INE725A01022 | EQ | 2021-01-01 | 2022-07-28 | 391 |
| NAVA | NAVA | INE725A01022 | EQ | 2022-07-29 | 2025-01-17 | 613 |
| NAVA | NAVA | INE725A01030 | EQ | 2025-01-20 | 2025-12-31 | 236 |
| NH | NH | INE410P01011 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| NHPC | NHPC | INE848E01016 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| NYKAA | NYKAA | INE388Y01029 | EQ | 2021-11-10 | 2025-12-31 | 1029 |
| PAGEIND | PAGEIND | INE761H01022 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| PFOCUS | PFOCUS | INE367G01038 | EQ | 2021-01-01 | 2025-12-31 | 1124 |
| PFOCUS | PFOCUS | INE367G01038 | BE | 2021-04-27 | 2024-10-07 | 116 |
| POLYCAB | POLYCAB | INE455K01017 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| POWERGRID | POWERGRID | INE752E01010 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| PRESTIGE | PRESTIGE | INE811K01011 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| RADICO | RADICO | INE944F01028 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| RAILTEL | RAILTEL | INE0DD101019 | EQ | 2021-02-26 | 2025-12-31 | 1201 |
| RVNL | RVNL | INE415G01027 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| SAIL | SAIL | INE114A01011 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| SHREECEM | SHREECEM | INE070A01015 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| SIGNATURE | SIGNATURE | INE903U01023 | EQ | 2023-09-27 | 2025-12-31 | 562 |
| SOLARINDS | SOLARINDS | INE343H01029 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| SRF | SRF | INE647A01010 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| SUNTV | SUNTV | INE424H01027 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| SYRMA | SYRMA | INE0DYJ01015 | EQ | 2022-08-26 | 2025-12-31 | 831 |
| TECHNOE | TECHNOE | INE285K01026 | EQ | 2021-01-01 | 2025-12-31 | 1177 |
| TECHNOE | TECHNOE | INE285K01026 | BE | 2024-06-07 | 2024-09-06 | 63 |
| TENNIND | TENNIND | INE19RI01016 | EQ | 2025-11-19 | 2025-12-31 | 30 |
| TITAN | TITAN | INE280A01028 | EQ | 2021-01-01 | 2025-12-31 | 1240 |
| TRIDENT | TRIDENT | INE064C01022 | EQ | 2021-01-01 | 2025-12-31 | 1179 |
| TRIDENT | TRIDENT | INE064C01022 | BE | 2022-01-21 | 2022-04-22 | 61 |
| UNOMINDA | MINDAIND | INE405E01023 | EQ | 2021-01-01 | 2022-08-04 | 396 |
| UNOMINDA | UNOMINDA | INE405E01023 | EQ | 2022-08-05 | 2025-12-31 | 844 |
| VBL | VBL | INE200M01013 | EQ | 2021-01-01 | 2023-06-14 | 607 |
| VBL | VBL | INE200M01021 | EQ | 2023-06-15 | 2024-09-11 | 309 |
| VBL | VBL | INE200M01039 | EQ | 2024-09-12 | 2025-12-31 | 324 |

## Regression

Focused tests: 6 passed. Full repository: 298 passed, 53 subtests passed in
183.27 seconds. Phase stops before export, adjustments or promotion of candidates.
