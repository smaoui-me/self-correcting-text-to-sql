# Evaluation record

This record summarizes two complete live evaluations of the 60-case question bank. Raw JSON reports remain local because `results/` is excluded from version control; the benchmark commands in the README reproduce the artifacts.

## Experimental configuration

| Property | Value |
| --- | --- |
| Provider | Groq |
| Model | `openai/gpt-oss-120b` |
| Database | Chinook SQLite |
| Database SHA-256 | `bdf635be69850bd3be09c9a2dbeef7ddfb80036bd3ef3381383cd03b61e4a61a` |
| Question-bank SHA-256 | `cf3339d4ba208a6e4559ea2e2fb0dda933bc156842ace143a73601ec6c4b350e` |
| Cases per run | 36 automatically scored SQL cases and 24 behavioral cases |
| Configured request starts | 20 per minute |
| HTTP 429 retries | 3 per logical call |
| Maximum rate-limit wait | 120 seconds per logical call |

Reference SQL was available only to the evaluator. It was not included in generation or correction prompts. A scored response was correct when its query result matched the reference result under the comparison rules documented in the README.

## Results

| Metric | 2026-09-28 | 2026-09-29 |
| --- | ---: | ---: |
| Completed cases | 60/60 | 60/60 |
| End-to-end SQL correctness | 36/36 (100.0%) | 35/36 (97.2%) |
| Scored prompts reaching SQLite | 36 | 35 |
| Correct among executed prompts | 36/36 (100.0%) | 35/35 (100.0%) |
| Precise wording | 12/12 | 12/12 |
| Conversational wording | 12/12 | 12/12 |
| Noisy wording | 12/12 | 11/12 |
| Initial SQLite failures | 0 | 0 |
| Recorded provider failures | 1 formatting HTTP 413 | 1 generation HTTP 429 |

Across both runs, 71 of 72 scored prompts completed correctly (98.6%). Every scored prompt that reached SQLite produced the expected result (71/71). The second-run failure was `top_tracks__noisy`, which exhausted its provider retry budget before producing SQL. Its category-level effect is therefore an availability failure rather than evidence of a semantic regression on noisy language.

## Operational measurements

| Metric | 2026-09-28 | 2026-09-29 |
| --- | ---: | ---: |
| Logical model calls | 121 | 119 |
| HTTP attempts | 259 | 236 |
| HTTP 429 responses | 138 (53.3%) | 118 (50.0%) |
| Recorded pacing/backoff wait | 1,191.4 s | 1,100.9 s |
| Sum of case durations | 1,380.4 s | 1,309.8 s |
| Median case duration | 21.38 s | 21.54 s |
| P95 case duration | 38.52 s | 38.86 s |
| Input tokens | 137,108 | 131,857 |
| Output tokens | 55,049 | 51,677 |
| Total tokens | 192,157 | 183,534 |

Pacing and backoff represented approximately 86.3% and 84.1% of recorded case time. The retry policy recovered most rate-limit responses, but one half of second-run HTTP attempts still received a 429. Under this configuration, provider capacity is the main observed reliability and latency bottleneck.

## What the experiment establishes

The result-comparison harness, rather than SQL text matching, shows that the generated queries returned the expected values for nearly all scored prompts in both runs. The matched wording variants also show consistent results for the included precise and conversational prompts. Telemetry makes the difference between a model/query error and a provider failure visible.

The experiment does not yet establish performance on new schemas or independent question families. It also does not automatically score whether the final prose faithfully describes the rows. The 24 behavioral outcomes still require rubric review and inspection already shows unresolved ambiguity and answerability problems.

No automatically scored SQL case initially failed in SQLite. The five repair calls in the second run came from behavioral cases, so these runs cannot estimate the causal benefit or success rate of self-correction. A controlled fault-injection suite and a no-repair ablation are required to support that claim.

## Next experiments

1. Inject deterministic, repairable errors into first attempts and compare repair against a no-repair baseline.
2. Add independent held-out intent families and at least one additional schema.
3. Review all behavioral cases and add automatic assertions for answerability, clarification, and read-only routing where deterministic scoring is possible.
4. Grade natural-language answers against executed rows separately from SQL execution correctness.
5. Run at least three repetitions for every model/provider configuration and report dispersion, terminal provider failures, latency, and token use.
