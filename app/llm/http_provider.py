"""Shared HTTP plumbing for HTTP-based providers: timeouts, bounded retries, error mapping."""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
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


HttpAttemptObserver = Callable[[dict[str, Any]], None]


def _token_counts(data: Any) -> dict[str, int | None]:
    """Provider-reported token counts of a successful response (Ollama field names)."""
    if not isinstance(data, dict):
        return {"input_tokens": None, "output_tokens": None}
    counts = {
        "input_tokens": data.get("prompt_eval_count"),
        "output_tokens": data.get("eval_count"),
    }
    return {
        k: v if isinstance(v, int) and not isinstance(v, bool) else None for k, v in counts.items()
    }


class HttpProviderBase:
    """``set_attempt_observer`` (FAZ 7D-1): the observer receives one record per PHYSICAL HTTP
    request, including requests that are retried, so retries are visible next to the logical
    call. Observation never changes the retry policy or the result."""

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
        self._attempt_observer: HttpAttemptObserver | None = None

    def set_attempt_observer(self, observer: HttpAttemptObserver | None) -> None:
        self._attempt_observer = observer

    def _observe(self, record: dict[str, Any]) -> None:
        if self._attempt_observer is None:
            return
        try:
            self._attempt_observer(record)
        except Exception:  # observation must never change a call's outcome
            logger.exception("http attempt observer failed")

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
            record: dict[str, Any] = {
                "request_id": uuid.uuid4().hex,
                "attempt": attempt + 1,
                "path": path,
                "started_at": datetime.now(UTC).isoformat(),
                "status_code": None,
                "input_tokens": None,
                "output_tokens": None,
            }

            try:
                response = self._client.post(path, json=payload)
            except httpx.TimeoutException as exc:
                self._finish_attempt(record, started, LLMTimeoutError.code, retry=False)
                raise LLMTimeoutError(
                    f"{self.provider_name} request timed out after {self._config.timeout_seconds}s"
                ) from exc
            except httpx.TransportError as exc:
                error: LLMError = LLMConnectionError(
                    f"cannot reach {self.provider_name} endpoint: {type(exc).__name__}"
                )
            else:
                latency_ms = int((self._clock() - started) * 1000)
                record["status_code"] = response.status_code
                if response.status_code == 200:
                    try:
                        data = response.json()
                    except ValueError as exc:
                        self._finish_attempt(record, started, LLMResponseError.code, retry=False)
                        raise LLMResponseError("provider response is not valid JSON") from exc
                    record.update(_token_counts(data))
                    self._finish_attempt(record, started, "ok", retry=False)
                    return data, latency_ms
                error = self._map_status(response)
            if not error.retryable or attempt >= self._max_retries:
                self._finish_attempt(record, started, error.code, retry=False)
                raise error
            delay = float(min(10, 2**attempt))
            self._finish_attempt(record, started, error.code, retry=True, delay=delay)
            logger.warning(
                "llm request failed, retrying",
                extra={"provider": self.provider_name, "error": error.code, "delay_s": delay},
            )
            self._sleep(delay)
        raise AssertionError("unreachable")  # pragma: no cover

    def _finish_attempt(
        self,
        record: dict[str, Any],
        started: float,
        outcome: str,
        *,
        retry: bool,
        delay: float | None = None,
    ) -> None:
        """Complete one physical request's record and hand it to the observer."""
        record.update(
            finished_at=datetime.now(UTC).isoformat(),
            duration_ms=round((self._clock() - started) * 1000),
            outcome=outcome,
            retried=retry,
            retry_reason=outcome if retry else None,
            retry_delay_s=delay,
        )
        self._observe(record)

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
