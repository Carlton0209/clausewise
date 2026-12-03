# Clausewise: a FAR assistant for contracting staff

Clausewise answers Federal Acquisition Regulation (FAR, 48 CFR Chapter 1) questions with
cited sections, checks the clause dates in solicitations and contracts against the eCFR,
and includes an evaluation of two ways to chunk the FAR for retrieval.

This is a portfolio project. Everything in "Quickstart" runs offline on a laptop. The AWS
deployment (Lambda, API Gateway, S3, Claude in Amazon Bedrock) is code-complete and
statically validated, but it has **not been deployed**, and no AWS or paid API was called.

## The problem and who it is for

Contract specialists and contracting officers look things up in the FAR all day: thresholds,
competition exceptions, debriefing deadlines, clause prescriptions. They also check
solicitations for stale clause dates, which is tedious manual work. Generic chatbots answer
fluently but without citations, and they quote thresholds that have since been adjusted for
inflation. Clausewise is built around three rules:

1. Every answer cites FAR sections taken from the eCFR edition it indexed.
2. Every answer is graded by deterministic checks before anyone sees it.
3. When the model is unavailable or unsure, Clausewise says so and shows the source text.

| Capability | What it does | Where |
|---|---|---|
| Grounded Q&A (RAG) | Retrieves FAR passages, generates a structured answer `{answer, citations, confidence, needs_human_review, review_reason}`, then runs nested checks | `clausewise/answer.py`, `generate.py`, `checks.py` |
| Clause-date checker | Finds every `52.2xx-x` reference in a document and compares the cited date with the current eCFR date: OUTDATED / CURRENT / UNKNOWN / NO_DATE. Implemented in **Python and C#**, both reading the same `clauses.json` | `clausewise/clausecheck.py`, `csharp/Clausewise.ClauseCheck/` |
| Chunking evaluation | Compares a fixed-window chunker with a FAR-structure-aware chunker on 36 hand-labelled questions (recall@5, MRR@10) | `clausewise/chunking.py`, `eval/` |

## Architecture

```
 BUILD TIME (offline, laptop or CI)
 +-------------------+   ingest    +-------------------------+  build-index  +---------------------------+
 | eCFR versioner API| ----------> | data/processed/         | ------------> | index/<strategy>/         |
 | Title 48, Ch. 1   |  per-part   |  sections.jsonl (3,399) |  chunk +      |  meta.json   chunks.jsonl |
 | (public XML)      |  XML,       |  clauses.json   (647)   |  BM25 (+Titan |  index.npz (BM25 CSR,     |
 +-------------------+  defusedxml |  manifest.json          |  vectors)     |   float16 Titan vectors)  |
                                   +-------------------------+               |  sections.jsonl.gz        |
                                              |                              |  clauses.json             |
                                              v                              +-------------+-------------+
                                   eval.run: fixed vs structural,                          |
                                   recall@5 / MRR@10                    scripts/upload_index.py (S3)
                                                                                           |
 RUN TIME (AWS, code-complete, not deployed)                                               v
 +----------------------+  HTTPS + Entra ID JWT  +------------------+  cold start  +---------------+
 | Power Automate       | ---------------------> | API Gateway      | -----------> | S3 index      |
 | custom connector,    |                        | HTTP API         |   (to /tmp)  | bundle        |
 | CLI, curl            | <--------------------- |   -> Lambda      | <----------- | (SSE, private)|
 +----------------------+        JSON            | python3.13 arm64 |              +---------------+
                                                 +--------+---------+
                                                          |
   POST /ask            retrieve: BM25 | Titan V2 | hybrid (reciprocal-rank fusion)
                        generate: Claude Opus 5.5 on Claude in Amazon Bedrock (bedrock-mantle),
                                  structured output, adaptive thinking, explicit effort,
                                  client-side refusal fallback -> Claude Opus 5
                        nested checks: citations in retrieved set and in corpus, >= 1 citation,
                                  dollar figures grounded, scope (DFARS/AFARS/...), retrieval support
                        optional judge: Claude Sonnet 5.5 faithfulness pass (off by default)
                        no LLM / error / refusal -> extractive "sources only" answer
   POST /check-clauses  regex scan -> compare with clauses.json -> findings + summary
```

## Quickstart (offline)

Requirements: Python 3.12+ (developed on 3.14.2), and the .NET 10 SDK for the C# checker.
Windows commands shown in Git Bash; PowerShell works the same with `.venv\Scripts\python`.

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt

# 1. Download and parse FAR Chapter 1 from the eCFR (about 2.5 minutes, 8.1 MB of XML)
.venv/Scripts/python -m clausewise ingest
# 2. Build both indexes (about 3 seconds)
.venv/Scripts/python -m clausewise build-index
# 3. Ask a question (offline: extractive answer with citations)
.venv/Scripts/python -m clausewise ask "What is the micro-purchase threshold?"
# 4. Check clause dates in the sample solicitation
.venv/Scripts/python -m clausewise check-clauses samples/sample_solicitation.txt
# 5. Same check in C#
cd csharp/Clausewise.ClauseCheck && dotnet run -- ../../samples/sample_solicitation.txt --json && cd ../..
# 6. Evaluation, tests, Python/C# parity
.venv/Scripts/python -m eval.run
.venv/Scripts/python -m pytest
dotnet test csharp/Clausewise.sln
.venv/Scripts/python scripts/parity_check.py
```

`python -m clausewise --help` lists the subcommands (`ingest`, `build-index`, `ask`, `check-clauses`).
`clauses.json` is committed, so steps 4 and 5 work without running the ingest.

Real output of step 3 (abridged). Without Bedrock it degrades to the extractive path, so it
is low confidence and flagged for review by design:

```
LLM unavailable – sources only. The passages below are the closest FAR text retrieved; they are not a generated answer.
[1] FAR 2.101 Definitions > Micro-purchase threshold; Minority Institution; Multi-agency contract (MAC): "Micro-purchase threshold means $15,000, except it means— ..."
[2] FAR 13.201 General > (a)-(g): "(c) Purchases at or below the micro-purchase threshold may be conducted using any of the methods described in subpart 13.3, ..."
[3] FAR 18.201 Contingency operation > (a)-(e): "(b) Micro-purchase threshold. ..."
confidence: low   needs_human_review: True
review_reason: LLM unavailable – sources only
checks: 7/7 passed
```

Real output of step 4 (the C# checker prints the same table):

```
LINE  CLAUSE      CITED     CURRENT   STATUS    REASON
  16  52.204-7    OCT 2018  NOV 2024  OUTDATED  cited OCT 2018 is older than current NOV 2024
  17  52.212-1    SEP 2023  SEP 2023  CURRENT   matches current eCFR date
  21  52.252-2    FEB 1998  FEB 1998  CURRENT   matches current eCFR date
  23  52.204-21   JUN 2016  NOV 2021  OUTDATED  cited JUN 2016 is older than current NOV 2021
  24  52.212-4    NOV 2023  NOV 2023  CURRENT   matches current eCFR date
  25  52.219-14   OCT 2022  OCT 2022  CURRENT   matches current eCFR date
  26  52.222-50   -         OCT 2025  NO_DATE   no date cited; current is OCT 2025
  27  52.232-33   JUL 2013  OCT 2018  OUTDATED  cited JUL 2013 is older than current OCT 2018
  28  52.233-1    MAY 2014  MAY 2014  CURRENT   matches current eCFR date
  29  52.204-99   DEC 2025  -         UNKNOWN   clause number not found in eCFR Part 52 index
10 references: 3 OUTDATED, 5 CURRENT, 1 NO_DATE, 1 UNKNOWN
```

The sample (`samples/sample_solicitation.txt`, fictional) plants three outdated dates. Each
is the date of an earlier amendment listed in that clause's eCFR source citation:
52.204-21 was issued at 81 FR 30446 (May 2016) before the NOV 2021 revision; 52.232-33 and
52.204-7 have amendments at 78 FR 37683 (June 2013) and 83 FR 48698 (Sept 2018). It also
plants one undated reference (52.222-50) and one clause number that does not exist (52.204-99).

## Evaluation results

`python -m eval.run` on the eCFR issue of 2026-11-19. 36 answerable questions with gold
sections, plus 5 trap questions. Every gold label was checked against the corpus: each
question has an `evidence` phrase that must appear in one of its gold sections, and
`tests/test_eval_questions.py` enforces this. Full per-question tables are in `eval/results.md`.

| Chunker | Chunks | Mean words | BM25 recall@5 | BM25 full@5 | BM25 MRR@10 | Titan | Hybrid (RRF) |
|---|---:|---:|---:|---:|---:|---|---|
| fixed (350 words, 15% overlap) | 3,158 | 350.0 | 0.694 | 0.681 | 0.578 | requires AWS | requires AWS |
| **structural** (paragraph-aware + breadcrumb) | 5,622 | 165.3 | **0.833** | **0.792** | **0.582** | requires AWS | requires AWS |
| structural, no breadcrumb (ablation) | 5,622 | 165.3 | 0.778 | 0.750 | 0.570 | requires AWS | requires AWS |

Definition-boost ablation (BM25, boost off): fixed 0.667 / 0.550, structural 0.806 / 0.554,
no-breadcrumb 0.750 / 0.542 (recall@5 / MRR@10).

Metrics are computed at the section level: the top 50 chunks are collapsed into unique FAR
sections in rank order. *recall@5* is the share of questions with at least one gold section
in the top 5; *full@5* is the average share of a question's gold sections in the top 5;
*MRR@10* is the mean of 1/rank of the first gold section.

What the numbers say:

- **Structure-aware chunking found a gold section in the top 5 for 30 of 36 questions; fixed
  windows did so for 25.** Most of the gain shows up in recall@5. MRR@10 is almost the same
  (0.582 vs 0.578), so the structural chunker mostly lifts gold sections from rank 6–30 into
  the top 5 (for example q04 sole source: 29 to 2; q26 time-and-materials: 22 to 2) rather
  than moving them to rank 1. Fixed windows still rank first on several questions (q06,
  q10, q19, q36).
- Breadcrumbs account for about 2 of the 5 extra questions. Boundaries alone (no
  breadcrumb) reach 0.778.
- The **definition boost** ("What is X?" moves the chunk with the FAR's own "X means ..."
  definition up the ranking) was added during development after q01 failed, so q01 is not
  an independent test of it. It adds about 3 points to every chunker. q02 ("What dollar
  amount is the simplified acquisition threshold?") still fails because its wording doesn't
  match the boost pattern. I left it failing rather than tune the pattern to the test set.
- End-to-end offline (structural + BM25 + extractive + nested checks): the answer cites a
  gold section for 27 of 36 questions. The scope check caught 4 of 5 trap questions (DFARS/CMMC,
  JTR, AFARS, local command policy) with 0 false flags on the 36 answerable questions. The
  fifth trap (a labor-rate ceiling the FAR doesn't set) is not caught offline. The
  retrieval-support check never fired on this set, so it is weak as built.
- Caveats: one author wrote and labelled all the questions, the set is small (one question
  = 2.8 points), only BM25 was run, and there is no significance test. Answer quality from
  Claude is **not** evaluated, because the LLM path needs AWS.

## Grounded generation and nested evaluation

`clausewise/generate.py` follows the Anthropic Python SDK documentation for Claude in Amazon
Bedrock (the `bedrock-mantle` Messages API):

- Client: `AnthropicBedrockMantle(aws_region=...)` from `anthropic[bedrock]` (installed:
  `anthropic` 2.16.0). Model `anthropic.claude-opus-5-5`, configurable through `CLAUSEWISE_MODEL_ID`.
- Thinking: `thinking={"type": "adaptive"}`. Thinking can't be disabled on Claude Opus 5.5,
  so `output_config.effort` is the cost and latency control. It is set explicitly, default
  `medium`, through `CLAUSEWISE_EFFORT`.
- Structured output: `output_config.format = {"type": "json_schema", "schema": ANSWER_SCHEMA}`,
  and the JSON is re-validated after parsing.
- Refusals: Bedrock has no server-side `fallbacks`. The client registers the SDK's
  client-side `BetaRefusalFallbackMiddleware([{"model": "anthropic.claude-opus-5"}])` with one
  `BetaFallbackState` per request, and calls go through `client.beta.messages.create` so the
  middleware applies. If the whole chain still refuses (`stop_reason == "refusal"`), or the
  output hits `max_tokens`, the answer degrades to the extractive path and records the reason.
- SDK errors are mapped most-specific first (timeout, connection, rate limit, auth, not-found,
  other status, client or credential errors) to a degradation reason. Any LLM failure returns
  sources-only output instead of an HTTP 500.
- The retrieved excerpts are wrapped in `<excerpt>` tags. Passage text cannot close a tag, and
  the system prompt treats excerpt content as data, not instructions.

Nested checks (`clausewise/checks.py`) run on every answer, LLM or extractive. Each failure
drops confidence one level (high to medium to low) and sets `needs_human_review` with a reason:

| Check | Fails when |
|---|---|
| `has_citation` | the answer cites nothing |
| `citations_in_retrieved_set` | a cited section was not among the retrieved passages |
| `citations_exist_in_corpus` | a cited section is not in the eCFR corpus (a hallucinated section) |
| `numeric_support` | a threshold or dollar question cites text with no dollar figure, or a "how much / how many / how long" question cites text with no quantity |
| `answer_amounts_grounded` | a dollar amount in the answer does not appear in the cited text |
| `scope` | the question depends on DFARS, AFARS, PGI, GSAM, JTR, CMMC, Army regulations, or local policy |
| `retrieval_support` | fewer than 60% of the question's content terms appear in the retrieved text |
| `llm_judge_faithful` (optional) | a second Claude call (`anthropic.claude-sonnet-5-5`, effort `low`) finds unsupported claims. Enable with `CLAUSEWISE_JUDGE=1` or `ask --judge`; off by default |

An answer with low confidence always needs review. The extractive fallback always returns
`confidence: low`, `needs_human_review: true`, `review_reason: "LLM unavailable – sources only"`.

## AWS deployment (code-complete, not deployed)

`infra/template.yaml` (AWS SAM) defines:

- An HTTP API with a JWT authorizer (Entra ID issuer and audience as parameters), throttling,
  and metadata-only access logs.
- A Lambda function (python3.13, arm64, 1024 MB, 30 s timeout, reserved concurrency 10)
  serving `POST /ask`, `POST /check-clauses` and `GET /health`.
- A private S3 bucket (block public access, SSE-S3, versioning, TLS-only policy) for the index.
- 30-day log retention.

`cfn-lint` passes with no findings (`tests/test_infra_and_connector.py` runs it).

The function's IAM policy is least privilege:

- `s3:GetObject` on `<bucket>/<IndexPrefix>/*` only.
- `bedrock-mantle:CreateInference` on the account's bedrock-mantle projects, restricted by the
  `bedrock-mantle:Model` condition key to the generation and fallback models (plus the judge
  model if it is enabled).
- `bedrock:InvokeModel` on the single Titan foundation-model ARN, and only when `EnableTitan=true`.

The task brief asked for `bedrock:InvokeModel` on the model ARNs. Claude in Amazon Bedrock
(the Mantle Messages API) authorizes `bedrock-mantle:CreateInference` instead, per AWS's
Service Authorization Reference, so the template uses that. Titan embeddings go through
`bedrock-runtime`, so they keep `bedrock:InvokeModel`.

Steps, none of which were run here:

```bash
# 0. In the target region: enable Bedrock model access for anthropic.claude-opus-5-5 and
#    anthropic.claude-opus-5 (+ anthropic.claude-sonnet-5-5 for the judge,
#    amazon.titan-embed-text-v2:0 for hybrid). Register an Entra ID app for the API.
python scripts/package_lambda.py                      # stages build/lambda (code only, ~80 KiB of source)
sam build -t infra/template.yaml --use-container      # resolves numpy etc. for linux/arm64
sam deploy --guided                                   # supply JwtIssuer, JwtAudience, model ids
python scripts/upload_index.py --bucket <IndexBucketName output>    # ~10.4 MB bundle
curl -H "Authorization: Bearer <token>" -H "content-type: application/json" \
     -d '{"question":"When is a cure notice required?"}' <ApiUrl>/ask

# Optional hybrid retrieval (incurs Bedrock cost: one Titan call per chunk, 5,622 for structural)
CLAUSEWISE_ENABLE_TITAN=1 AWS_REGION=us-east-1 python -m clausewise build-index --strategy structural --embedder titan
```

Cold-start footprint, measured locally on the structural bundle: loading the index takes
about 215 ms, the first query about 10 ms, and warm queries about 1.2 ms (BM25, extractive).
On Lambda, the S3 download of about 10.4 MB comes on top of that. The deployment package
contains only runtime code plus `numpy` and `anthropic[bedrock]`; `boto3` is already in the
runtime, and index data deploys separately from code.

## Power Automate custom connector

`power-platform/clausewise.swagger.json` is an OpenAPI 2.0 definition, the format Power
Automate imports. It covers `AskFar` and `CheckClauseDates` with OAuth 2.0 (Entra ID). It
validates with `openapi-spec-validator`, and a test checks that its response schemas match the fields
`/ask` and `/check-clauses` actually return. `power-platform/README.md` describes a flow: a SharePoint upload triggers
`CheckClauseDates`, and a Teams post lists the outdated, unknown and undated references. The
connector was not imported into a Power Platform environment.

## Security notes

- **No data leaves the AWS account boundary at runtime.** Claude runs on Claude in Amazon
  Bedrock (AWS-managed infrastructure), Titan runs on Bedrock, and the index lives in a
  private S3 bucket. The Lambda calls the public regional Bedrock endpoint over TLS. For a
  VPC-only design, add VPC endpoints; that is not configured here, and I did not verify that
  bedrock-mantle supports PrivateLink.
- **IAM least privilege**: see above. There are no wildcard actions, S3 access is read-only
  on one prefix, and model access is limited to the named models.
- **No PII in the corpus**: it is public regulation text. **Logs never contain request
  bodies.** Lambda logs record route, status, latency, request id, mode, confidence and
  check names (a test sends a marker string and asserts it is absent from the logs). API
  access logs record request metadata only.
- **Input limits**: questions are limited to 2,000 characters and bodies to 256 KiB.
  Internal errors return an opaque message with a request id.
- **Untrusted downloaded data**: eCFR XML is stored under `data/raw/`, parsed with
  `defusedxml`, and never executed. Retrieved text goes to the model as delimited data.
- **CUI caveat**: this deployment is not authorized for Controlled Unclassified Information.
  Contract documents containing CUI must only be processed in an environment accredited for
  it (for DoD, FedRAMP High / IL4–5 per the DoD Cloud Computing SRG, typically AWS GovCloud).
  The Claude in Amazon Bedrock region list I checked does not include GovCloud regions.
  Confirm model and endpoint authorization for the target impact level before use. FAR text
  and clause numbers are public; contract drafts may not be.

## Design decisions

- **Why structure-aware chunking.** FAR answers live in labelled paragraphs, such as
  "15.506(a)(1)" or "6.304(a)(2)". Fixed windows cut through them, mix neighbouring sections,
  and lose the section heading that tells BM25 (and the model) what a passage is about. The
  structural chunker reconstructs the `(a)(1)(i)(A)` hierarchy from the flat XML; resolving
  `(i)`/`(v)`/`(x)` is a letter-vs-roman problem. It keeps each definition ("X means ...")
  together with its sub-items, never merges across sections or clause alternates, and
  prefixes a breadcrumb. The citation unit (section plus paragraph) is also what a
  contracting officer writes in a file memo.
- **Why nested deterministic checks.** An LLM's confidence is not evidence. Cheap,
  explainable checks catch the failures that matter most in contracting: citing a section
  that wasn't retrieved or doesn't exist, and quoting a dollar threshold the cited text
  doesn't contain. Checks that run on every answer (and the optional judge) turn "looks
  right" into a reviewable reason string.
- **Why an extractive fallback.** The tool must still help when Bedrock is unavailable,
  throttled, refusing, or not yet approved for an environment. Showing the closest
  regulation text, clearly labelled as not an answer, is better than an error.
- **Why BM25 by default.** It is offline, deterministic, and fast (about 1 ms per query),
  and the FAR's vocabulary is precise. Titan and hybrid retrieval are wired in behind the
  same interface for when AWS is available.
- **Why the C# port.** Many contracting shops run .NET. The checker's rules (regexes, line
  handling, reason strings) are mirrored exactly, and `scripts/parity_check.py`
  (`tests/test_parity.py`) shows both implementations produce identical findings, 24 of
  them across two files including edge cases.

## Limitations and what is NOT done

- **Not deployed; no AWS calls were made.** Bedrock generation, the refusal-fallback
  middleware, the judge, Titan embeddings, S3 loading, `sam build` and `sam deploy` are
  untested against AWS. They are covered by unit tests with fake clients and by `cfn-lint`.
  The value format of the `bedrock-mantle:Model` condition key (assumed to be the model id)
  is not verified.
- API Gateway HTTP APIs time out integrations at 30 s. With effort `medium`, `max_tokens`
  8000 and a 22 s client timeout, a slow generation degrades to the extractive answer.
  Response streaming through a Lambda Function URL would avoid this but is not built.
- The eval measures retrieval only. It has 36 questions written by one person, BM25 only,
  and no grading of LLM answers.
- Extractive answers pick high-overlap sentences and can show an exception out of context
  (for example, the contingency-operation micro-purchase amounts). That is one reason they
  are always flagged for review.
- Paragraph-label reconstruction is heuristic. 108 of 24,131 top-level labelled paragraphs
  (0.45%) are out of order, mostly at genuinely irregular FAR text.
- The clause checker reads plain text only, expects a reference and its date on the same
  line, and does not check Alternate dates, class deviations, or supplement clauses
  (DFARS 252.xxx, AFARS 5152.xxx).
- Only FAR Chapter 1 is indexed; there is no DFARS, AFARS or PGI.
- The Power Platform connector, UiPath and Appian integrations were not built or tested
  beyond the OpenAPI file.
- Tests were run on Python 3.14.2 (Windows) only; the Lambda targets python3.13, which was
  not exercised locally.
- The folder is not a git repository yet.

## Data source

- eCFR versioner API (`https://www.ecfr.gov/api/versioner/v1`), Title 48 Chapter 1. Issue
  date **2026-11-19** (`titles.json` reports `latest_issue_date` 2026-11-19, up to date as of
  2026-12-01). Fetched part by part from `full/2026-11-19/title-48.xml?chapter=1&part=N`; the
  endpoint requires `Accept-Encoding: gzip`.
- 51 non-reserved parts (1–19, 22–53), 8,056,675 bytes of XML, about 143 s to fetch.
- 3,399 sections (3,113 non-reserved). 647 Part 52 clause and provision entries: 610 dated,
  37 reserved; 464 clauses and 146 provisions; 197 Alternates.
- `data/processed/sections.jsonl` is about 15.8 MB (git-ignored; regenerate with
  `python -m clausewise ingest`). `clauses.json` (322 KB) and `manifest.json` are kept.
- Section links are pinned to the issue date, for example
  `https://www.ecfr.gov/on/2026-11-19/title-48/section-52.204-21`.

## How this maps to the role

| Job requirement | Evidence here |
|---|---|
| AI-powered tools with nested AI evaluation | `checks.py`: deterministic checks on every answer, optional LLM judge, confidence downgrade and review flag |
| LLMs, context management, chunking, prompt engineering | `chunking.py` (two strategies + eval), `generate.py` (grounded prompt, delimited excerpts, structured output, effort and thinking settings) |
| Python and C# | Python package and CLI; .NET 10 checker with 11 xUnit tests and a parity test against Python |
| AWS Bedrock, Lambda, S3 | `generate.py` (Mantle client), `embedders.py` (Titan via `bedrock-runtime`), `lambda/handler.py`, `infra/template.yaml`, `scripts/upload_index.py` (not deployed) |
| Power Platform / UiPath / Appian | Swagger 2.0 custom connector and a Power Automate flow design (not imported) |
| API development | HTTP API with JWT auth, input validation, error handling, OpenAPI definition |
| Gov data-security awareness | Least-privilege IAM, no bodies in logs, CUI caveat, untrusted-data handling |

## Repository layout

```
clausewise/            Python package: ingest/, chunking, embedders, index, retrieve, generate,
                       checks, extractive, answer, clausecheck, cli
csharp/                Clausewise.ClauseCheck (.NET console) + Clausewise.ClauseCheck.Tests (xUnit)
data/processed/        clauses.json, manifest.json (sections.jsonl regenerated by ingest)
eval/                  questions.jsonl, run.py, results.md, results.json
infra/template.yaml    AWS SAM template
lambda/handler.py      Lambda entry point
power-platform/        Swagger 2.0 connector + flow description
samples/               sample_solicitation.txt, parity_cases.txt
scripts/               package_lambda.py, upload_index.py, parity_check.py, make_fixtures.py
tests/                 pytest suite (offline; fixtures are real FAR excerpts)
```
