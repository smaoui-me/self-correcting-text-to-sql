from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from langchain_core.messages import HumanMessage

from src.config import Settings, create_llm
from src.providers import CompatibleChatModel, PacedModel, ProviderHTTPError, retry_delay
from src.telemetry import invoke_observed


class Clock:
    now = 0.0
    def time(self):
        return self.now
    def sleep(self, seconds):
        self.now += seconds


def error(status=429, headers=None):
    return ProviderHTTPError(httpx.Response(status, headers=headers or {}))


class Model:
    def __init__(self, replies):
        self.replies = iter(replies)
    def invoke(self, messages):
        value = next(self.replies)
        if isinstance(value, Exception):
            raise value
        return SimpleNamespace(content=value, response_metadata={})


def paced(replies, **kwargs):
    clock = Clock()
    model = PacedModel(Model(replies), clock=clock.time, sleep=clock.sleep, jitter=lambda: 0, **kwargs)
    return model, clock


def test_retry_after_pacing_and_recovered_error_telemetry():
    model, clock = paced([error(headers={"Retry-After": "8"}), "ok", "next"], rpm=30)
    _, event = invoke_observed(model, [], "generate_sql")
    assert clock.now == 8
    assert event["transport"] == {"http_attempts": 2, "rate_limit_responses": 1, "wait_seconds": 8}
    model.invoke([])
    assert clock.now == 10


def test_budget_does_not_shorten_server_delay():
    model, clock = paced([error(headers={"Retry-After": "3600"})], max_wait=10)
    with pytest.raises(ProviderHTTPError):
        model.invoke([])
    assert clock.now == 0
    with pytest.raises(TimeoutError):
        model.invoke([])


def test_authentication_is_not_retried():
    model, clock = paced([error(401)])
    with pytest.raises(ProviderHTTPError):
        model.invoke([])
    assert model.last_call_stats["http_attempts"] == 1
    assert clock.now == 0


def test_fallback_and_retry_limit():
    model, clock = paced([error(), error(), error()], rpm=0, max_retries=2)
    with pytest.raises(ProviderHTTPError):
        model.invoke([])
    assert clock.now == 3
    assert model.last_call_stats["http_attempts"] == 3


def test_groq_reset_headers_and_http_date():
    assert retry_delay({"x-ratelimit-remaining-tokens": "0", "x-ratelimit-reset-tokens": "1m2.5s"}, 1) == 62.5
    assert retry_delay({"x-ratelimit-remaining-requests": "0", "x-ratelimit-reset-requests": "1d"}, 1) == 86400
    assert retry_delay({"retry-after": "Thu, 01 Jan 1970 00:01:00 GMT"}, 1, wall_clock=lambda: 0) == 60
    assert retry_delay({"retry-after": "nonsense"}, 3) == 3


def test_compatible_request_and_usage(monkeypatch):
    requests = []
    original = httpx.Client
    def handler(request):
        import json
        requests.append((str(request.url), json.loads(request.content)))
        return httpx.Response(200, json={"choices": [{"message": {"content": "SELECT 1"}}],
            "usage": {"prompt_tokens": 4, "completion_tokens": 3, "total_tokens": 7}})
    monkeypatch.setattr(httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(handler), **kw))
    model = CompatibleChatModel("https://example.test/v1", "test-key", "test-model", 30, 128)
    _, event = invoke_observed(model, [HumanMessage(content="one")], "generate_sql")
    assert event["token_usage"]["total_tokens"] == 7
    assert requests[0][0] == "https://example.test/v1/chat/completions"
    assert requests[0][1]["model"] == "test-model"


def test_settings_legacy_and_generic(monkeypatch):
    monkeypatch.setattr("src.config.load_dotenv", lambda *args: None)
    for key in ("LLM_MODEL", "LLM_PROVIDER", "LLM_BASE_URL"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("GROQ_MODEL", "legacy-model")
    assert Settings.load().model == "legacy-model"
    monkeypatch.setenv("LLM_PROVIDER", "compatible")
    monkeypatch.setenv("LLM_MODEL", "custom-model")
    monkeypatch.setenv("LLM_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    settings = Settings.load()
    assert isinstance(create_llm(settings).model, CompatibleChatModel)
    assert "test-key" not in str(settings.experiment_metadata())


@pytest.mark.parametrize("changes", [{"requests_per_minute": -1}, {"requests_per_minute": float('nan')},
    {"rate_limit_retries": 11}, {"request_timeout": 0}, {"provider": "invalid"},
    {"provider": "compatible", "base_url": "https://secret:password@example.test"},
    {"schema_strategy": "invalid"}, {"schema_top_k": 0},
    {"schema_strategy": "embedding", "embedding_provider": "compatible"},
    {"database_path": Path("same.sqlite3"), "cache_path": Path("same.sqlite3")}])
def test_invalid_configuration(changes):
    with pytest.raises(ValueError):
        options = changes.copy()
        database_path = options.pop("database_path", Path("chinook.db"))
        Settings(database_path, **options)
