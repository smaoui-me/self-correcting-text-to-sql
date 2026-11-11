import httpx
import pytest

from src.schema_retrieval import (
    CompatibleEmbedder,
    HashingEmbedder,
    SchemaRetriever,
    summarize_retrieval,
)


def test_full_and_lexical_retrieval(database):
    full = SchemaRetriever(database).select("customer spending")
    lexical = SchemaRetriever(database, "lexical", top_k=2).select(
        "customer invoice spending"
    )
    assert len(full.selected_tables) == full.total_tables
    assert {"Customer", "Invoice"} <= set(lexical.selected_tables)
    assert lexical.schema_characters < lexical.full_schema_characters


def test_foreign_key_path_closure(database):
    retriever = SchemaRetriever(database, "lexical", top_k=2)
    selected = retriever._path_closure(["Artist", "Invoice"])
    assert {"Artist", "Album", "Track", "InvoiceLine", "Invoice"} <= selected


def test_hashing_embeddings_are_reproducible(database):
    first = SchemaRetriever(database, "embedding", 3, HashingEmbedder()).select(
        "invoice customer total"
    )
    second = SchemaRetriever(database, "embedding", 3, HashingEmbedder()).select(
        "invoice customer total"
    )
    assert first.seed_tables == second.seed_tables
    assert first.scores == second.scores
    assert first.embedding_model == "hashing-lexical-v1"


def test_compatible_embedding_contract(monkeypatch):
    requests = []

    def post(url, **kwargs):
        requests.append((url, kwargs["json"]))
        count = len(kwargs["json"]["input"])
        request = httpx.Request("POST", url)
        return httpx.Response(200, request=request, json={"data": [
            {"index": index, "embedding": [float(index), 1.0]}
            for index in reversed(range(count))
        ]})

    monkeypatch.setattr(httpx, "post", post)
    embedder = CompatibleEmbedder("https://example.test/v1", "secret", "embed-model")
    assert embedder.embed_documents(["one", "two"]) == [[0.0, 1.0], [1.0, 1.0]]
    assert requests[0][0] == "https://example.test/v1/embeddings"


def test_retrieval_summary():
    selection = {
        "strategy": "lexical", "selected_tables": ["A"], "total_tables": 2,
        "schema_characters": 20, "full_schema_characters": 100,
        "retrieval_seconds": 0.01, "gold_tables": ["A"], "table_recall": 1.0,
    }
    summary = summarize_retrieval([{"schema_selection": selection}])
    assert summary["mean_table_recall"] == 1
    assert summary["mean_table_fraction"] == 0.5


@pytest.mark.parametrize("strategy", ["unknown", "embedding"])
def test_invalid_retriever_configuration(database, strategy):
    with pytest.raises(ValueError):
        SchemaRetriever(database, strategy)
