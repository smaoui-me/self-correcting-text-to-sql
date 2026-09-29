"""Chat-completions adapter and shared, bounded request pacing."""
import math
import random
import re
import time
from email.utils import parsedate_to_datetime

import httpx
from langchain_core.messages import AIMessage


class ProviderHTTPError(Exception):
    def __init__(self, response):
        self.response = response
        self.status_code = response.status_code
        super().__init__(f"Model endpoint returned HTTP {self.status_code}")


class CompatibleChatModel:
    """For endpoints implementing the OpenAI-compatible chat/completions wire format."""
    def __init__(self, base_url, api_key, model, timeout, max_tokens):
        self.base_url, self.api_key, self.model = base_url.rstrip("/"), api_key, model
        self.timeout, self.max_tokens = timeout, max_tokens

    def invoke(self, messages):
        roles = {"system": "system", "human": "user", "ai": "assistant"}
        payload = {"model": self.model, "messages": [
            {"role": roles[m.type], "content": m.content} for m in messages],
            "temperature": 0, "max_tokens": self.max_tokens, "stream": False}
        # No implicit transport retries; PacedModel owns the retry budget.
        with httpx.Client(timeout=self.timeout) as client:
            response = client.post(self.base_url + "/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"}, json=payload)
        if response.is_error:
            raise ProviderHTTPError(response)
        data = response.json()
        return AIMessage(content=data["choices"][0]["message"].get("content") or "",
                         response_metadata={"token_usage": data.get("usage", {}),
                                            "headers": dict(response.headers)})


def retry_delay(headers, fallback, wall_clock=time.time):
    """Honor Retry-After. Groq reset-requests is daily, not per-minute."""
    raw = headers.get("retry-after")
    if raw:
        try:
            value = float(raw)
            if math.isfinite(value) and value >= 0:
                return value
        except ValueError:
            try:
                return max(0.0, parsedate_to_datetime(raw).timestamp() - wall_clock())
            except (ValueError, TypeError, OverflowError):
                pass
    waits = []
    for suffix in ("tokens", "requests"):
        if headers.get(f"x-ratelimit-remaining-{suffix}") != "0":
            continue
        raw = headers.get(f"x-ratelimit-reset-{suffix}", "")
        if re.fullmatch(r"(?:\d+(?:\.\d+)?(?:ms|s|m|h|d))+", raw):
            units = {"ms": .001, "s": 1, "m": 60, "h": 3600, "d": 86400}
            waits.append(sum(float(n) * units[u] for n, u in re.findall(r"(\d+(?:\.\d+)?)(ms|s|m|h|d)", raw)))
    return max(waits) if waits else fallback


class PacedModel:
    """Single-process synchronous policy, shared by every graph stage.

    The wait budget bounds sleep per logical call, not network execution time.
    Rate-limit attempts are separate from SQL correction attempts.
    """
    def __init__(self, model, rpm=20, max_retries=3, max_wait=120,
                 clock=time.monotonic, sleep=time.sleep, jitter=random.random):
        self.model, self.rpm = model, rpm
        self.max_retries, self.max_wait = max_retries, max_wait
        self.clock, self.sleep, self.jitter = clock, sleep, jitter
        self.next_request = 0.0
        self.last_call_stats = {}

    def invoke(self, messages):
        stats = {"http_attempts": 0, "rate_limit_responses": 0, "wait_seconds": 0.0}
        self.last_call_stats = stats

        def wait(seconds):
            if seconds > self.max_wait - stats["wait_seconds"]:
                return False
            remaining = seconds
            while remaining > 0:
                chunk = min(remaining, 60)
                self.sleep(chunk)
                remaining -= chunk
            stats["wait_seconds"] += seconds
            return True

        for attempt in range(self.max_retries + 1):
            if not wait(max(0, self.next_request - self.clock())):
                raise TimeoutError("Model pacing wait budget exceeded")
            self.next_request = self.clock() + (60 / self.rpm if self.rpm else 0)
            stats["http_attempts"] += 1
            try:
                return self.model.invoke(messages)
            except Exception as exc:
                if getattr(exc, "status_code", None) != 429:
                    raise
                stats["rate_limit_responses"] += 1
                headers = getattr(getattr(exc, "response", None), "headers", {})
                delay = retry_delay(headers, min(2 ** attempt, 30) + self.jitter())
                # Preserve the server's cooldown across logical calls too.
                self.next_request = max(self.next_request, self.clock() + delay)
                if attempt == self.max_retries or delay > self.max_wait - stats["wait_seconds"]:
                    raise
                # The next iteration waits for the longer of pacing and cooldown.
