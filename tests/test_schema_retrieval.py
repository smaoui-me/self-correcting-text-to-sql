import httpx
import pytest
import math

from src.schema_retrieval import (
    CompatibleEmbedder,
    HashingEmbedder,
    RetrievalConfig,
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


def test_hashing_backend_handles_query_without_ascii_tokens(database):
    selection = SchemaRetriever(
        database, embedder=HashingEmbedder(),
        config=RetrievalConfig("hash_vector", top_k=2, expand_foreign_keys=False),
    ).select("你好")
    assert len(selection.seed_tables) == 2
    assert set(selection.scores.values()) == {0.0}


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
    vectors = embedder.embed_documents(["one", "two"])
    assert vectors[0] == [0.0, 1.0]
    assert vectors[1] == pytest.approx([1 / math.sqrt(2), 1 / math.sqrt(2)])
    assert requests[0][0] == "https://example.test/v1/embeddings"


class DenseEmbedder:
    name = "dense-test-v1"

    def embed_documents(self, texts):
        return [[1.0, 0.0] if text.startswith("Table Customer.") else [0.0, 1.0]
                for text in texts]

    def embed_query(self, text):
        return [1.0, 0.0]


class ReverseReranker:
    name = "reverse-test-v1"

    def score(self, question, documents):
        return [float(index) for index in range(len(documents))]


def test_explicit_dense_strategy_and_token_accounting(database):
    selection = SchemaRetriever(
        database, embedder=DenseEmbedder(),
        config=RetrievalConfig("dense", top_k=1, expand_foreign_keys=False),
    ).select("people")
    assert selection.seed_tables == ["Customer"]
    assert selection.selected_tables == ["Customer"]
    assert selection.ranking_backend == "dense"
    assert selection.embedding_model == "dense-test-v1"
    assert 0 < selection.schema_tokens < selection.full_schema_tokens
    assert selection.schema_tokenizer == "regex-identifier-v1"
    assert selection.index_build_seconds >= 0
    assert selection.ranking_seconds >= 0


def test_hybrid_rrf_records_component_scores(database):
    selection = SchemaRetriever(
        database, embedder=DenseEmbedder(),
        config=RetrievalConfig("hybrid", top_k=2, expand_foreign_keys=False),
    ).select("invoice spending")
    assert selection.ranking_backend == "hybrid_dense"
    assert len(selection.seed_tables) == 2
    assert all({"lexical", "vector"} <= set(selection.component_scores[table])
               for table in selection.seed_tables)


def test_optional_reranker_and_expansion_record(database):
    selection = SchemaRetriever(
        database, reranker=ReverseReranker(),
        config=RetrievalConfig("lexical", top_k=1, rerank_candidates=3),
    ).select("customer invoice")
    assert selection.reranker == "reverse-test-v1"
    assert "reranker" in selection.component_scores[selection.seed_tables[0]]
    assert set(selection.expanded_tables).isdisjoint(selection.seed_tables)
    assert selection.reranking_seconds >= 0


@pytest.mark.parametrize("vectors", [
    [[0.0, 0.0]], [[float("nan"), 1.0]],
])
def test_compatible_embedding_rejects_invalid_vectors(monkeypatch, vectors):
    def post(url, **kwargs):
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"data": [{"index": 0, "embedding": vectors[0]}]})
    monkeypatch.setattr(httpx, "post", post)
    with pytest.raises(ValueError):
        CompatibleEmbedder("https://example.test/v1", "secret", "model").embed_query("q")


def test_retrieval_summary():
    selection = {
        "strategy": "lexical", "selected_tables": ["A"], "total_tables": 2,
        "schema_characters": 20, "full_schema_characters": 100,
        "retrieval_seconds": 0.01, "gold_tables": ["A"], "table_recall": 1.0,
    }
    summary = summarize_retrieval([{"schema_selection": selection}])
    assert summary["mean_table_recall"] == 1
    assert summary["mean_table_fraction"] == 0.5
    assert summary["mean_schema_token_fraction"] is None


@pytest.mark.parametrize("strategy", ["unknown", "embedding"])
def test_invalid_retriever_configuration(database, strategy):
    with pytest.raises(ValueError):
        SchemaRetriever(database, strategy)
