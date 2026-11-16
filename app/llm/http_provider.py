"""Shared HTTP plumbing for HTTP-based providers: timeouts, bounded retries, error mapping."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

import httpx

from app.core.http import shared_ssl_context
from app.core.security import redact_secrets
from app.llm.base import (
    GenerationConfig,
    LLMAuthError,
    LLMConnectionError,
    LLMError,
    LLMModelNotFoundError,
    LLMRateLimitError,
    LLMResponseError,
    LLMServerError,
    LLMTimeoutError,
)

logger = logging.getLogger(__name__)


def build_http_client(
    base_url: str,
    timeout_seconds: float,
    *,
    headers: dict[str, str] | None = None,
    transport: httpx.BaseTransport | None = None,
) -> httpx.Client:
    """The HTTP client every provider uses (also for a shared, persistent connection)."""
    return httpx.Client(
        base_url=base_url.rstrip("/"),
        headers={"User-Agent": "self-healing-patch-agent", **(headers or {})},
        timeout=httpx.Timeout(timeout_seconds, connect=min(timeout_seconds, 10.0)),
        transport=transport,
        verify=shared_ssl_context(),
    )


class HttpProviderBase:
    provider_name = "http"

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        config: GenerationConfig,
        headers: dict[str, str] | None = None,
        max_retries: int = 1,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.perf_counter,
        client: httpx.Client | None = None,
    ) -> None:
        """``client``: a caller-owned client (persistent connection reused across providers);
        ``close()`` then leaves it open. Otherwise every provider opens its own connection."""
        self._model = model
        self._config = config
        self._max_retries = max_retries
        self._sleep = sleep
        self._clock = clock
        self._owns_client = client is None
        self._client = client or build_http_client(
            base_url, config.timeout_seconds, headers=headers, transport=transport
        )

    @property
    def name(self) -> str:
        return self.provider_name

    @property
    def model(self) -> str:
        return self._model

    @property
    def config(self) -> GenerationConfig:
        return self._config

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def _post_json(self, path: str, payload: dict[str, Any]) -> tuple[Any, int]:
        """POST with retries for connection errors, 429 and 5xx. Timeouts are NOT retried:
        a timed-out generation is expensive and likely to time out again."""
        for attempt in range(self._max_retries + 1):
            started = self._clock()
            try:
                response = self._client.post(path, json=payload)
            except httpx.TimeoutException as exc:
                raise LLMTimeoutError(
                    f"{self.provider_name} request timed out after {self._config.timeout_seconds}s"
                ) from exc
            except httpx.TransportError as exc:
                error: LLMError = LLMConnectionError(
                    f"cannot reach {self.provider_name} endpoint: {type(exc).__name__}"
                )
            else:
                latency_ms = int((self._clock() - started) * 1000)
                if response.status_code == 200:
                    try:
                        return response.json(), latency_ms
                    except ValueError as exc:
                        raise LLMResponseError("provider response is not valid JSON") from exc
                error = self._map_status(response)
            if not error.retryable or attempt >= self._max_retries:
                raise error
            delay = float(min(10, 2**attempt))
            logger.warning(
                "llm request failed, retrying",
                extra={"provider": self.provider_name, "error": error.code, "delay_s": delay},
            )
            self._sleep(delay)
        raise AssertionError("unreachable")  # pragma: no cover

    def _map_status(self, response: httpx.Response) -> LLMError:
        status = response.status_code
        detail = self._error_detail(response)
        text = f"{self.provider_name} HTTP {status}: {detail}"
        if status in (401, 403):
            return LLMAuthError(text)
        if status == 404 or ("not found" in detail.lower() and "model" in detail.lower()):
            return LLMModelNotFoundError(f"{text} (model {self._model!r})")
        if status == 429:
            return LLMRateLimitError(text)
        if status >= 500:
            return LLMServerError(text)
        return LLMResponseError(text)

    @staticmethod
    def _error_detail(response: httpx.Response) -> str:
        try:
            body = response.json()
        except ValueError:
            return redact_secrets(response.text[:300]) or response.reason_phrase
        if isinstance(body, dict):
            error = body.get("error")
            if isinstance(error, dict):
                error = error.get("message")
            if isinstance(error, str):
                return redact_secrets(error)[:300]
        return response.reason_phrase or "error"
