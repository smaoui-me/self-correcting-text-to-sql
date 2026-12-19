"""Question-specific SQLite schema selection with reproducible baselines."""
from __future__ import annotations

import hashlib
import math
import re
import time
from collections import Counter, deque
from dataclasses import dataclass
from typing import Protocol

import httpx

from src.database import Database, SchemaChunk


TOKEN_PATTERN = re.compile(r"[A-Za-z]+|\d+")


def tokenize(text: str) -> list[str]:
    # Split CamelCase identifiers before ordinary word tokenization.
    expanded = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text).replace("_", " ")
    return [token.casefold() for token in TOKEN_PATTERN.findall(expanded)]


SCHEMA_TOKENIZER = "regex-identifier-v1"


def count_schema_tokens(text: str) -> int:
    """Deterministic schema-size proxy, explicitly not a model tokenizer."""
    return len(tokenize(text))


def _unit_vector(values: list[float]) -> list[float]:
    if not values or any(not math.isfinite(value) for value in values):
        raise ValueError("Embedding endpoint returned an empty or non-finite vector")
    norm = math.sqrt(sum(value * value for value in values))
    if not norm:
        raise ValueError("Embedding endpoint returned a zero vector")
    return [value / norm for value in values]


class Embedder(Protocol):
    name: str

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


class Reranker(Protocol):
    name: str

    def score(self, question: str, documents: list[str]) -> list[float]: ...


@dataclass(frozen=True)
class RetrievalConfig:
    strategy: str = "full"
    top_k: int = 4
    expand_foreign_keys: bool = True
    hybrid_rrf_k: int = 60
    rerank_candidates: int = 0

    def __post_init__(self):
        if self.strategy not in {"full", "lexical", "embedding", "hash_vector", "dense", "hybrid"}:
            raise ValueError("Unknown schema retrieval strategy")
        if self.top_k < 1 or self.hybrid_rrf_k < 1 or self.rerank_candidates < 0:
            raise ValueError("Retrieval sizes must be positive (rerank candidates may be zero)")


class HashingEmbedder:
    """Dependency-free lexical vector baseline; not a semantic neural model."""

    name = "hashing-lexical-v1"

    def __init__(self, dimensions: int = 512):
        if dimensions < 32:
            raise ValueError("Hashing embedding dimensions must be at least 32")
        self.dimensions = dimensions

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dimensions
        features = tokenize(text)
        features += [f"{left}_{right}" for left, right in zip(features, features[1:])]
        for feature in features:
            digest = hashlib.sha256(feature.encode("utf-8")).digest()
            index = int.from_bytes(digest[:4], "big") % self.dimensions
            sign = 1.0 if digest[4] & 1 else -1.0
            vector[index] += sign
        norm = math.sqrt(sum(value * value for value in vector))
        return [value / norm for value in vector] if norm else vector

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


class CompatibleEmbedder:
    """Minimal client for OpenAI-compatible /embeddings endpoints."""

    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 30):
        if not base_url or not api_key or not model:
            raise ValueError("Embedding base URL, API key, and model are required")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.name = f"compatible:{model}"

    def _embed(self, texts: list[str]) -> list[list[float]]:
        response = httpx.post(
            f"{self.base_url}/embeddings",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={"model": self.model, "input": texts},
            timeout=self.timeout,
        )
        response.raise_for_status()
        items = sorted(response.json()["data"], key=lambda item: item["index"])
        if len(items) != len(texts):
            raise ValueError("Embedding endpoint returned an unexpected vector count")
        indexes = [item.get("index") for item in items]
        if indexes != list(range(len(texts))):
            raise ValueError("Embedding endpoint returned invalid or duplicate indexes")
        vectors = [_unit_vector([float(value) for value in item["embedding"]]) for item in items]
        if not vectors or any(len(vector) != len(vectors[0]) for vector in vectors):
            raise ValueError("Embedding endpoint returned malformed vectors")
        return vectors

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed(texts)

    def embed_query(self, text: str) -> list[float]:
        return self._embed([text])[0]


@dataclass(frozen=True)
class SchemaSelection:
    strategy: str
    schema: str
    seed_tables: list[str]
    selected_tables: list[str]
    total_tables: int
    retrieval_seconds: float
    schema_characters: int
    full_schema_characters: int
    schema_tokens: int
    full_schema_tokens: int
    schema_tokenizer: str
    scores: dict[str, float]
    embedding_model: str | None = None
    ranking_backend: str | None = None
    reranker: str | None = None
    expanded_tables: list[str] | None = None
    component_scores: dict[str, dict[str, float]] | None = None
    index_build_seconds: float = 0.0
    ranking_seconds: float = 0.0
    reranking_seconds: float = 0.0
    expansion_seconds: float = 0.0

    def record(self) -> dict:
        return {
            "strategy": self.strategy,
            "seed_tables": self.seed_tables,
            "selected_tables": self.selected_tables,
            "total_tables": self.total_tables,
            "retrieval_seconds": self.retrieval_seconds,
            "schema_characters": self.schema_characters,
            "full_schema_characters": self.full_schema_characters,
            "schema_tokens": self.schema_tokens,
            "full_schema_tokens": self.full_schema_tokens,
            "schema_tokenizer": self.schema_tokenizer,
            "scores": self.scores,
            "embedding_model": self.embedding_model,
            "ranking_backend": self.ranking_backend,
            "reranker": self.reranker,
            "expanded_tables": self.expanded_tables or [],
            "component_scores": self.component_scores or {},
            "index_build_seconds": self.index_build_seconds,
            "ranking_seconds": self.ranking_seconds,
            "reranking_seconds": self.reranking_seconds,
            "expansion_seconds": self.expansion_seconds,
        }


class SchemaRetriever:
    def __init__(self, database: Database, strategy: str = "full", top_k: int = 4,
                 embedder: Embedder | None = None, *, config: RetrievalConfig | None = None,
                 reranker: Reranker | None = None):
        started = time.perf_counter()
        config = config or RetrievalConfig(strategy=strategy, top_k=top_k)
        strategy, top_k = config.strategy, config.top_k
        if strategy in {"embedding", "hash_vector", "dense", "hybrid"} and embedder is None:
            raise ValueError("Vector schema retrieval requires an embedder")
        if strategy == "hash_vector" and not isinstance(embedder, HashingEmbedder):
            raise ValueError("hash_vector requires HashingEmbedder")
        if strategy == "dense" and isinstance(embedder, HashingEmbedder):
            raise ValueError("dense retrieval requires an actual embedding backend")
        if reranker is not None and config.rerank_candidates < top_k:
            raise ValueError("Rerank candidate count must be at least top_k")
        self.database = database
        self.strategy = strategy
        self.top_k = top_k
        self.embedder = embedder
        self.reranker = reranker
        self.config = config
        self.chunks = database.schema_chunks()
        if not self.chunks:
            raise ValueError("Database has no user tables")
        self.by_table = {chunk["table"]: chunk for chunk in self.chunks}
        self.order = {chunk["table"]: index for index, chunk in enumerate(self.chunks)}
        self.documents = [self._document(chunk) for chunk in self.chunks]
        self.full_schema = database.schema()
        self.document_counters = ([Counter(tokenize(text)) for text in self.documents]
                                  if strategy in {"lexical", "hybrid"} else [])
        self.document_frequency = Counter(
            token for document in self.document_counters for token in document
        )
        self.average_document_length = (
            sum(sum(document.values()) for document in self.document_counters) /
            len(self.document_counters) if self.document_counters else 0
        )
        self.document_vectors = (
            embedder.embed_documents(self.documents)
            if strategy in {"embedding", "hash_vector", "dense", "hybrid"} else None
        )
        if self.document_vectors and any(
                len(vector) != len(self.document_vectors[0]) for vector in self.document_vectors):
            raise ValueError("Schema embeddings have inconsistent dimensions")
        self.index_build_seconds = time.perf_counter() - started
        if strategy == "embedding":
            self.ranking_backend = ("hash_vector" if isinstance(embedder, HashingEmbedder)
                                    else "dense")
        elif strategy == "hybrid":
            self.ranking_backend = ("hybrid_hash_vector" if isinstance(embedder, HashingEmbedder)
                                    else "hybrid_dense")
        else:
            self.ranking_backend = strategy

    @staticmethod
    def _document(chunk: SchemaChunk) -> str:
        related = ", ".join(chunk["related_tables"]) or "none"
        return f"Table {chunk['table']}. Foreign-key neighbors: {related}.\n{chunk['ddl']}"

    def _lexical_scores(self, question: str) -> list[float]:
        query = Counter(tokenize(question))
        documents = self.document_counters
        count = len(documents)
        scores = []
        for document in documents:
            length = sum(document.values())
            score = 0.0
            for token, query_frequency in query.items():
                frequency = document[token]
                if not frequency:
                    continue
                inverse_frequency = math.log(1 + (count - self.document_frequency[token] + 0.5) /
                                             (self.document_frequency[token] + 0.5))
                denominator = frequency + 1.5 * (
                    1 - 0.75 + 0.75 * length / self.average_document_length)
                score += query_frequency * inverse_frequency * frequency * 2.5 / denominator
            scores.append(score)
        return scores

    def _embedding_scores(self, question: str) -> list[float]:
        raw_query = self.embedder.embed_query(question)  # type: ignore[union-attr]
        vectors = self.document_vectors or []
        if isinstance(self.embedder, HashingEmbedder) and not any(raw_query):
            return [0.0] * len(vectors)
        query = _unit_vector(raw_query)
        if vectors and len(query) != len(vectors[0]):
            raise ValueError("Query and schema embeddings have different dimensions")
        return [sum(left * right for left, right in zip(query, _unit_vector(vector)))
                for vector in vectors]

    @staticmethod
    def _rank(scores: list[float]) -> list[int]:
        return sorted(range(len(scores)), key=lambda index: (-scores[index], index))

    def _hybrid_scores(self, question: str) -> tuple[list[float], dict[str, list[float]]]:
        lexical = self._lexical_scores(question)
        vector = self._embedding_scores(question)
        lexical_rank = {index: rank for rank, index in enumerate(self._rank(lexical), start=1)}
        vector_rank = {index: rank for rank, index in enumerate(self._rank(vector), start=1)}
        rrf = [1 / (self.config.hybrid_rrf_k + lexical_rank[index]) +
               1 / (self.config.hybrid_rrf_k + vector_rank[index])
               for index in range(len(self.chunks))]
        return rrf, {"lexical": lexical, "vector": vector}

    def _path_closure(self, seeds: list[str]) -> set[str]:
        """Add direct join candidates and shortest FK paths between retrieved tables."""
        selected = set(seeds)
        for seed in seeds:
            selected.update(self.by_table[seed]["related_tables"])
        for start_index, start in enumerate(seeds):
            for target in seeds[start_index + 1:]:
                queue = deque([(start, [start])])
                visited = {start}
                while queue:
                    current, path = queue.popleft()
                    if current == target:
                        selected.update(path)
                        break
                    for neighbor in self.by_table[current]["related_tables"]:
                        if neighbor not in visited:
                            visited.add(neighbor)
                            queue.append((neighbor, [*path, neighbor]))
        return selected

    def select(self, question: str) -> SchemaSelection:
        start = time.perf_counter()
        if self.strategy == "full":
            seeds = list(self.by_table)
            selected = set(seeds)
            score_map = {table: 1.0 for table in seeds}
            component_scores = {}
            ranking_seconds = reranking_seconds = expansion_seconds = 0.0
        else:
            ranking_start = time.perf_counter()
            if self.strategy == "lexical":
                scores, components = self._lexical_scores(question), {}
            elif self.strategy == "hybrid":
                scores, components = self._hybrid_scores(question)
            else:
                scores, components = self._embedding_scores(question), {}
            ranked = self._rank(scores)
            ranking_seconds = time.perf_counter() - ranking_start
            reranking_seconds = 0.0
            rerank_scores = None
            if self.reranker is not None:
                rerank_start = time.perf_counter()
                candidate_count = min(self.config.rerank_candidates, len(ranked))
                candidates = ranked[:candidate_count]
                rerank_scores = self.reranker.score(
                    question, [self.documents[index] for index in candidates]
                )
                if len(rerank_scores) != len(candidates) or any(
                        not math.isfinite(value) for value in rerank_scores):
                    raise ValueError("Reranker returned invalid scores")
                reranked = sorted(range(len(candidates)),
                                  key=lambda position: (-rerank_scores[position], position))
                ranked = [candidates[position] for position in reranked] + ranked[candidate_count:]
                reranking_seconds = time.perf_counter() - rerank_start
            seeds = [self.chunks[index]["table"] for index in ranked[:min(self.top_k, len(ranked))]]
            expansion_start = time.perf_counter()
            selected = self._path_closure(seeds) if self.config.expand_foreign_keys else set(seeds)
            expansion_seconds = time.perf_counter() - expansion_start
            score_map = {table: round(scores[self.order[table]], 8) for table in seeds}
            component_scores = {
                table: {name: round(values[self.order[table]], 8)
                        for name, values in components.items()}
                for table in seeds
            }
            if rerank_scores is not None:
                rerank_by_index = {index: rerank_scores[position]
                                   for position, index in enumerate(candidates)}
                for table in seeds:
                    index = self.order[table]
                    if index in rerank_by_index:
                        component_scores.setdefault(table, {})["reranker"] = round(
                            rerank_by_index[index], 8)
        selected_tables = sorted(selected, key=self.order.__getitem__)
        schema = "\n\n".join(self.by_table[table]["ddl"] for table in selected_tables)
        return SchemaSelection(
            strategy=self.strategy,
            schema=schema,
            seed_tables=seeds,
            selected_tables=selected_tables,
            total_tables=len(self.chunks),
            retrieval_seconds=time.perf_counter() - start,
            schema_characters=len(schema),
            full_schema_characters=len(self.full_schema),
            schema_tokens=count_schema_tokens(schema),
            full_schema_tokens=count_schema_tokens(self.full_schema),
            schema_tokenizer=SCHEMA_TOKENIZER,
            scores=score_map,
            embedding_model=self.embedder.name if self.embedder else None,
            ranking_backend=self.ranking_backend,
            reranker=self.reranker.name if self.reranker else None,
            expanded_tables=[table for table in selected_tables if table not in seeds],
            component_scores=component_scores,
            index_build_seconds=self.index_build_seconds,
            ranking_seconds=ranking_seconds,
            reranking_seconds=reranking_seconds,
            expansion_seconds=expansion_seconds,
        )


def summarize_retrieval(records: list[dict]) -> dict | None:
    selections = [record.get("schema_selection") for record in records
                  if record.get("schema_selection")]
    if not selections:
        return None
    scored = [selection for selection in selections if selection.get("gold_tables") is not None]
    recalls = [selection["table_recall"] for selection in scored]
    token_fractions = [s["schema_tokens"] / s["full_schema_tokens"] for s in selections
                       if s.get("schema_tokens") is not None and s.get("full_schema_tokens")]
    return {
        "strategy": selections[0]["strategy"],
        "ranking_backend": selections[0].get("ranking_backend"),
        "cases": len(selections),
        "scored_cases": len(scored),
        "mean_table_recall": sum(recalls) / len(recalls) if recalls else None,
        "full_table_recall_rate": sum(value == 1.0 for value in recalls) / len(recalls) if recalls else None,
        "mean_table_fraction": sum(len(s["selected_tables"]) / s["total_tables"] for s in selections) / len(selections),
        "mean_schema_character_fraction": sum(s["schema_characters"] / s["full_schema_characters"]
                                              for s in selections) / len(selections),
        "mean_schema_token_fraction": (sum(token_fractions) / len(token_fractions)
                                       if len(token_fractions) == len(selections) else None),
        "mean_retrieval_seconds": sum(s["retrieval_seconds"] for s in selections) / len(selections),
    }
