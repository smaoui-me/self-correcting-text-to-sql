# Visual guide

This guide shows how runtime behavior, schema retrieval, and evaluation fit together. The SVG files are generated from repository data by `python scripts/render_docs_graphics.py`; `--check` verifies that committed graphics are current.

## System overview

![System overview showing schema selection, the LangGraph correction cycle, model and database boundaries, and deterministic evaluation](assets/system-overview.svg)

The CLI first checks an accepted-answer cache keyed by the normalized question and database content hash. A hit returns before model or embedding clients are created. A miss continues through schema selection and LangGraph. Reference SQL stays in the evaluator and cannot influence generation. Only explicit user acceptance writes the cache, and benchmark runners bypass it.

## LangGraph routing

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

The cycle reacts to execution errors. Executable SQL that answers the wrong question does not enter correction; the independent evaluator detects that case by comparing complete results with reference SQL.

## Schema retrieval

```mermaid
flowchart LR
    D[(SQLite catalog)] --> C[One DDL document per table]
    Q[Question] --> R{Strategy}
    C --> R
    R -->|full| A[All tables]
    R -->|lexical| B[BM25-style ranking]
    R -->|embedding| V[Vector similarity]
    B --> K[Top-k seed tables]
    V --> K
    K --> F[Add direct FK neighbors]
    F --> P[Add shortest FK paths]
    A --> S[Schema prompt]
    P --> S
    S --> G[Generate SQL]
```

Retrieval is schema RAG: it retrieves catalog structure rather than database rows. The hashing-vector backend is deterministic and lexical; a compatible embeddings endpoint is required for a dense semantic experiment.

## Measured retrieval trade-off

![Line chart comparing complete table recall with the percentage of schema supplied for lexical and hashing-vector retrieval](assets/schema-retrieval-tradeoff.svg)

The ideal point is near the upper-left: complete table coverage with little schema context. Chinook does not reach that region. Both retrieval approaches need about 90% of the schema for complete recall, so full-schema prompting remains the supported default for this database.

## Evaluation layers

![Four evaluation layers covering offline tests, schema retrieval, live SQL accuracy, and behavioral review](assets/evaluation-layers.svg)

The layers prevent several misleading conclusions:

- Passing unit tests establishes software behavior, not live model accuracy.
- High retrieval recall establishes schema coverage, not correct SQL.
- Correct SQL results establish answer values, not faithful natural-language prose.
- Provider failures remain end-to-end failures even when generated SQL quality is strong.

## Reproduce the graphics

```powershell
python scripts/render_docs_graphics.py
python scripts/render_docs_graphics.py --check
```

The retrieval plot reads [schema-retrieval-sweep.json](data/schema-retrieval-sweep.json), which records the database and question-bank hashes used for the experiment.
