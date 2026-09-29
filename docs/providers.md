# Providers, models, and request limits

Groq is the reference provider used for the recorded experiments, not a requirement of the workflow. In particular, `baseline-run2` used `openai/gpt-oss-120b` on Groq; it was not a run of GPT OSS 20B. Accuracy belongs to the exact model, provider, prompts, dataset, and configuration in each report.

## Configuration

Existing `GROQ_API_KEY` and `GROQ_MODEL` settings remain supported. Generic `LLM_API_KEY` and `LLM_MODEL` take precedence when nonempty. The application never copies your key into benchmark metadata.

```dotenv
LLM_PROVIDER=groq
LLM_MODEL=openai/gpt-oss-120b
LLM_API_KEY=your-provider-key
LLM_REQUESTS_PER_MINUTE=20
LLM_RATE_LIMIT_RETRIES=3
LLM_MAX_WAIT_SECONDS=120
LLM_TIMEOUT_SECONDS=30
LLM_MAX_OUTPUT_TOKENS=2048
```

The model above is an example for reproducing that experiment, not a mandatory choice. The legacy default remains `llama-3.1-8b-instant` when no model is configured for Groq.

For a different provider exposing a compatible chat-completions endpoint:

```dotenv
LLM_PROVIDER=compatible
LLM_BASE_URL=https://your-provider.example/v1
LLM_MODEL=your-provider-model-id
LLM_API_KEY=your-provider-key
LLM_REQUESTS_PER_MINUTE=60
```

Replace the example endpoint with the provider's actual API base URL, without `/chat/completions`. Use HTTPS for remote providers. For a local endpoint that ignores authentication, use a nonempty placeholder key. A local server accessed from Docker Desktop generally needs a host-accessible address rather than container `localhost`.

The adapter expects nonstreaming chat completions with `messages`, `temperature`, and `max_tokens`, plus a `choices[].message.content` response. It is not a universal adapter for every proprietary API or every model parameter variant. A provider with another protocol requires a separate adapter implementing `invoke(messages)` and returning a LangChain-compatible message. The graph and evaluator are already independent of that adapter.

## Rate-limit policy

All three graph stages share one synchronous pacing policy. `LLM_REQUESTS_PER_MINUTE` spaces request starts; zero disables proactive spacing. This is local process pacing, not an organization-wide quota manager or a precise token-per-minute limiter. Concurrent processes can still consume the same quota.

On HTTP 429:

1. Honor `Retry-After` when present, including numeric seconds or an HTTP date.
2. Otherwise use a valid reset duration for an exhausted request/token budget when exposed.
3. Otherwise use bounded exponential backoff with jitter.
4. Stop after the configured retry count or when the necessary sleep exceeds the remaining per-call wait budget. Never shorten a server-directed delay to fit the budget. Preserve the cooldown for subsequent calls on the same client.

Authentication and other non-429 failures are not retried by this policy. Groq SDK retries are disabled to avoid stacking retry loops. HTTP timeout and cumulative waiting budget are distinct; the latter is not an end-to-end request deadline.

Groq has request and token limits, including daily limits, applied at organization level. In its documented headers, `remaining-requests`/`reset-requests` refer to daily request budgets, while token headers refer to tokens per minute. Use your account's actual limits; the default 20 requests/minute here is an application pacing choice, not a claim about your quota. A daily quota exhaustion may require stopping until a later run. See [Groq rate-limit documentation](https://console.groq.com/docs/rate-limits).

Faster accounts can increase the pacing rate or disable spacing. Larger prompts can still trigger token limits at a low request rate; 429 recovery remains active. Successful Groq response headers are not exposed by the current ChatGroq adapter, so this implementation does not proactively adapt token budgets from every successful response.

## Reproduction and telemetry

New reports store `metadata.llm_configuration`: provider, endpoint, pacing rate, retry count, waiting budget, timeout, and output-token cap. The model is retained in `metadata.model`. Each observed model call also includes `transport.http_attempts`, `transport.rate_limit_responses`, and `transport.wait_seconds`; recovered 429 responses remain visible even when the logical call succeeds. Logical provider-failure counts still describe unrecovered failures.

Change `.env`, rebuild the image for code changes, then use a new output filename:

```powershell
docker compose build
docker compose run --rm app -m scripts.benchmark_robustness --family top_customers --output /app/results/provider-smoke-run1.json
docker compose run --rm app -m scripts.report_results /app/results/provider-smoke-run1.json --output /app/results/provider-smoke-run1.md
```

Configuration changes alone require a new container run, not a rebuild. Preserve earlier baselines and compare like-for-like question selections. A compatible adapter passing offline tests is not evidence of live compatibility with every hosted model; perform a small smoke run for each new endpoint/model combination.
