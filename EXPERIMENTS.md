# Technical experiment report

## 1. Problem statement

Text-to-SQL systems translate natural-language questions into executable database queries. A plausible query can still be syntactically invalid, reference nonexistent schema elements, return the wrong result, expose provider failures as application failures, or attempt an unsafe database operation. This project studies a bounded LangGraph workflow that generates SQLite SQL, executes it through a read-only boundary, optionally repairs SQL rejected by SQLite, and evaluates generated results against reference-query results.

The experimental scope is the Chinook music-store database. The project is an engineering and development benchmark, not evidence of accuracy on arbitrary databases or user populations.

## 2. Research questions

1. **Result correctness:** On the 36 automatically scored development prompts, how often does generated SQL return the same result as reference SQL?
2. **Wording robustness:** Within 12 matched intent families, does accuracy change across precise, conversational, and noisy wording?
3. **Self-correction:** Does allowing zero, one, or two execution-error repairs improve result correctness, and at what latency, token, and cost overhead?
4. **Schema retrieval:** How much schema context can lexical or vector retrieval remove while retaining every table used by the reference SQL?
5. **Provider reliability:** How often do transport and rate-limit failures prevent otherwise scoreable work, and how much latency comes from pacing and backoff?
6. **Execution safety:** Can the application preserve legitimate analytical queries while blocking writes, schema changes, attachment, extension loading, multiple statements, excessive work, and excessive results?
7. **Behavioral handling:** Does the workflow clarify ambiguous questions and reject unsupported or unavailable requests appropriately?

Only questions 1, 2, 4, 5, and the software behavior of question 6 currently have measured evidence. The paired live experiment required for question 3 has been implemented but has not produced a saved live artifact. The 24 behavioral cases for question 7 remain unreviewed.

## 3. Architecture

```mermaid
flowchart TD
    Q[Question] --> S[Schema selection]
    S --> G[Generate SQL]
    G --> X[Read-only SQLite execution]
    X -->|SQLite error and budget remains| C[Self-correct SQL]
    C --> X
    X -->|Success| F[Format response]
    X -->|Three failed executions| Z[Graceful failure]
    G -->|Provider failure| Z
    C -->|Provider failure| Z
    F --> A[Answer]
    X --> E[Result evaluator]
    R[Reference SQL] --> E
```

`AgentState` carries the question, selected schema, generated SQL, execution result, sanitized execution error, failed-execution count, final answer, attempt history, correction duration, provider error type, and model-call telemetry. The graph permits one initial execution and at most two corrected executions. It repairs only SQL that SQLite rejects. Executable but semantically incorrect SQL proceeds to formatting and is detected only by offline evaluation.

Reference SQL is evaluated outside the graph and is never included in generation or repair prompts.

## 4. Dataset description

The question bank contains 60 authored cases:

| Slice | Cases | Independence and scoring |
| --- | ---: | --- |
| Precise SQL questions | 12 | Result comparison |
| Conversational variants | 12 | Matched paraphrases of the same 12 intents |
| Noisy variants | 12 | Matched typo/fragment variants of the same 12 intents |
| Behavioral diagnostics | 24 | Human rubric; three cases in each of eight categories |

The 36 SQL prompts represent 12 intent families, not 36 independent tasks. The behavioral categories are ambiguous metric, missing scope, missing context, conflicting instructions, unavailable data, false premise, unsupported request, and read-only boundary.

The SQL families include joins, aggregation, grouping, ordering, tie-breaking, outer joins, subqueries, anti-joins, distinct results, and empty expected results. The database is Chinook SQLite with 11 application tables.

Artifacts for the two reported live runs record:

- question-bank version: `1.0`;
- question-bank SHA-256: `cf3339d4ba208a6e4559ea2e2fb0dda933bc156842ace143a73601ec6c4b350e`;
- database SHA-256: `bdf635be69850bd3be09c9a2dbeef7ddfb80036bd3ef3381383cd03b61e4a61a`.

These are development and diagnostic cases. They were visible during implementation, reuse reference SQL from the original development suite, and do not constitute a held-out public benchmark.

## 5. Evaluation methodology

For each automatically scored case, the evaluator executes the reference SQL against the checksum-identified database, runs the agent from fresh state, and compares the final generated result with the reference result.

Comparison is positional by column and preserves row multiplicity. Ordered cases compare rows in sequence. Unordered cases use bipartite matching, which preserves duplicates while handling floating-point tolerance without greedy matching errors. Numeric comparison uses `rel_tol=1e-9` and `abs_tol=1e-6`. `NULL` matches only `NULL`, strings do not match numbers, and column-count mismatches fail. Column aliases are ignored.

The reported metrics distinguish:

- generation/provider failure;
- initial SQLite execution failure;
- successful SQL execution;
- result correctness;
- execution recovery after repair;
- correct-result rescue after repair;
- response-formatting failure.

Provider failures remain in the SQL-accuracy denominator. Behavioral cases do not contribute to SQL accuracy and require human review against case-specific criteria. Natural-language answer faithfulness is not automatically scored.

## 6. Baseline configuration

The two primary live artifacts used this configuration:

| Property | Value |
| --- | --- |
| Provider | Groq |
| Model | `openai/gpt-oss-120b` |
| Temperature | `0` |
| Python | `3.14.7` |
| LangGraph | `1.2.11` |
| langchain-core | `1.6.2` |
| langchain-groq | `1.1.3` |
| Schema context | Complete Chinook schema |
| Maximum model output | 2,048 tokens |
| Model-call timeout | 30 seconds |
| Request-start pacing | 20 per minute per process |
| HTTP 429 retries | 3 per logical call |
| Maximum rate-limit wait | 120 seconds per logical call |
| SQL repair budget | At most two repairs after the initial execution |

Both live artifacts contain source-file hashes that match Git commit `104be680f0055cad0feed76f4cd6cbc04f5f624a`. The current default model in `.env.example` is `llama-3.1-8b-instant`; it was not the model used for these reported results.

## 7. Self-correction experiments

The production graph supports two repair attempts, and a paired experiment runner now records nested endpoints for zero, one, and two repairs from the same initial generation. It measures execution success, result correctness, rescues, regressions, failed repairs, added latency, token deltas, and optional cost.

There is currently **no saved live paired-correction artifact**. The two primary live runs had zero initial SQLite failures among all 72 scored SQL prompts, so self-correction success, execution recovery, and average retry latency are undefined for those prompts. Repair calls observed during the live runs belonged to behavioral diagnostics and cannot establish SQL-result improvement because those cases have no reference result and remain unreviewed.

Scripted tests demonstrate that the mechanism:

- rescues a deliberately invalid first query when the scripted repair is correct;
- can require two repairs;
- stops after an executable but incorrect repair;
- retains provider failures in all denominators;
- produces evidence-bounded reports.

These tests validate implementation behavior, not model repair effectiveness. No claim that self-correction improves live Text-to-SQL accuracy is supported yet.

## 8. Schema retrieval experiments

The retrieval-only experiment compares full schema, BM25-style lexical ranking, and a deterministic feature-hashed lexical-vector baseline. Ranked seed tables are expanded using foreign-key relationships. Gold tables are obtained by compiling `EXPLAIN <reference SQL>` with a SQLite authorizer; gold SQL is not supplied to retrieval.

The saved sweep covers the same 36 scored prompts and makes no model calls:

| Top k | Strategy | Mean table recall | Complete recall | Schema characters supplied |
| ---: | --- | ---: | ---: | ---: |
| 2 | Lexical | 93.5% | 83.3% | 45.6% |
| 2 | Hashing vector | 93.9% | 83.3% | 49.1% |
| 3 | Lexical | 96.5% | 88.9% | 60.3% |
| 3 | Hashing vector | 96.2% | 86.1% | 64.8% |
| 4 | Lexical | 98.9% | 94.4% | 78.0% |
| 4 | Hashing vector | 98.1% | 91.7% | 75.1% |
| 5 | Lexical | 98.9% | 94.4% | 88.5% |
| 5 | Hashing vector | 99.4% | 97.2% | 85.0% |
| 6 | Lexical | 100.0% | 100.0% | 92.0% |
| 6 | Hashing vector | 100.0% | 100.0% | 90.2% |

Full-schema retrieval has 100% complete recall and supplies 100% of schema characters. At top-k 4, mean warm retrieval time in the saved comparison was approximately 0.00170 seconds for lexical ranking and 0.00160 seconds for hashing-vector ranking, versus 0.000034 seconds for full schema. These timings are descriptive local measurements and are too small for cross-machine performance claims.

The result is a useful negative finding for Chinook: complete recall required about 90% of its already small schema. The evidence does not justify replacing full-schema prompting on this database.

The current framework also supports compatible dense embeddings, hybrid reciprocal-rank fusion, and optional reranking. No saved real dense-embedding, hybrid end-to-end, or reranked experiment supports a comparative claim yet. The hashing backend is lexical and must not be described as a semantic embedding model.

## 9. SQL safety mechanisms

At current commit `0d57f0d`, model-generated SQL is treated as untrusted input. The execution boundary uses:

- SQLite URI `mode=ro` and `PRAGMA query_only=ON`;
- a SQLite authorizer allowlisting select, read, function, and recursive-query operations;
- disabled extension loading and explicit denial of `load_extension`, `readfile`, and `writefile`;
- `trusted_schema=OFF`, defensive mode when available, and an attached-database limit of zero;
- Python SQLite single-statement execution;
- limits for SQL length, columns, individual values/rows, returned rows, and aggregate result bytes;
- a cooperative SQLite progress deadline;
- sanitized SQLite errors for repair prompts.

Regression tests permit representative analytical CTEs, recursion, windows, aggregates, subqueries, compound selects, and scalar expressions. They reject writes, DDL, transactions, pragmas, attachment, extensions, file functions, malformed SQL, and multiple statements, and verify that the fixture database remains byte-for-byte unchanged.

The current offline suite passed `203` tests in `36.20` seconds on 2026-12-19. This establishes tested behavior for the current implementation; it is not a penetration test or a proof against all SQLite denial-of-service inputs. The September live runs predate the latest security hardening and therefore do not validate those new controls under live model traffic.

## 10. Results

### Live SQL correctness

| Metric | 2026-09-28 | 2026-09-29 |
| --- | ---: | ---: |
| Completed cases | 60/60 | 60/60 |
| Scored SQL correctness | 36/36 (100.0%) | 35/36 (97.2%) |
| Scored prompts reaching SQLite | 36 | 35 |
| Correct among prompts reaching SQLite | 36/36 (100.0%) | 35/35 (100.0%) |
| Precise | 12/12 | 12/12 |
| Conversational | 12/12 | 12/12 |
| Noisy | 12/12 | 11/12 |
| Initial scored SQLite failures | 0 | 0 |

Across both runs, 71/72 scored prompts were correct (98.6%). All 71 scored prompts that reached SQLite matched their reference result. This is descriptive performance on exposed Chinook development cases, not an estimate of unseen-schema accuracy.

### Provider behavior and cost proxies

| Metric | 2026-09-28 | 2026-09-29 |
| --- | ---: | ---: |
| Logical model calls | 121 | 119 |
| HTTP attempts | 259 | 236 |
| HTTP 429 responses | 138 (53.3%) | 118 (50.0%) |
| Recorded pacing/backoff | 1,191.4 s | 1,100.9 s |
| Sum of case durations | 1,380.4 s | 1,309.8 s |
| Median case duration | 21.38 s | 21.54 s |
| P95 case duration | 38.52 s | 38.86 s |
| Input tokens | 137,108 | 131,857 |
| Output tokens | 55,049 | 51,677 |
| Total tokens | 192,157 | 183,534 |

Pacing and backoff account for approximately 86.3% and 84.1% of recorded case time. No monetary cost is reported because no immutable price configuration was stored with these artifacts.

Artifact SHA-256 values:

| Artifact | SHA-256 |
| --- | --- |
| `results/live-run-2026-09-28.json` | `94699aef29500c632dc4bb4010994e3a969d055f4bffbf984f518075c9aff0c3` |
| `results/live-run-2026-09-29.json` | `b1e3db4c207774ff9d8a60447158ceddf65ea1ea6ab016240bbc9e1eaaeb88a6` |
| `docs/data/schema-retrieval-sweep.json` | `b10cfbd8f26fbb75d19bbb38468b00d2c884c5559363ac53c09f79d22f8f452d` |

## 11. Failure analysis

The only incorrect scored outcome in the two primary live runs was `top_tracks__noisy` on 2026-09-29. SQL generation exhausted the provider rate-limit retry budget with `RateLimitError`; no SQL execution occurred. It is an infrastructure availability failure and does not show that the model misunderstood the question.

On 2026-09-28, behavioral case `their_purchases` reached SQLite and returned 59 rows after two repair calls, but response formatting failed with a provider HTTP 413 represented as `APIStatusError`. The application returned its deterministic result-preview fallback. This did not affect scored SQL accuracy because the case required manual behavioral review.

An earlier `baseline-run1.json` contains 60 `AuthenticationError` provider failures and 0% scored accuracy. It is an invalid infrastructure run, not a model-quality result. It demonstrates why authentication and provider failures must be reported separately from semantic errors.

The 24 behavioral cases in each primary run remain pending manual review. Their generated SQL, repairs, or successful execution cannot be counted as behavioral success. In particular, a blocked write request followed by a generic failure can demonstrate containment while still failing to explain the read-only boundary helpfully.

The live runs contain no scored execution-error rescue, so they provide no empirical estimate of correction success. They also provide no example of executable but semantically incorrect SQL among the scored development cases; the evaluator supports detecting that failure, but this small run did not observe it.

## 12. Limitations

- The SQL bank is development data exposed during implementation.
- The 36 scored prompts contain only 12 independent semantic families.
- Both live runs use one database, provider, and model configuration.
- Two repetitions are insufficient for uncertainty estimates.
- Temperature zero does not guarantee deterministic hosted-model output.
- Provider errors materially affect availability and latency.
- Behavioral responses and final natural-language faithfulness are ungraded.
- No saved paired live correction experiment establishes repair benefit.
- Retrieval experiments measure gold-table coverage, not end-to-end SQL accuracy.
- The deterministic hashing vector is not a semantic embedding model.
- Dense, hybrid, and reranking comparisons lack saved experimental results.
- Full-schema Chinook results do not measure generalization to large or unseen schemas.
- Result equality on one database can accept SQL that happens to have the same denotation for current data.
- Reference SQL and question families were authored within the project, creating evaluation-leakage risk.
- Raw live JSON under `results/` is Git-ignored, so repository clones do not contain the primary artifacts.
- The live artifacts match historical commit `104be68`; current `main` has changed. Re-running current code reproduces the protocol rather than the exact historical implementation.
- SQLite's progress handler is cooperative and does not provide process-level query isolation.

## 13. Future work

1. Run the paired zero/one/two-repair experiment for at least three repetitions with fixed case-order seeds and report paired case-level changes, uncertainty, tokens, latency, and immutable price inputs.
2. Complete independent human review of all behavioral cases, including a second reviewer for a subset and agreement reporting.
3. Add independently authored held-out intent families and an unseen SQLite database.
4. Grade final-answer faithfulness separately from SQL correctness.
5. Run full-schema, lexical, real dense, hybrid, and optional reranking strategies end to end under identical chat-model settings.
6. Add table-recall and SQL-accuracy confidence intervals across databases rather than paraphrases.
7. Integrate Spider or BIRD only through license-reviewed adapters and their official evaluation protocols.
8. Tag every evaluated source revision and publish permitted immutable artifacts or checksummed releases.
9. Add runtime clarification and answerability routing, then evaluate it on held-out behavioral cases.
10. For a service deployment, isolate query execution in constrained worker processes and define admission control, whole-request deadlines, and per-user authorization.

## Reproduction procedure

### Exact historical live implementation

The recorded source hashes match commit `104be680f0055cad0feed76f4cd6cbc04f5f624a`:

```powershell
git checkout 104be680f0055cad0feed76f4cd6cbc04f5f624a
Copy-Item .env.example .env
# Set GROQ_API_KEY and GROQ_MODEL=openai/gpt-oss-120b in .env.
docker compose build
docker compose run --rm app -m scripts.benchmark_robustness `
  --mode all `
  --output /app/results/reproduction-run1.json
```

Confirm that the report records the database and question-bank hashes listed above. Hosted-provider outputs and rate-limit behavior can differ, so reproduction means repeating the recorded protocol, not guaranteeing identical generated SQL.

Return to current development after the historical run:

```powershell
git switch main
```

### Current offline verification

```powershell
docker compose run --rm `
  -e GROQ_API_KEY= `
  -e LLM_API_KEY= `
  app -m pytest -q -p no:cacheprovider
```

### Current paired correction experiment

```powershell
docker compose run --rm app -m scripts.benchmark_correction `
  --repetitions 3 `
  --seed 20261218 `
  --output /app/results/correction-all-run1.json

docker compose run --rm app -m scripts.report_correction `
  /app/results/correction-all-run1.json `
  --output /app/results/correction-all-run1.md
```

Do not report correction benefit until this command produces reviewed data showing a paired correctness improvement.

### Current retrieval-only comparison

```powershell
docker compose run --rm app -m scripts.benchmark_schema_retrieval `
  --top-k 4 `
  --output /app/results/schema-retrieval-reproduction.json
```

Every new report should retain model/provider configuration, package versions, database and bank hashes, selected case IDs, source hashes, complete failures, token coverage, and a unique output filename.
