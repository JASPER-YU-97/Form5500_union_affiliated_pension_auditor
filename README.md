# Union-affiliated plans and their auditors — a Form 5500 data note

**Jasper Zhongtian Yu · 22 December 2026**


## 1. What this is

Reading Qingkai Dong's JAR paper (with Anthony Le) on financial reporting mandates and labor
unions, I wanted to see the other federal report a union-affiliated trust files: the ERISA Form

5500. The LM-2 is the union's report; the 5500 is the plan's, and it adds an independent
      auditor's opinion and a Schedule C list of the plan's service providers. This note describes a
      plan-level panel built from DOL's 2022 bulk files, and the descriptive facts about the audit side
      that came out. It is exploratory, not a replication. The code in this repository rebuilds the
      panel from the raw zips in about 35 seconds.

## 2. Data and sample

DOL EBSA Form 5500 datasets (askebsa.dol.gov), plan year 2022, Latest filings: F_5500 main form
(244,024 filings; ACK_ID unique), Schedule H (100,641 rows), Schedule R (112,269), Schedule C
Part 1 Item 1 (155,608). Files are streamed from the zips; tables join on ACK_ID.

Groups follow TYPE_PLAN_ENTITY_CD (1 = multiemployer) and COLLECTIVE_BARGAIN_IND. The
multiemployer flag is cross-checked against Schedule MB vs SB attachment (1,195 vs 0 plans) and
sponsor names (union, council, local, trust …).

**Table 1 — Sample, Form 5500 2022 Latest**

|                         | Multiemployer | Single-employer, CB | Single-employer, non-CB |
| ----------------------- | ------------: | ------------------: | ----------------------: |
| Plans                   |         4,705 |               6,792 |                 218,748 |
| Participants            |        24.6 M |              30.4 M |                 199.2 M |
| Median participants     |         1,166 |                 629 |                     164 |
| With Schedule H         |         4,314 |               4,602 |                  79,249 |
| With Schedule H opinion |         4,307 |               4,588 |                  78,612 |

## 3. What comes out

Table 2 summarizes the audit side for the three groups; Figure 1 plots the first, fifth and last
rows.

**Table 2 — Audit outcomes**

|                                | Multiemployer | Single-employer, CB | Single-employer, non-CB |
| ------------------------------ | ------------: | ------------------: | ----------------------: |
| Full-scope audit (%)           |          91.8 |                15.5 |                     7.7 |
| Qualified opinion (%)          |           1.0 |                 0.3 |                     0.3 |
| Disclaimer of opinion (%)      |           0.8 |                 3.2 |                     4.0 |
| Median professional fee ($)    |       101,470 |              62,007 |                  18,829 |
| Median fee per participant ($) |          73.9 |                62.2 |                    45.0 |
| Distinct auditors              |           513 |                 943 |                   8,934 |
| Top-10 auditor share (%)       |          39.7 |                31.1 |                    19.0 |

![Figure 1 — audit scope, fees and auditor concentration](fig_summary.png)

- **Scope.** 91.8% of multiemployer plans report no limited-scope election (29 CFR 2520.103-8 /
  103-12), against 15.5% of CB single-employer plans and 7.7% of other single-employer plans.
- **Fee.** Median professional fee $101,470, or $73.9 per participant, against $18,829 and $45.0
  for non-CB single-employer plans. Fee fields are blank in 2.6% of multiemployer filings (59.2%
  for single non-CB) and zero in 0.2% (22.3%); blanks and zeros are kept out of the median and
  reported separately.
- **Auditors.** 513 firms audit the 4,307 multiemployer plans with an opinion; the ten largest
  audit 39.7% of them — Novak Francella 6.9%, Calibre CPA Group 6.7%, Legacy Professionals 6.1%,
  Miller Kaplan Arase 5.5%, WithumSmith+Brown 4.5%. The same ten-firm share is 19.0% among
  single-employer non-CB plans, which use 8,934 firms.

## 4. Definitions and validation

- **Audited** = Schedule H accountant opinion code non-blank (`ACCTNT_OPINION_TYPE_CD`:
  1 unqualified, 2 qualified, 3 disclaimer, 4 adverse).
- **Scope** flags: `ACCT_PERF_LTD_AUDIT_103_8_IND`, `ACCT_PERF_LTD_AUDIT_103_12_IND`,
  `ACCT_PERF_NOT_LTD_AUDIT_IND`. The older `ACCT_PERFORMED_LTD_AUDIT_IND` is empty in 2022 and
  is not used.
- **Fee** `PROFESSIONAL_FEES_AMT`; **participants** `TOT_PARTCP_BOY_CNT` (beginning of year);
  **auditor** `ACCOUNTANT_FIRM_NAME` (upper-cased; punctuation and PLLC/LLP/LLC/PC/PA/LTD/INC
  suffixes stripped).
- **Checks** (all in `validation.json`): ACK_ID unique 244,024 / 244,024; 99.8% of
  multiemployer Schedule H filings have an opinion; among audited filings where both scope flags
  are non-blank (35,839), 99.5% are complementary (multiemployer: 753 filings, 99.6%).

## 5. What is not here, and what I would do next

No identifier links a plan to its union's OLMS filings (LM-2/LM-3, trust reports): the only key
is sponsor name plus city/state. That crosswalk — and a 2000–2024 panel with the 2004 LM-2
revision as a break — is the next step, and the one I would do first. One year only; no causal
claim; firm names are only lightly normalized.
