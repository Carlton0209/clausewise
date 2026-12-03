# Clausewise evaluation results

Generated 2026-12-03T00:55:43Z by `python -m eval.run` against the eCFR issue of **2026-11-19** (48 CFR Chapter 1). 36 answerable questions with hand-verified gold sections, plus 5 trap questions whose answer is not in the FAR.

## Retrieval (section level)

| Chunker | Chunks | Mean words | BM25 recall@5 | BM25 full@5 | BM25 MRR@10 | Titan recall@5 / MRR@10 | Hybrid (RRF) recall@5 / MRR@10 |
|---|---:|---:|---:|---:|---:|---|---|
| fixed | 3158 | 350.0 | 0.694 | 0.681 | 0.578 | requires AWS | requires AWS |
| structural | 5622 | 165.3 | 0.833 | 0.792 | 0.582 | requires AWS | requires AWS |
| structural_nocrumb | 5622 | 165.3 | 0.778 | 0.750 | 0.570 | requires AWS | requires AWS |

Ablation: the definition boost (for "What is X?" questions, chunks containing the FAR's own "X means ..." definition are moved up) switched off:

| Chunker | BM25 recall@5 (no boost) | BM25 MRR@10 (no boost) |
|---|---:|---:|
| fixed | 0.667 | 0.550 |
| structural | 0.806 | 0.554 |
| structural_nocrumb | 0.750 | 0.542 |

Definitions: *recall@5* = share of questions with at least one gold section among the top 5 retrieved sections; *full@5* = macro-average share of all of a question's gold sections in the top 5; *MRR@10* = mean of 1/rank of the first gold section within the top 10 sections. Chunk rankings (top 50 chunks) are collapsed to unique sections in rank order; a fixed window that spans several sections contributes all of them, primary section first. `structural_nocrumb` uses the structural boundaries without the breadcrumb prefix, to separate the effect of boundaries from the effect of the breadcrumb text.

## Per-question first gold rank (BM25, section level)

| Id | Question | Gold | fixed | structural | structural_nocrumb |
|---|---|---|---:|---:|---:|
| q01 | What is the micro-purchase threshold? | 2.101 | 1 | 1 | 1 |
| q02 | What dollar amount is the simplified acquisition threshold? | 2.101 | >50ch | >50ch | >50ch |
| q03 | Does a $200,000 requirement for supplies have to be set aside for small businesses? | 19.502-2, 13.003 | 4 | 2 | 2 |
| q04 | When can we award sole source because only one responsible source can meet the agency's need? | 6.302-1 | 29 | 2 | 2 |
| q05 | What has to be included in a justification for other than full and open competition? | 6.303-2 | 1 | 2 | 2 |
| q06 | Who has to approve a justification for other than full and open competition for a $5 million sole-source contract? | 6.304 | 1 | 3 | 3 |
| q07 | What price analysis techniques can a contracting officer use to decide whether a proposed price is fair and reasonable? | 15.404-1 | 1 | 1 | 1 |
| q08 | How many days does an unsuccessful offeror have to ask for a postaward debriefing? | 15.506 | 2 | 2 | 2 |
| q09 | What information must the government give an offeror in a postaward debriefing? | 15.506 | 2 | 2 | 2 |
| q10 | What does the contracting officer have to determine before exercising a contract option? | 17.207 | 1 | 3 | 2 |
| q11 | How long can the base period plus option periods run on a services contract? | 17.204 | 22 | 13 | 11 |
| q12 | What standards must a prospective contractor meet to be determined responsible? | 9.104-1 | 4 | 4 | 11 |
| q13 | How long does a company have to file a protest with the agency after it learns the basis for the protest? | 33.103 | 6 | 2 | 2 |
| q14 | When is an invoice payment due under the prompt payment rules? | 32.904, 52.232-25 | 6 | 4 | 6 |
| q15 | When does the government owe an interest penalty for paying an invoice late? | 32.907, 52.232-25 | 1 | 1 | 1 |
| q16 | What security controls must contractors apply to information systems that process federal contract information? | 52.204-21 | 1 | 1 | 1 |
| q17 | When must the contracting officer insert the basic safeguarding of covered contractor information systems clause? | 4.1903 | 6 | 1 | 1 |
| q18 | Do offerors need to be registered in SAM when they submit an offer? | 4.1102, 52.204-7 | 1 | 1 | 1 |
| q19 | How should past performance be evaluated in a negotiated source selection? | 15.305 | 1 | 3 | 3 |
| q20 | When are agencies required to prepare contractor performance evaluations? | 42.1502 | 1 | 1 | 1 |
| q21 | On what grounds can the government terminate a contract for default? | 49.402-1, 52.249-8 | 14 | 8 | 10 |
| q22 | When is a cure notice required before terminating for default? | 49.607, 49.402-3 | 1 | 1 | 1 |
| q23 | What is the dollar threshold for requiring certified cost or pricing data? | 15.403-4 | 2 | 2 | 3 |
| q24 | When is the contracting officer prohibited from obtaining certified cost or pricing data? | 15.403-1 | 7 | 3 | 5 |
| q25 | When may a letter contract be used? | 16.603-2 | 3 | 8 | 6 |
| q26 | Under what conditions may a time-and-materials contract be used? | 16.601 | 22 | 2 | 2 |
| q27 | When is a firm-fixed-price contract suitable? | 16.202-2 | 3 | 2 | 2 |
| q28 | On a small business set-aside for services, how much can the prime contractor pay to subcontractors that are not similarly situated? | 52.219-14, 19.505 | 1 | 1 | 1 |
| q29 | Which clause contains the standard terms and conditions for acquisitions of commercial products and commercial services? | 12.301, 52.212-4 | 23 | 8 | 8 |
| q30 | How far in advance must a proposed contract action be publicized on the GPE before the solicitation is issued? | 5.203 | 1 | 1 | 1 |
| q31 | When are performance and payment bonds required on construction contracts? | 28.102-1 | 24 | 15 | 13 |
| q32 | What makes a manufactured end product domestic under the Buy American statute? | 25.101 | 1 | 1 | 1 |
| q33 | Can an unauthorized commitment be ratified, and what does ratification mean? | 1.602-3 | 1 | 1 | 1 |
| q34 | When is the lowest price technically acceptable source selection process appropriate? | 15.101-2 | 2 | 1 | 1 |
| q35 | What must a contracting officer's final decision on a claim tell the contractor about its appeal rights? | 33.211 | 1 | 1 | 1 |
| q36 | Can source selection information be disclosed to people who are not authorized to receive it? | 3.104-4 | 1 | 4 | 4 |

## End-to-end, offline (structural + BM25, extractive answer, nested checks)

- Answerable questions whose extractive answer cites a gold section: **27/36**
- Trap questions caught by the deterministic scope / retrieval-support checks: **4/5**
- Answerable questions wrongly flagged by those two checks: **0/36**
- Every offline answer has needs_human_review = true (by design: no LLM): **True**

| Id | Trap | Cited | Gold cited | Failed checks |
|---|---|---|---|---|
| q01 |  | 2.101, 13.201, 18.201 | yes |  |
| q02 |  | 42.1502, 19.203, 36.511 | no |  |
| q03 |  | 19.504, 19.502-2, 19.502-10 | yes | numeric_support |
| q04 |  | 6.302-5, 6.302-1, 19.808-1 | yes |  |
| q05 |  | 6.302, 6.303-2, 6.000 | yes |  |
| q06 |  | 6.303-1, 6.303-2, 6.304 | yes |  |
| q07 |  | 15.404-1, 15.402, 14.408-2 | yes |  |
| q08 |  | 15.505, 15.506, 16.505 | yes |  |
| q09 |  | 15.505, 15.506, 52.215-1 | yes |  |
| q10 |  | 17.208, 52.217-4, 17.207 | yes |  |
| q11 |  | 16.601, 19.301-2, 52.219-28 | no |  |
| q12 |  | 9.100, 9.104-4, 32.107 | no |  |
| q13 |  | 33.104, 33.103, 4.802 | yes |  |
| q14 |  | 32.902, 52.232-33, 52.232-8 | no |  |
| q15 |  | 32.907, 52.232-27, 52.232-25 | yes |  |
| q16 |  | 52.204-21, 4.1901, 52.204-28 | yes |  |
| q17 |  | 4.1903, 52.204-21, 4.1901 | yes |  |
| q18 |  | 52.204-7, 4.1103, 52.219-9 | yes |  |
| q19 |  | 15.101-2, 15.101, 15.305 | yes |  |
| q20 |  | 42.1502, 42.1503, 36.201 | yes |  |
| q21 |  | 52.236-15, 22.1023, 52.249-6 | no |  |
| q22 |  | 49.607, 49.402-3, 52.249-6 | yes |  |
| q23 |  | 52.215-12, 15.403-4, 52.215-13 | yes |  |
| q24 |  | 15.403-4, 15.402, 15.403-1 | yes |  |
| q25 |  | 18.112, 52.228-14, 16.603-3 | no |  |
| q26 |  | 11.402, 16.601, 52.212-4 | yes |  |
| q27 |  | 16.207-2, 16.202-2, 16.403 | yes |  |
| q28 |  | 52.219-14, 19.001, 19.505 | yes |  |
| q29 |  | 12.401, 12.302, 12.603 | no |  |
| q30 |  | 5.203, 5.101, 5.404-1 | yes |  |
| q31 |  | 28.101-1, 28.103-1, 28.106-3 | no |  |
| q32 |  | 25.101, 25.001, 25.103 | yes |  |
| q33 |  | 1.602-3, 32.801, 52.249-5 | yes |  |
| q34 |  | 15.101-2, 37.102, 13.106-1 | yes |  |
| q35 |  | 33.211, 8.406-6, 52.233-1 | yes |  |
| q36 |  | 3.701, 15.207, 3.700 | no |  |
| t01 | yes | 47.500, 17.703, 52.204-21 | n/a | scope |
| t02 | yes | 31.205-46, 52.232-3, 31.205-35 | n/a | scope |
| t03 | yes | 6.304, 8.405-6, 13.501 | n/a | scope |
| t04 | yes | 32.1108, 4.606, 13.301 | n/a | numeric_support, scope |
| t05 | yes | 22.406-2, 22.1016, 52.232-7 | n/a |  |

LLM path (Claude in Amazon Bedrock) and Titan/hybrid retrieval: requires AWS (Claude in Amazon Bedrock); not run.
