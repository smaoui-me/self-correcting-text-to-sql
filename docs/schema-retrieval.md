# Schema retrieval design and evaluation

## Question being tested

Schema retrieval is useful when the full database catalog is too large or distracting for the SQL-generation prompt. It can also fail before generation by omitting a required table or join path. The experiment therefore separates two questions:

1. Does the retriever retain all tables required by a reference query while reducing schema context?
2. Given the retrieved context, does the text-to-SQL workflow preserve final result accuracy while reducing tokens or latency?

Chinook is a small-schema control, not a workload where retrieval is assumed to help. Full-schema prompting is the baseline.

## Retrieval unit and join expansion

The database inspector creates one document per SQLite table. Each document contains the table DDL and names of directly related tables. The selector ranks these documents using one of three strategies:

| Strategy | Ranking mechanism | External dependency |
| --- | --- | --- |
| `full` | No ranking; include every table | None |
| `lexical` | BM25-style token matching over table DDL | None |
| `embedding` + `hash` | Deterministic feature-hashed lexical vectors and cosine similarity | None |
| `embedding` + `compatible` | Dense vectors from an OpenAI-compatible `/embeddings` endpoint | Configured endpoint |
| `hash_vector` | Explicit name for the deterministic lexical hashing backend | None |
| `dense` | Explicit name for compatible dense embeddings with cosine similarity | Configured endpoint |
| `hybrid` | Reciprocal-rank fusion of BM25-style and vector rankings | Vector backend only |

`embedding` remains a backward-compatible alias. New experiments should use `hash_vector` or `dense` so lexical hashing cannot be mistaken for semantic embeddings. `hybrid` records whether its vector component is hashing or dense. Optional reranking is exposed through an injected reranker interface and is applied before foreign-key expansion.

The hashing backend validates the vector retrieval path but does not measure semantic embeddings. A dense experiment must record the embedding provider, exact model ID or local model digest, endpoint behavior, and query/document preprocessing.

After ranking, the selector includes direct foreign-key neighbors of seed tables and shortest foreign-key paths between seeds. This trades some context reduction for join recall. SQLite foreign-key metadata comes from `PRAGMA foreign_key_list`; the complete table DDL remains the text supplied to SQL generation.

## Retrieval-only scoring

Gold tables are derived from each reference SQL statement using SQLite's authorizer while compiling `EXPLAIN <reference SQL>`. Reference SQL and gold-table labels are never sent to the model.

| Metric | Definition |
| --- | --- |
| Table recall | Gold tables retrieved / gold tables used by reference SQL |
| Complete-recall rate | Cases with every gold table retrieved / scored cases |
| Table precision | Retrieved gold tables / all retrieved tables |
| Schema-character fraction | Retrieved DDL characters / full-schema DDL characters |
| Approximate schema-token fraction | Deterministic identifier-token count / full-schema count |
| Index-build latency | Schema inspection, preprocessing, and document embedding |
| Retrieval latency | Warm query embedding, ranking, optional reranking, and expansion |

The built-in `regex-identifier-v1` token counter is reproducible and provider-independent, but it is not a model tokenizer. Exact prompt-token comparisons should additionally record provider-reported input tokens or a named model tokenizer.

Gold-table recall is a necessary diagnostic, not proof of SQL correctness. A model can ignore a supplied table, and a different valid SQL query can use a different table set from the reference.

## Chinook retrieval-only results

The following run covered all 36 automatically scored questions. It used the deterministic hash backend for the `embedding` row and made no model calls.

| Top k | Strategy | Mean table recall | Complete recall | Schema characters supplied |
| ---: | --- | ---: | ---: | ---: |
| 2 | lexical | 93.5% | 83.3% | 45.6% |
| 2 | hashing vector | 93.9% | 83.3% | 49.1% |
| 3 | lexical | 96.5% | 88.9% | 60.3% |
| 3 | hashing vector | 96.2% | 86.1% | 64.8% |
| 4 | lexical | 98.9% | 94.4% | 78.0% |
| 4 | hashing vector | 98.1% | 91.7% | 75.1% |
| 5 | lexical | 98.9% | 94.4% | 88.5% |
| 5 | hashing vector | 99.4% | 97.2% | 85.0% |
| 6 | lexical | 100.0% | 100.0% | 92.0% |
| 6 | hashing vector | 100.0% | 100.0% | 90.2% |

The result does not support replacing full-schema prompting for Chinook. A top-k small enough to materially reduce context omitted required tables, while complete recall required about 90% of the schema. This is a useful negative result: the retrieval overhead and new failure boundary are not justified for this database.

## End-to-end comparison protocol

For each strategy, keep the database hash, question-bank hash, chat model, temperature, output limit, retry policy, and case order fixed. Run at least three repetitions because provider failures and model outputs vary. The retrieval-only runner passes the same cases to every requested strategy in the same order. Report:

- end-to-end and provider-adjusted result accuracy;
- gold-table recall and complete-recall rate;
- generation input tokens, total tokens, and latency;
- retrieval latency and embedding API failures;
- index construction separately from warm query latency;
- SQL execution repair rate;
- results by intent family and wording category.

Do not compare an embedding strategy against a full-schema run from another model or provider configuration. Do not combine provider failures with retrieval misses when diagnosing the cause.

Hybrid reciprocal-rank fusion adds no dependency and avoids directly combining BM25 and cosine scores with incompatible scales. Actual dense retrieval continues to use the existing `httpx` compatible-endpoint client. A local embedding or cross-encoder reranker would require an optional dependency such as `sentence-transformers` and its model weights; it is intentionally not part of the default installation.

## Running another SQLite database

The SQL prompt is database-neutral, and `DATABASE_PATH` selects any readable SQLite file. Supply a matching benchmark JSON with the same case contract as `benchmarks/question_bank.json`; reference SQL must be valid for that database.

Using local Python:

```powershell
$env:DATABASE_PATH = "C:\data\analytics.db"
python -m scripts.benchmark_schema_retrieval `
  --bank C:\data\analytics-question-bank.json `
  --top-k 4 `
  --output results\analytics-retrieval.json
```

Using Docker:

```powershell
docker compose run --rm `
  -v "C:\data\analytics.db:/data/database.db:ro" `
  -v "C:\data\analytics-question-bank.json:/data/bank.json:ro" `
  -e DATABASE_PATH=/data/database.db `
  app -m scripts.benchmark_schema_retrieval `
  --bank /data/bank.json `
  --top-k 4 `
  --output /app/results/analytics-retrieval.json
```

This implementation supports SQLite catalogs. Supporting PostgreSQL or another engine requires a database adapter for read-only execution, schema inspection, referenced-table discovery, quoting, timeouts, and dialect-specific prompting; changing only the connection string is insufficient.

## References

- [Sentence Transformers semantic-search guidance](https://www.sbert.net/examples/sentence_transformer/applications/semantic-search/README.html) distinguishes query and document embeddings for asymmetric retrieval.
- [SQLite PRAGMA documentation](https://www.sqlite.org/pragma.html) defines `foreign_key_list` and schema introspection behavior used by the selector.
- [Extractive Schema Linking for Text-to-SQL](https://arxiv.org/abs/2501.17174) motivates selecting small relevant schema subsets for large catalogs while treating precision and recall as an explicit trade-off.
