# Video demo plan

## Goal and positioning

Record a focused **7–8 minute** technical walkthrough. Present the repository as an experimental, measurable text-to-SQL system built around explicit failure handling. Do not describe it as a finished production service or claim that repair improves accuracy until the repair ablation exists.

The central story is:

> A language model can produce plausible SQL, but successful execution does not guarantee correctness. This project wraps generation in a bounded state machine, enforces read-only execution, captures concrete database errors for repair, and evaluates returned values against reference results.

## Preparation checklist

Before recording:

1. Commit and push the current repository changes so viewers can reproduce the recorded revision.
2. Start Docker Desktop and rebuild the image.
3. Verify the offline suite passes.
4. Check that `.env` contains a working provider key and the intended model.
5. Close unrelated editor tabs and hide `.env` so the API key can never appear.
6. Increase terminal and editor font sizes to at least 18 px.
7. Use a 1080p recording canvas and disable desktop notifications.
8. Open these files in order:
   - `README.md`
   - `src/agent/state.py`
   - `src/agent/graph.py`
   - `src/agent/nodes.py`
   - `src/database.py`
   - `src/schema_retrieval.py`
   - `docs/evaluation.md`
9. Prepare a unique output filename if running a benchmark; benchmark scripts refuse to overwrite results.

Run these checks before recording:

```powershell
docker compose build
docker compose run --rm -e GROQ_API_KEY= -e LLM_API_KEY= `
  app -m pytest -q -p no:cacheprovider
docker compose run --rm app -m scripts.demo_correction
```

## Recording script

### 0:00–0:35 — State the problem

**On screen:** Repository README at the architecture graphic.

**Say:**

> This project explores a specific problem: how do we turn natural-language questions into SQL without treating a language model response as automatically trustworthy? A query can be invalid, reference the wrong schema, execute successfully while answering the wrong question, or fail because the model provider is rate-limited. I built a bounded and observable workflow that separates generation, execution, repair, and evaluation.

Do not begin with a dependency list. Establish the engineering problem first.

### 0:35–1:25 — Explain the architecture

**On screen:** `docs/assets/system-overview.svg` or the graphic embedded in the README.

**Say:**

> A question first checks an explicitly accepted-answer cache. A hit returns before any chat or embedding client is created. On a miss, the schema selector supplies either the full schema or a retrieved subset. LangGraph then generates SQL and sends it through a read-only SQLite execution boundary. SQLite errors can route back into a maximum of two repair calls. Successful rows are formatted for the user. Reference SQL exists only in the evaluator, never in the prompt, so it cannot leak the answer to the model.

Point to each boundary as it is mentioned. Emphasize that the cache only contains explicitly accepted results and that benchmarks bypass it.

### 1:25–2:15 — Show the state machine in code

**On screen:** `src/agent/state.py`, then `src/agent/graph.py`.

**Say:**

> The shared state is a typed contract containing the question, selected schema, generated SQL, result, raw error, retry count, final answer, attempts, and model-call telemetry. The graph has a real cycle rather than a hidden retry loop. After execution, a conditional edge chooses formatting, repair, or graceful failure. The retry count represents failed SQL executions, and the recursion limit provides another bound.

Briefly show `should_retry` if time allows. Avoid reading code line by line.

### 2:15–3:05 — Demonstrate correction reliably

**On screen:** Terminal.

Run:

```powershell
docker compose run --rm app -m scripts.demo_correction
```

**Say before running it:**

> A live model may generate valid SQL on the first attempt, so this is an API-free deterministic routing demonstration. The first scripted response deliberately uses a nonexistent column. This proves the graph and error-feedback path, not model quality.

As the output appears, say:

> Generation produces `TotalSpnt`. SQLite returns `no such column`. The graph enters `self_correct`, replaces the SQL with the valid `Total` column, executes successfully, and formats the answer. The raw database error is concrete feedback; no reference answer participates in repair.

This distinction makes the demonstration honest and repeatable.

### 3:05–4:10 — Run one live question

**On screen:** Terminal.

Run:

```powershell
docker compose run --rm app main.py `
  --question "Which 5 customers spent the most?" `
  --refresh --accept
```

**Say:**

> This is now a real provider call. The selected schema is displayed, followed by each graph transition, the generated SQL, execution, and final response. I use `--refresh` so an old cache entry cannot hide the live workflow, and `--accept` stores this successful answer for the cache demonstration.

Point out the join, aggregation, deterministic tie-breaker, and `LIMIT 5`. Do not spend time reading every returned row.

If Groq returns a rate-limit error, say:

> This is an end-to-end provider failure, not an incorrect SQL query. The benchmark keeps provider failures in the end-to-end denominator and records retries and waiting time separately.

Then continue with the deterministic demo or use a previously accepted cache entry. Do not restart repeatedly until a successful call appears.

### 4:10–4:40 — Prove the cache avoids live calls

Run the same question without `--refresh`:

```powershell
docker compose run --rm app main.py `
  --question "Which 5 customers spent the most?"
```

**Say:**

> The `[cache_hit]` appears immediately. The key combines a normalized question with the database SHA-256, so changing the database invalidates reuse. Case is preserved because it can be meaningful inside data values. No model or embedding client is constructed on this path.

### 4:40–5:40 — Explain evaluation

**On screen:** `docs/assets/evaluation-layers.svg`, then `docs/evaluation.md`.

**Say:**

> I separate four kinds of evidence. Offline tests validate software contracts. Retrieval evaluation measures whether enough schema was supplied. Live SQL evaluation compares complete result values against reference SQL. Behavioral cases examine ambiguity, missing data, conflicting instructions, and read-only boundaries. These metrics are intentionally separate because one cannot prove the next.

Then state the measured result precisely:

> Across two complete live runs, 71 of 72 scored prompts completed correctly. Every generated query that reached SQLite matched the reference result, 71 out of 71. The remaining prompt exhausted the provider rate-limit retry budget before generating SQL. This is evidence for the fixed Chinook development set, not unseen databases.

### 5:40–6:30 — Discuss schema RAG as an experiment

**On screen:** `docs/assets/schema-retrieval-tradeoff.svg`, then `src/schema_retrieval.py`.

**Say:**

> I also tested whether schema RAG helps. The system supports full-schema, lexical, and embedding-ranked context with foreign-key expansion. On Chinook, retrieval is not justified: complete table recall required roughly 90 percent of the schema. That negative result is useful because it prevents adding retrieval complexity where the schema is already small. The hashing-vector baseline validates the pipeline, but it is not a semantic neural embedding model. A dense semantic experiment on a larger database is still pending.

This section demonstrates experimental judgment. Do not claim that RAG improved accuracy.

### 6:30–7:20 — Show production-oriented controls

**On screen:** `src/database.py`, `src/telemetry.py`, and `.env.example` without opening `.env`.

**Say:**

> The execution boundary uses read-only connections, SQLite authorization, one statement, a cooperative timeout, and result limits. Provider calls have configurable pacing, bounded 429 retries, timeout controls, and structured stage telemetry. Docker runs as a non-root user with a read-only filesystem and resource limits. Provider and embedding endpoints are configurable, while Groq is only the recorded reference setup.

Keep this short. Select two or three concrete controls instead of listing every configuration variable.

### 7:20–8:00 — Close with limitations and next experiment

**On screen:** README pending experiments.

**Say:**

> The strongest missing evidence is a repair ablation. No automatically scored live query initially failed in SQLite, so the current live runs do not prove that self-correction improves accuracy. The next experiment is controlled fault injection with repair enabled and disabled. I would also add an answerability and clarification node, complete the behavioral review, and evaluate dense retrieval on a larger held-out schema. The project is useful because its claims are tied to measured evidence and its missing evidence is explicit.

End the recording here. Do not finish by scrolling through the repository tree.

## Claims to make

- The graph implements bounded execution-error repair.
- SQLite result equivalence scores SQL outcomes rather than SQL-string similarity.
- The execution boundary is read-only and resource-bounded.
- Provider failures, SQL failures, formatting failures, and behavioral judgments are reported separately.
- The accepted-answer cache bypasses provider-backed components only after explicit acceptance.
- Full-schema prompting remains the evidence-supported default for Chinook.

## Claims to avoid

- “The system is production ready.”
- “The agent is 100% accurate.”
- “Self-correction improved accuracy.”
- “RAG improved the system.”
- “The hashing vector is a semantic embedding model.”
- “The project supports any database.” It currently supports arbitrary SQLite files with matching benchmark data; another engine needs an adapter.
- “The benchmark proves generalization.” The current intent families are development data.

## Short version for a 90-second demo

> Language models can generate plausible SQL, but valid syntax does not guarantee a correct answer. This project uses LangGraph to make generation, read-only execution, bounded repair, and response formatting explicit states. SQLite errors route back into correction, while successful results are evaluated independently against reference-query values. The system also records provider retries, latency, and tokens, supports schema-retrieval experiments, and reuses only explicitly accepted answers through a database-hash-isolated cache. Across two live runs, 71 of 72 scored prompts completed correctly, and all 71 queries that reached SQLite matched their reference results. The main open question is causal repair effectiveness, which requires a no-repair fault-injection ablation.

While saying this, show the system graphic, run `scripts.demo_correction`, show the evaluation table, and finish on the retrieval trade-off chart.
