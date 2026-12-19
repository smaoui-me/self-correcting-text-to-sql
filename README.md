# Self-Correcting Text-to-SQL

A Python application that answers questions about a music-store database using LangGraph, a configurable language-model provider, and SQLite. It generates SQL, executes it against Chinook, and uses database errors to repair failed queries before returning an answer.

The repository includes a Docker runtime, a 60-question evaluation dataset, automated execution scoring, and saved-result reporting.

- **Query workflow:** SQL generation, read-only execution, and up to two correction attempts.
- **Evaluation:** Result comparison against reference SQL, with separate review criteria for ambiguous and unsupported requests.
- **Reporting:** Per-attempt SQL, errors, timing, and category-level metrics in JSON and Markdown.
- **Schema context experiments:** Full-schema, lexical retrieval, and embedding retrieval with gold-table recall measurements.

![Architecture overview showing schema selection, the LangGraph correction cycle, read-only execution, and independent evaluation](docs/assets/system-overview.svg)

See the [visual guide](docs/visual-guide.md) for the state machine, schema-retrieval pipeline, evaluation layers, and measured retrieval trade-off.
The [video demo plan](docs/video-demo.md) provides a reproducible walkthrough and exact claim boundaries.
The [paired correction experiment](docs/correction-experiment.md) compares zero, one, and two repair budgets without regenerating the initial SQL.
The [SQL security boundary](docs/sql-security.md) documents database-enforced restrictions, application limits, and residual risk.
The [workflow review](docs/workflow-review.md) proposes an incremental state-contract cleanup for approval before implementation.
The [public benchmark review](docs/public-benchmarks.md) defines a license-aware adapter plan for Spider and BIRD without claiming compatibility.

## Problem

Relational databases answer precise questions, but using them normally requires knowledge of the schema and SQL. A language model can translate a natural-language question into SQL, yet a plausible response may reference nonexistent columns, contain invalid syntax, answer a different question, or fail because the model provider is unavailable. Successful execution alone therefore does not establish that an answer is correct.

This project studies whether a bounded, observable workflow can make that translation more dependable. It combines schema-aware generation, read-only execution, database-error feedback, limited repair attempts, and result-based evaluation. The target outcome is a system that can answer supported analytical questions while exposing failures as data that can be measured and improved.

The current scope is a reproducible experiment on the fixed Chinook schema. It does not claim correctness on arbitrary databases, and it does not yet reliably clarify ambiguous questions or reject every question that the available data cannot answer.

## How the solution is validated

Validation happens at four separate levels:

1. **Software behavior:** Offline tests use scripted model responses to verify graph routing, retry limits, read-only SQL controls, result comparison, provider handling, and report generation without depending on a live API.
2. **SQL correctness:** For 36 questions, the evaluator executes both generated and reference SQL against the same checksum-identified database. It compares complete result values, row multiplicity, and ordering when the question requires it. This evaluates semantic results instead of SQL string similarity.
3. **Language robustness:** Each of 12 query intents has precise, conversational, and noisy wording. Category scores show whether surface phrasing changes the result.
4. **Operational behavior:** Reports record provider errors, HTTP attempts, recovered rate limits, latency, retries, and token usage. Another 24 cases isolate ambiguity, missing context, unavailable data, conflicting instructions, and the read-only boundary for rubric-based review.

![Evaluation layers separating offline tests, retrieval coverage, live SQL accuracy, and behavioral review](docs/assets/evaluation-layers.svg)

Two complete live runs using `openai/gpt-oss-120b` through Groq produced **71 correct results from 72 scored prompts (98.6%)**. All **71 prompts that reached SQLite matched the reference result**; the remaining prompt ended during SQL generation after exhausting its HTTP 429 retry budget. These results demonstrate strong execution accuracy on this development dataset, while also showing that provider throttling is a material reliability bottleneck.

This evidence has clear limits: the query families are development data, the paraphrases are correlated, behavioral reviews are still pending, and no scored SQL case initially failed during these runs. Consequently, generalization, natural-language answer faithfulness, and the benefit of self-correction remain unproven. See the [evaluation record](docs/evaluation.md) for the run configuration, measurements, and interpretation.

## Provider and model configuration

Groq is the reference setup, not a required provider. Use `LLM_PROVIDER=compatible`, `LLM_BASE_URL`, `LLM_MODEL`, and `LLM_API_KEY` for a supported chat-completions endpoint. Native Groq configuration and legacy `GROQ_*` variables remain supported. Other API formats require an adapter.

Request pacing, retry budgets, timeouts, and output-token limits are configurable. HTTP 429 recovery respects server-directed waiting within a fixed budget. See [provider configuration and rate-limit policy](docs/providers.md) for examples and compatibility limits. Recorded benchmark results apply only to the model/provider used in that run; the saved second baseline used `openai/gpt-oss-120b` on Groq, not GPT OSS 20B.

## Schema retrieval and embeddings

The default `SCHEMA_STRATEGY=full` sends the complete SQLite schema. This remains the reference strategy for Chinook because its 11 tables fit comfortably in the prompt. For larger schemas, `lexical` ranks table-level DDL documents with BM25-style token scoring, `hash_vector` names the deterministic lexical-vector baseline, `dense` uses a compatible embeddings endpoint, and `hybrid` combines lexical and vector ranks with reciprocal-rank fusion. The legacy `embedding` setting remains supported. Retrieved seed tables are expanded with direct foreign-key neighbors and shortest foreign-key paths so the model receives likely join tables.

The default embedding backend, `hash`, is a deterministic dependency-free lexical vector baseline. It is useful for testing the retrieval pipeline but is **not a semantic neural embedding model**. Set `EMBEDDING_PROVIDER=compatible`, `EMBEDDING_BASE_URL`, `EMBEDDING_MODEL`, and `EMBEDDING_API_KEY` to evaluate a real OpenAI-compatible embeddings endpoint independently of the chat-model provider.

![Schema retrieval trade-off showing that complete recall requires most of the Chinook schema](docs/assets/schema-retrieval-tradeoff.svg)

Run the retrieval-only comparison without LLM calls:

```powershell
docker compose run --rm app -m scripts.benchmark_schema_retrieval `
  --top-k 4 `
  --output /app/results/schema-retrieval.json
```

This writes JSON case details and a Markdown summary. It measures gold-table recall, complete-recall rate, table/schema reduction, precision, and retrieval latency. Then run the existing end-to-end benchmark once per strategy to determine whether context reduction changes SQL accuracy, model tokens, or latency:

```powershell
$env:SCHEMA_STRATEGY = "lexical"
$env:SCHEMA_TOP_K = "4"
docker compose run --rm app -m scripts.benchmark_robustness `
  --mode sql `
  --output /app/results/lexical-top4.json
```

Repeat with `full` and `embedding`, keeping the database, question bank, LLM, temperature, and retry policy fixed. See [schema retrieval design and evaluation](docs/schema-retrieval.md) for the experiment protocol and initial retrieval results.

## Run with Docker

Install Docker with Compose and start Docker Desktop in Linux-container mode on Windows. From the repository root, create `.env` from `.env.example` **only if it does not already exist**, then set `GROQ_API_KEY`.

```powershell
# First-time setup only; preserve an existing .env.
Copy-Item .env.example .env
New-Item -ItemType Directory -Force results
docker compose build
```

On Linux/macOS use `cp .env.example .env` and `mkdir -p results`. If your Linux user/group IDs differ from 1000, set `LOCAL_UID` and `LOCAL_GID` to your IDs before running Compose so the results mount is writable.

The build installs locked dependencies and downloads checksum-verified Chinook v1.4.5. Credentials are supplied at runtime and excluded from the build context. The default model is `llama-3.1-8b-instant`; change `GROQ_MODEL` explicitly when comparing models.

### Ask a question

```powershell
docker compose run --rm app main.py --question "Which 5 customers spent the most?"
```

For an interactive session:

```powershell
docker compose run --rm app
```

The terminal shows node transitions, generated SQL, execution errors, and the final answer. Type `quit` to exit. This is a containerized CLI application, with no web server.

### Reuse an accepted answer

Cache a successful one-shot answer when explicitly opting in:

```powershell
docker compose run --rm app main.py `
  --question "Which 5 customers spent the most?" `
  --accept
```

Repeating the same question returns `[cache_hit]` before chat or embedding clients are created:

```powershell
docker compose run --rm app main.py --question "Which 5 customers spent the most?"
```

In interactive mode, type `accept` immediately after a successful live answer. Use `--refresh` to bypass an existing entry and `--refresh --accept` to replace it. Use `--no-cache` for a live request without reading or writing the cache.

The persistent cache defaults to `results/accepted-answers.sqlite3`. Keys contain the Unicode- and whitespace-normalized question plus the database SHA-256; letter case is preserved because it may be part of a data value. Only successful executions can be accepted, but execution alone does not prove semantic correctness, so entries are never created automatically. Benchmark runners do not read this cache. Cached questions, SQL, results, and answers remain local under the Git-ignored `results/` directory.

### Run the question bank

Preview all 60 questions without API calls:

```powershell
docker compose run --rm app -m scripts.benchmark_robustness --mode all --list
```

Start with three matched wording variants:

```powershell
docker compose run --rm app -m scripts.benchmark_robustness --family top_customers --output /app/results/customers-run1.json
```

Run the complete bank:

```powershell
docker compose run --rm app -m scripts.benchmark_robustness --mode all --output /app/results/all-run1.json
```

Use `--mode sql` for 36 automatically scored cases, `--mode behavior` for 24 manually reviewed cases, or `--category noisy` for the spelling/fragment slice. Every case starts with fresh state. Live runs call the configured model provider; listing and automated tests do not.

### Inspect the results

The mounted `results/` directory retains outputs after containers exit. Open `results/all-run1.json` in your editor to inspect questions, expected/actual results, SQL attempts, errors, timings, and final answers.

Generate a readable analysis:

```powershell
docker compose run --rm app -m scripts.report_results /app/results/all-run1.json --output /app/results/all-run1.md
```

Open `results/all-run1.md` for accuracy by category, correction rates, behavioral review counts, and failed-case IDs. The report derives observations from saved records without model calls.

For behavioral cases, fill `review.verdict`, `review.reviewer`, and `review.reason` in the JSON using the [rubric](benchmarks/README.md). Regenerate the Markdown to update review counts. SQL and behavioral scores remain separate. Use a new JSON filename for each experiment; the robustness runner refuses to overwrite earlier reports and saves progress after every case.

### Run automated tests

```powershell
docker compose run --rm -e GROQ_API_KEY= -e LLM_API_KEY= app -m pytest -q -p no:cacheprovider
```

Tests use scripted model replies, a small relational fixture, and the bundled Chinook database. They verify software behavior, not live model accuracy. CI builds the image and runs offline tests.

## Architecture

```mermaid
stateDiagram-v2
    [*] --> GenerateSQL
    GenerateSQL --> ExecuteSQL
    ExecuteSQL --> FormatResponse: successful rows
    ExecuteSQL --> SelfCorrect: SQLite error and retry_count < 3
    SelfCorrect --> ExecuteSQL: corrected SQL
    ExecuteSQL --> GracefulFailure: retry limit or provider error
    FormatResponse --> [*]
    GracefulFailure --> [*]
```

LangGraph controls the workflow. The configured model handles SQL generation, correction, and response formatting. SQLite provides the schema, query results, and execution feedback.

The current application runs as a CLI, and benchmark cases execute sequentially. A query that executes successfully but answers the wrong question does not trigger correction; reference-result evaluation identifies that error after the run.

See the [visual guide](docs/visual-guide.md) for the routing and evaluation diagrams. [Architecture and design decisions](docs/architecture.md) records technical trade-offs, failure modes, and capacity analysis. [Implementation notes](docs/walkthrough.md) describe state and execution contracts.

## Evaluation

### Dataset and scoring

The [question bank](benchmarks/QUESTIONS.md) contains 12 SQL intent families, each with precise, conversational, and noisy variants (36 prompts), plus 24 diagnostics covering ambiguity, missing context, contradictions, absent data, invalid premises, and read-only restrictions. Full labels, reference SQL, and review criteria are in [question_bank.json](benchmarks/question_bank.json).

These are development and diagnostic data, not a held-out test set. Paraphrases are correlated observations. Report counts and repeated-run variability, keep complete families together when splitting datasets, and use new independently reviewed intent families for future generalization experiments. See the [full protocol](benchmarks/README.md).

| Metric | Definition |
| --- | --- |
| First-try accuracy | Correct first SQL results / SQL questions |
| Final accuracy | Correct final SQL results / SQL questions |
| Self-correction success | Initially SQL-failing questions with correct final results / initially SQL-failing questions |
| Execution recovery | Initially SQL-failing questions that subsequently execute / initially SQL-failing questions |
| Average retry latency | Mean correction-call duration plus subsequent execution duration across completed retry attempts |

Undefined rates are JSON `null` and Markdown N/A. Provider errors remain in overall SQL accuracy denominators. Retry timing excludes initial generation, response formatting, and correction calls that never produce another SQL execution.

SQL scoring compares complete result values by column position, ignoring aliases. Ordered tasks require matching row order; unordered comparisons preserve duplicates. Numeric tolerances are `1e-9` relative and `1e-6` absolute. Natural-language faithfulness is not automatically graded. Ambiguous questions have behavioral criteria rather than arbitrary reference SQL.

### Results

Two complete 60-case runs were recorded on **2026-09-28** and **2026-09-29** using **`openai/gpt-oss-120b` through Groq**. SQL accuracy was 36/36 and 35/36. The one unsuccessful scored prompt was a terminal provider rate-limit failure before SQL execution. Across both runs, generated SQL that reached the database was correct in 71/71 cases.

This is evidence for the fixed Chinook development benchmark under the recorded configuration. It does not establish model superiority or performance on unseen schemas. The [evaluation record](docs/evaluation.md) includes category results, provider telemetry, dataset and database hashes, and unresolved questions.

The offline schema-linking sweep shows why RAG is not automatically better. With foreign-key expansion, full-schema context retained every gold table. At top-k 4, lexical retrieval supplied 78.0% of schema characters but achieved complete gold-table recall on 94.4% of cases; the deterministic hashing-vector baseline supplied 75.1% and achieved 91.7%. Both reached 100% complete recall at top-k 6, but still supplied 92.0% and 90.2% of the small Chinook schema. Full-schema prompting therefore remains the justified Chinook default. Dense semantic embeddings and larger-schema end-to-end accuracy are pending experiments.

### Pending experiments

| Experiment | Result | Artifact |
| --- | --- | --- |
| Two complete 60-case live runs | 71/72 scored prompts correct; 71/71 executed prompts correct | [Evaluation record](docs/evaluation.md) |
| Human review of all 24 behavioral outcomes | | |
| Deterministic repair fault injection | | |
| Repeated-run variability with at least three runs per configuration | | |
| No-repair versus error-feedback repair ablation | | |
| Independent held-out intent families | | |
| Natural-language answer faithfulness | | |
| Dense semantic retrieval versus lexical and full schema on a larger database | | |

## Runtime constraints

Compose runs as a non-root user with a read-only filesystem, writable results mount, temporary storage, dropped capabilities, and CPU/memory/process limits. SQLite also uses read-only connections, defensive configuration where supported, an authorizer permitting read operations, disabled extension loading, no attached databases, single-statement execution, a cooperative deadline, and SQL/value/column/row/result-byte limits. Formatting previews at most 50 rows. See the [security design and regression coverage](docs/sql-security.md).

These controls do not provide per-user data authorization. Questions, schema, repair errors, and result previews are sent to the configured model provider. Reports remain local and are Git-ignored by default; review artifacts before publishing. The [Chinook license](https://github.com/lerocha/chinook-database/blob/master/LICENSE.md) applies to the dataset.

## Local Python alternative

Python 3.10+ source support; local validation uses Python 3.14. Docker also uses Python 3.14.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts/setup_db.py
.\.venv\Scripts\python.exe main.py
.\.venv\Scripts\python.exe -m scripts.benchmark_robustness --mode all --output results/all-run1.json
.\.venv\Scripts\python.exe -m scripts.report_results results/all-run1.json --output results/all-run1.md
.\.venv\Scripts\python.exe -m pytest -q
```

On Linux/macOS use `.venv/bin/python`. Configure `.env` as above. Entry points use UTF-8 console output. Direct dependencies are pinned in `requirements.txt`; `requirements-lock.txt` pins transitive versions. The Docker base tag is not digest-pinned, so a rebuild may select a newer base-image patch.

Docker commands follow the [Compose one-off command documentation](https://docs.docker.com/reference/cli/docker/compose/run/). Primary implementation references: [LangGraph](https://docs.langchain.com/oss/python/langgraph/graph-api), [ChatGroq](https://docs.langchain.com/oss/python/integrations/chat/groq), and [sqlite3](https://docs.python.org/3/library/sqlite3.html).

## Model-call telemetry

Model-call telemetry is recorded in new benchmark reports under `cases[].model_calls`. Each logical invocation includes its stage (`generate_sql`, `self_correct`, or `format_response`), duration, outcome, error type/kind, reported token counts, and allowlisted rate-limit metadata when available. The Markdown report separates SQL correctness from formatting completion and counts provider failures across all stages.

Older reports remain readable: missing stage telemetry is labeled **not recorded**, and legacy provider-error counts are a lower bound because formatting failures were not structured. Missing token usage is `null`, not zero. Timing includes pacing and retry delays; new configured clients record HTTP attempt counts, while older SDK retries remain unobserved. The current ChatGroq integration exposes usage on responses but does not normally expose success-response headers; error-response headers are captured when available. Only numeric Retry-After and validated rate-limit counters/durations are retained. Raw headers, exception bodies, and credentials are excluded from telemetry. See [Groq's header definitions](https://console.groq.com/docs/rate-limits).

Configured model clients now record transport attempt counts, recovered HTTP 429 responses, and pacing/backoff time alongside logical-call telemetry. SDK retries are disabled; the shared policy owns HTTP 429 retries. Rebuild the image before collecting new runs. Existing baselines need no migration.

## Planned work

- Add an answerability and clarification stage, then review the behavioral outcomes.
- Add controlled first-attempt SQL failures so repair effectiveness can be measured.
- Compare generation without repair, regeneration, and execution-feedback repair.
- Repeat each provider/model configuration at least three times and report variability.
- Extend evaluation to held-out intent families and additional schemas.
