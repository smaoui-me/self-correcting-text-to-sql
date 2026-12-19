# Public benchmark extension review

This is an adapter proposal, not a compatibility claim. No Spider or BIRD data, databases, evaluator code, or license-controlled artifact has been downloaded or added to this repository.

## Spider 1.0

Spider 1.0 is a cross-domain benchmark whose database schemas are separated across training and evaluation. Case JSON includes `question`, `db_id`, reference `query`, tokenized forms, and a parsed SQL structure. Its release also includes per-database SQLite files and `tables.json` schema metadata. The public development labels can support local experiments; official test labels are hidden behind the benchmark submission process.

Spider's project now treats test-suite execution accuracy as its official metric. That evaluator executes candidate and reference queries across generated database instances to reduce false equivalence from coincidental results on one database. The older exact-set-match evaluator parses SQL components and measures a different property. A valid integration must pin the official evaluator revision and report which metric and value-prediction setting were used.

The official Spider code repository is Apache-2.0. The XLang Spider dataset card labels the dataset CC BY-SA 4.0. Those are separate artifacts and obligations: code licensing must not be assumed to cover questions, SQL, or databases. Any installer must require an explicit local dataset path, record the dataset revision and checksums, retain attribution, and keep downloaded data outside this repository unless redistribution is reviewed.

## BIRD-SQL

BIRD emphasizes large databases, dirty values, external knowledge, and query efficiency. Its case JSON contains `db_id`, `question`, `evidence`, and `SQL`; database directories include SQLite content and CSV database descriptions. The original release reports 12,751 pairs, 95 databases, 37 domains, and 33.4 GB, so database routing and storage are materially different from Chinook.

BIRD reports execution accuracy and an efficiency metric. The current Mini-Dev documentation uses reward-based Valid Efficiency Score (R-VES) and recommends repeated timing because efficiency results are noisy. The official test labels are not public and test evaluation uses the benchmark submission process. Evidence availability must be recorded as an experimental condition because providing oracle evidence changes the task.

The official BIRD repository and project page state that the data are CC BY-SA 4.0. An integration must preserve attribution and ShareAlike requirements for redistributed adaptations. Database source rights and the exact release terms still need review before bundling any database; the safe first implementation accepts a user-supplied local path and stores only hashes and metadata here.

## Adapter architecture

Keep the existing Chinook loader and scorer unchanged behind a small benchmark protocol:

```text
BenchmarkAdapter
  manifest() -> BenchmarkManifest
  iter_cases(split) -> Iterable[BenchmarkCase]
  database_path(case) -> Path
  build_schema(case) -> schema documents
  score(prediction, case) -> BenchmarkScore
```

`BenchmarkCase` should normalize only shared transport fields: stable case ID, benchmark and release, split, question, database ID, dialect, optional evidence, and opaque benchmark metadata. It should not force Spider's parsed SQL or BIRD's efficiency inputs into the Chinook case format.

Use three scorer implementations:

- `ChinookResultScorer` preserves the current ordered or bag-result comparison and current reports.
- `SpiderOfficialScorer` invokes a pinned official test-suite evaluator in an isolated adapter and records its revision, value-prediction mode, and generated-test-suite version.
- `BirdOfficialScorer` invokes pinned EX and optional R-VES scripts, records database engine and timing protocol, and keeps evidence-enabled and evidence-disabled runs separate.

A dataset manifest should record source URL, release/revision, split, file hashes, license identifier, attribution, database engine, and official evaluator revision. Loaders should validate every `db_id`, reject path traversal, and never silently substitute databases. Predictions, infrastructure failures, execution failures, official scores, latency, and provider telemetry should remain separate fields.

## Why scores are not directly comparable

Chinook uses one known database and this repository's result comparator. Spider measures cross-schema generalization and its official test-suite metric executes multiple database instances. BIRD uses much larger value-rich databases, supplies optional expert evidence, and adds efficiency scoring. Dataset size, schema novelty, SQL dialect, value access, hidden-test policy, evidence, evaluator semantics, and timeout hardware all differ. Raw percentages across these benchmarks therefore do not establish model superiority without a clearly matched protocol.

## Implementation sequence

1. Review and record the exact dataset and evaluator licenses at pinned revisions.
2. Add protocol and manifest types with a `ChinookAdapter`; prove existing results are byte-for-byte unchanged.
3. Add a Spider development-set loader that accepts a user-supplied path, validates checksums/shape, and exports predictions in the official format. Run the pinned official evaluator in a separate optional environment.
4. Add a BIRD Mini-Dev SQLite loader using a user-supplied path, explicit evidence mode, and official EX export. Add R-VES only after defining repeat count, timeout, warm-up, machine metadata, and isolation.
5. Add fixture-only adapter tests that contain no benchmark data, then run licensed datasets locally and publish only permitted aggregate results and provenance.

## Primary references

- Spider project and data format: https://github.com/taoyds/spider
- Spider official test-suite evaluator: https://github.com/taoyds/test-suite-sql-eval
- Spider dataset card and license: https://huggingface.co/datasets/xlangai/spider
- BIRD project, format, evaluation, and license: https://github.com/AlibabaResearch/DAMO-ConvAI/tree/main/bird
- BIRD project page and submission policy: https://bird-bench.github.io/
- BIRD Mini-Dev R-VES documentation: https://github.com/bird-bench/mini_dev
