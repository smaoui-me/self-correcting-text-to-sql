"""Load configuration explicitly; importing this module never calls Groq."""
import os
import sys
import math
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


def configure_console() -> None:
    """Windows consoles and redirected streams may default to legacy encodings."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


@dataclass(frozen=True)
class Settings:
    database_path: Path
    model: str = "llama-3.1-8b-instant"
    provider: str = "groq"
    base_url: str = ""
    requests_per_minute: float = 20
    rate_limit_retries: int = 3
    max_wait_seconds: float = 120
    request_timeout: float = 30
    max_output_tokens: int = 2048
    schema_strategy: str = "full"
    schema_top_k: int = 4
    schema_expand_foreign_keys: bool = True
    schema_hybrid_rrf_k: int = 60
    embedding_provider: str = "hash"
    embedding_base_url: str = ""
    embedding_model: str = ""
    embedding_timeout: float = 30
    cache_enabled: bool = True
    cache_path: Path = ROOT / "results" / "accepted-answers.sqlite3"

    def __post_init__(self):
        if self.cache_enabled and Path(self.database_path).resolve() == Path(self.cache_path).resolve():
            raise ValueError("CACHE_PATH must differ from DATABASE_PATH")
        if self.provider not in {"groq", "compatible"}:
            raise ValueError("LLM_PROVIDER must be groq or compatible")
        if self.schema_strategy not in {"full", "lexical", "embedding", "hash_vector", "dense", "hybrid"}:
            raise ValueError("Invalid SCHEMA_STRATEGY")
        if self.embedding_provider not in {"hash", "compatible"}:
            raise ValueError("EMBEDDING_PROVIDER must be hash or compatible")
        for value in (self.requests_per_minute, self.max_wait_seconds, self.request_timeout,
                      self.embedding_timeout):
            if not math.isfinite(value) or value < 0:
                raise ValueError("Rate and timeout settings must be finite and nonnegative")
        if (self.request_timeout == 0 or self.embedding_timeout == 0 or self.schema_top_k < 1 or
                self.schema_hybrid_rrf_k < 1 or
                self.max_output_tokens < 1 or not 0 <= self.rate_limit_retries <= 10):
            raise ValueError("Invalid timeout, token limit, or retry count (0-10)")
        if self.provider == "compatible":
            from urllib.parse import urlsplit
            url = urlsplit(self.base_url)
            if not self.model or url.scheme not in {"https", "http"} or not url.hostname or url.username or url.password or url.query or url.fragment:
                raise ValueError("Compatible provider requires LLM_MODEL and an http(s) LLM_BASE_URL without credentials or query")
        if (self.schema_strategy in {"embedding", "dense", "hybrid"} and
                self.embedding_provider == "compatible"):
            from urllib.parse import urlsplit
            url = urlsplit(self.embedding_base_url)
            if (not self.embedding_model or url.scheme not in {"https", "http"} or
                    not url.hostname or url.username or url.password or url.query or url.fragment):
                raise ValueError("Compatible embeddings require EMBEDDING_MODEL and an http(s) EMBEDDING_BASE_URL")

    def experiment_metadata(self):
        return {"provider": self.provider, "endpoint": self.base_url or "https://api.groq.com",
                "requests_per_minute": self.requests_per_minute,
                "rate_limit_retries": self.rate_limit_retries, "max_wait_seconds": self.max_wait_seconds,
                "request_timeout": self.request_timeout, "max_output_tokens": self.max_output_tokens}

    def retrieval_metadata(self):
        vector_strategy = self.schema_strategy in {"embedding", "hash_vector", "dense", "hybrid"}
        if self.schema_strategy == "hash_vector":
            backend = "hash_vector"
        elif self.schema_strategy == "dense":
            backend = "dense"
        elif self.schema_strategy == "hybrid":
            backend = ("hybrid_hash_vector" if self.embedding_provider == "hash"
                       else "hybrid_dense")
        elif vector_strategy:
            backend = {"hash": "hash_vector", "compatible": "dense"}[self.embedding_provider]
        else:
            backend = self.schema_strategy
        actual_provider = ("hash" if self.schema_strategy == "hash_vector" else
                           "compatible" if self.schema_strategy == "dense" else
                           self.embedding_provider)
        return {"strategy": self.schema_strategy, "ranking_backend": backend,
                "top_k": self.schema_top_k,
                "expand_foreign_keys": self.schema_expand_foreign_keys,
                "hybrid_rrf_k": self.schema_hybrid_rrf_k,
                "embedding_provider": actual_provider if vector_strategy else None,
                "embedding_model": (self.embedding_model if actual_provider == "compatible"
                                    else "hashing-lexical-v1")
                if vector_strategy else None}

    @classmethod
    def load(cls) -> "Settings":
        load_dotenv(ROOT / ".env")
        path = Path(os.getenv("DATABASE_PATH", "chinook.db"))
        cache_path = Path(os.getenv("CACHE_PATH", "results/accepted-answers.sqlite3"))
        provider = os.getenv("LLM_PROVIDER", "groq") or "groq"
        fallback_model = (os.getenv("GROQ_MODEL") or "llama-3.1-8b-instant") if provider == "groq" else ""
        model = os.getenv("LLM_MODEL") or fallback_model
        cache_value = os.getenv("CACHE_ENABLED", "true").strip().casefold()
        expansion_value = os.getenv("SCHEMA_EXPAND_FOREIGN_KEYS", "true").strip().casefold()
        if cache_value not in {"true", "false", "1", "0", "yes", "no"}:
            raise ValueError("CACHE_ENABLED must be true or false")
        if expansion_value not in {"true", "false", "1", "0", "yes", "no"}:
            raise ValueError("SCHEMA_EXPAND_FOREIGN_KEYS must be true or false")
        return cls(
            database_path=path if path.is_absolute() else ROOT / path,
            model=model,
            provider=provider,
            base_url=os.getenv("LLM_BASE_URL", ""),
            requests_per_minute=float(os.getenv("LLM_REQUESTS_PER_MINUTE", "20")),
            rate_limit_retries=int(os.getenv("LLM_RATE_LIMIT_RETRIES", "3")),
            max_wait_seconds=float(os.getenv("LLM_MAX_WAIT_SECONDS", "120")),
            request_timeout=float(os.getenv("LLM_TIMEOUT_SECONDS", "30")),
            max_output_tokens=int(os.getenv("LLM_MAX_OUTPUT_TOKENS", "2048")),
            schema_strategy=os.getenv("SCHEMA_STRATEGY", "full") or "full",
            schema_top_k=int(os.getenv("SCHEMA_TOP_K", "4")),
            schema_expand_foreign_keys=expansion_value in {"true", "1", "yes"},
            schema_hybrid_rrf_k=int(os.getenv("SCHEMA_HYBRID_RRF_K", "60")),
            embedding_provider=os.getenv("EMBEDDING_PROVIDER", "hash") or "hash",
            embedding_base_url=os.getenv("EMBEDDING_BASE_URL", ""),
            embedding_model=os.getenv("EMBEDDING_MODEL", ""),
            embedding_timeout=float(os.getenv("EMBEDDING_TIMEOUT_SECONDS", "30")),
            cache_enabled=cache_value in {"true", "1", "yes"},
            cache_path=cache_path if cache_path.is_absolute() else ROOT / cache_path,
        )


def create_llm(settings: Settings):
    from src.providers import CompatibleChatModel, PacedModel
    key = (os.getenv("LLM_API_KEY") or (os.getenv("GROQ_API_KEY", "") if settings.provider == "groq" else "")).strip()
    if not key or key == "your_groq_api_key_here":
        raise ValueError("Set LLM_API_KEY (or GROQ_API_KEY for Groq) in .env.")
    if settings.provider == "groq":
        from langchain_groq import ChatGroq
        model = ChatGroq(model=settings.model, api_key=key, temperature=0,
                        timeout=settings.request_timeout, max_retries=0, max_tokens=settings.max_output_tokens)
    else:
        model = CompatibleChatModel(settings.base_url, key, settings.model,
                                    settings.request_timeout, settings.max_output_tokens)
    return PacedModel(model, settings.requests_per_minute, settings.rate_limit_retries, settings.max_wait_seconds)


def create_schema_retriever(settings: Settings, database):
    from src.schema_retrieval import (CompatibleEmbedder, HashingEmbedder,
                                      RetrievalConfig, SchemaRetriever)
    embedder = None
    vector_strategy = settings.schema_strategy in {"embedding", "hash_vector", "dense", "hybrid"}
    if vector_strategy:
        if settings.schema_strategy == "hash_vector" or settings.embedding_provider == "hash":
            if settings.schema_strategy == "dense":
                raise ValueError("SCHEMA_STRATEGY=dense requires EMBEDDING_PROVIDER=compatible")
            embedder = HashingEmbedder()
        else:
            key = (os.getenv("EMBEDDING_API_KEY") or os.getenv("LLM_API_KEY") or "").strip()
            if not key:
                raise ValueError("Set EMBEDDING_API_KEY for compatible embedding retrieval")
            embedder = CompatibleEmbedder(settings.embedding_base_url, key,
                                           settings.embedding_model, settings.embedding_timeout)
    config = RetrievalConfig(
        strategy=settings.schema_strategy,
        top_k=settings.schema_top_k,
        expand_foreign_keys=settings.schema_expand_foreign_keys,
        hybrid_rrf_k=settings.schema_hybrid_rrf_k,
    )
    return SchemaRetriever(database, embedder=embedder, config=config)
