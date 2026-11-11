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


class Embedder(Protocol):
    name: str

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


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
        vectors = [[float(value) for value in item["embedding"]] for item in items]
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
    scores: dict[str, float]
    embedding_model: str | None = None

    def record(self) -> dict:
        return {
            "strategy": self.strategy,
            "seed_tables": self.seed_tables,
            "selected_tables": self.selected_tables,
            "total_tables": self.total_tables,
            "retrieval_seconds": self.retrieval_seconds,
            "schema_characters": self.schema_characters,
            "full_schema_characters": self.full_schema_characters,
            "scores": self.scores,
            "embedding_model": self.embedding_model,
        }


class SchemaRetriever:
    def __init__(self, database: Database, strategy: str = "full", top_k: int = 4,
                 embedder: Embedder | None = None):
        if strategy not in {"full", "lexical", "embedding"}:
            raise ValueError("Schema strategy must be full, lexical, or embedding")
        if top_k < 1:
            raise ValueError("Schema top-k must be positive")
        if strategy == "embedding" and embedder is None:
            raise ValueError("Embedding schema retrieval requires an embedder")
        self.database = database
        self.strategy = strategy
        self.top_k = top_k
        self.embedder = embedder
        self.chunks = database.schema_chunks()
        if not self.chunks:
            raise ValueError("Database has no user tables")
        self.by_table = {chunk["table"]: chunk for chunk in self.chunks}
        self.order = {chunk["table"]: index for index, chunk in enumerate(self.chunks)}
        self.documents = [self._document(chunk) for chunk in self.chunks]
        self.full_schema = database.schema()
        self.document_vectors = (
            embedder.embed_documents(self.documents) if strategy == "embedding" else None
        )

    @staticmethod
    def _document(chunk: SchemaChunk) -> str:
        related = ", ".join(chunk["related_tables"]) or "none"
        return f"Table {chunk['table']}. Foreign-key neighbors: {related}.\n{chunk['ddl']}"

    def _lexical_scores(self, question: str) -> list[float]:
        query = Counter(tokenize(question))
        documents = [Counter(tokenize(text)) for text in self.documents]
        count = len(documents)
        document_frequency = Counter(
            token for document in documents for token in document
        )
        average_length = sum(sum(document.values()) for document in documents) / count
        scores = []
        for document in documents:
            length = sum(document.values())
            score = 0.0
            for token, query_frequency in query.items():
                frequency = document[token]
                if not frequency:
                    continue
                inverse_frequency = math.log(1 + (count - document_frequency[token] + 0.5) /
                                             (document_frequency[token] + 0.5))
                denominator = frequency + 1.5 * (1 - 0.75 + 0.75 * length / average_length)
                score += query_frequency * inverse_frequency * frequency * 2.5 / denominator
            scores.append(score)
        return scores

    def _embedding_scores(self, question: str) -> list[float]:
        query = self.embedder.embed_query(question)  # type: ignore[union-attr]
        vectors = self.document_vectors or []
        if vectors and len(query) != len(vectors[0]):
            raise ValueError("Query and schema embeddings have different dimensions")
        return [sum(left * right for left, right in zip(query, vector)) for vector in vectors]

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
        else:
            scores = (self._lexical_scores(question) if self.strategy == "lexical"
                      else self._embedding_scores(question))
            ranked = sorted(range(len(self.chunks)), key=lambda index: (-scores[index], index))
            seeds = [self.chunks[index]["table"] for index in ranked[:min(self.top_k, len(ranked))]]
            selected = self._path_closure(seeds)
            score_map = {self.chunks[index]["table"]: round(scores[index], 8)
                         for index in ranked[:min(self.top_k, len(ranked))]}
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
            scores=score_map,
            embedding_model=self.embedder.name if self.embedder else None,
        )


def summarize_retrieval(records: list[dict]) -> dict | None:
    selections = [record.get("schema_selection") for record in records
                  if record.get("schema_selection")]
    if not selections:
        return None
    scored = [selection for selection in selections if selection.get("gold_tables") is not None]
    recalls = [selection["table_recall"] for selection in scored]
    return {
        "strategy": selections[0]["strategy"],
        "cases": len(selections),
        "scored_cases": len(scored),
        "mean_table_recall": sum(recalls) / len(recalls) if recalls else None,
        "full_table_recall_rate": sum(value == 1.0 for value in recalls) / len(recalls) if recalls else None,
        "mean_table_fraction": sum(len(s["selected_tables"]) / s["total_tables"] for s in selections) / len(selections),
        "mean_schema_character_fraction": sum(s["schema_characters"] / s["full_schema_characters"]
                                              for s in selections) / len(selections),
        "mean_retrieval_seconds": sum(s["retrieval_seconds"] for s in selections) / len(selections),
    }
