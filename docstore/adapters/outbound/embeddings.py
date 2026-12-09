"""ADP-20: Azure AI Foundry embeddings, paced to the deployment's tokens-per-minute quota.

`FakeEmbedder` is the in-memory embedder for tests and for development without Azure
(MOD-02.1). It is never selected unless EMBED_PROVIDER=fake.
"""

from __future__ import annotations

import hashlib
import math
import re
import threading
import time
from collections.abc import Callable, Sequence
from typing import Any

import structlog

from docstore.ports.errors import PermanentError, TransientError

log = structlog.get_logger()

MAX_THROTTLE_WAIT_S = 600  # ADP-19 / ADP-20: give up after 10 minutes of 429s


class TokenBucket:
    """Process-local pacing: at most `tpm` tokens in any rolling minute (WF-01.6)."""

    def __init__(
        self,
        tpm: int | None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.tpm = tpm
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._events: list[tuple[float, int]] = []

    def acquire(self, tokens: int) -> None:
        if not self.tpm:
            return
        tokens = min(tokens, self.tpm)
        while True:
            with self._lock:
                now = self._clock()
                self._events = [(t, n) for t, n in self._events if now - t < 60]
                used = sum(n for _, n in self._events)
                if used + tokens <= self.tpm:
                    self._events.append((now, tokens))
                    return
                wait = 60 - (now - self._events[0][0]) + 0.05
            self._sleep(max(wait, 0.05))


class AzureFoundryEmbedder:
    def __init__(
        self,
        endpoint: str,
        deployment: str,
        dimensions: int,
        api_version: str,
        auth: str,
        api_key: str | None,
        tpm_limit: int | None,
        count_tokens: Callable[[str], int],
        http_client: Any = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """`http_client` (an httpx.Client) and `sleep` are for tests only."""
        from openai import AzureOpenAI  # noqa: PLC0415

        kwargs: dict[str, Any] = {
            "azure_endpoint": endpoint,
            "api_version": api_version,
            "max_retries": 0,
            "timeout": 60.0,
        }
        if http_client is not None:
            kwargs["http_client"] = http_client
        if auth == "api_key":
            if not api_key:
                raise ValueError("AZURE_AUTH=api_key needs AZURE_OPENAI_API_KEY")
            kwargs["api_key"] = api_key
        else:
            from azure.identity import DefaultAzureCredential, get_bearer_token_provider  # noqa: PLC0415

            kwargs["azure_ad_token_provider"] = get_bearer_token_provider(
                DefaultAzureCredential(), "https://cognitiveservices.azure.com/.default"
            )
        self._client = AzureOpenAI(**kwargs)
        self._deployment = deployment
        self._dimensions = dimensions
        self._count = count_tokens
        self._bucket = TokenBucket(tpm_limit, sleep=sleep)
        self._sleep = sleep
        self.tokens_used = 0

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        import openai  # noqa: PLC0415

        self._bucket.acquire(sum(self._count(t) for t in texts))
        deadline = time.monotonic() + MAX_THROTTLE_WAIT_S
        while True:
            try:
                resp = self._client.embeddings.create(
                    model=self._deployment, input=list(texts), dimensions=self._dimensions
                )
                break
            except openai.RateLimitError as exc:
                wait = _retry_after(exc.response.headers if exc.response else {})
                if time.monotonic() + wait > deadline:
                    raise TransientError("embedding quota: throttled for 10 minutes") from exc
                log.warning("embed_throttled", wait_s=wait)
                self._sleep(wait)
            except (
                openai.APITimeoutError,
                openai.APIConnectionError,
                openai.InternalServerError,
            ) as exc:
                raise TransientError(str(exc)) from exc
            except openai.BadRequestError as exc:
                raise PermanentError("embed_rejected", str(exc)[:300]) from exc
            except (
                openai.AuthenticationError,
                openai.PermissionDeniedError,
                openai.NotFoundError,
            ) as exc:
                raise TransientError(f"embedding endpoint refused: {exc}") from exc
        self.tokens_used += resp.usage.total_tokens if resp.usage else 0
        data = sorted(resp.data, key=lambda d: d.index)
        return [list(d.embedding) for d in data]


def _retry_after(headers: Any) -> float:
    for key in ("retry-after-ms", "retry-after"):
        value = headers.get(key) if headers else None
        if value:
            try:
                return float(value) / (1000 if key.endswith("ms") else 1)
            except ValueError:
                continue
    return 10.0


_WORD = re.compile(r"\w+", re.UNICODE)


class FakeEmbedder:
    """Deterministic bag-of-words vectors: shared words give similar vectors. Tests only."""

    def __init__(self, dimensions: int = 1024) -> None:
        self.dimensions = dimensions
        self.calls = 0

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls += 1
        out = []
        for text in texts:
            vec = [0.0] * self.dimensions
            for word in _WORD.findall(text.lower()):
                h = int.from_bytes(hashlib.blake2b(word.encode(), digest_size=8).digest(), "big")
                vec[h % self.dimensions] += 1.0 if (h >> 32) & 1 else -1.0
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            out.append([v / norm for v in vec])
        return out
