"""FAZ 7D-1: every physical HTTP request is recorded (FAZ 7C-2 errata E1); the retry policy
itself is unchanged."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from app.benchmark.llm_recording import CallLog, CallSequence, RecordingProvider
from app.benchmark.metrics import token_rates
from app.llm.base import (
    ChatMessage,
    GenerationConfig,
    LLMRequest,
    LLMResponseError,
    LLMServerError,
    LLMTimeoutError,
)
from app.llm.ollama_provider import OllamaProvider

OK = {
    "model": "m",
    "message": {"role": "assistant", "content": '{"status": "ready"}'},
    "done_reason": "stop",
    "prompt_eval_count": 120,
    "eval_count": 8,
    "prompt_eval_duration": 400_000_000,
    "eval_duration": 160_000_000,
    "total_duration": 600_000_000,
    "load_duration": 1_000_000,
}
REPEAT = {"error": "prediction aborted, token repeat limit reached"}
REQUEST = LLMRequest(messages=[ChatMessage(role="user", content="hi")])


def _provider(
    responses: list[Callable[[httpx.Request], httpx.Response]],
    slept: list[float] | None = None,
) -> OllamaProvider:
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        return queue.pop(0)(request)

    return OllamaProvider(
        base_url="http://ollama",
        model="m",
        config=GenerationConfig(seed=42),
        transport=httpx.MockTransport(handler),
        sleep=(slept.append if slept is not None else lambda _s: None),
    )


def _status(code: int, body: dict[str, Any]) -> Callable[[httpx.Request], httpx.Response]:
    return lambda _r: httpx.Response(code, json=body)


def _raise(exc: Exception) -> Callable[[httpx.Request], httpx.Response]:
    def handler(_r: httpx.Request) -> httpx.Response:
        raise exc

    return handler


def _observe(provider: OllamaProvider) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []
    provider.set_attempt_observer(seen.append)
    return seen


def test_silent_retry_is_now_visible_and_the_policy_is_unchanged() -> None:
    slept: list[float] = []
    provider = _provider([_status(500, REPEAT), _status(200, OK)], slept)
    seen = _observe(provider)
    response = provider.generate(REQUEST)
    assert response.text == '{"status": "ready"}'
    assert slept == [1.0]  # one retry after 1 s, as before
    first, second = seen
    assert first["attempt"] == 1
    assert second["attempt"] == 2
    assert first["status_code"] == 500
    assert first["outcome"] == "llm_server_error"
    assert first["retried"] is True
    assert first["retry_reason"] == "llm_server_error"
    assert first["retry_delay_s"] == 1.0
    assert second["status_code"] == 200
    assert second["outcome"] == "ok"
    assert second["retried"] is False
    assert second["retry_reason"] is None
    assert (second["input_tokens"], second["output_tokens"]) == (120, 8)
    assert first["request_id"] != second["request_id"]
    for record in seen:
        assert record["duration_ms"] >= 0
        assert record["finished_at"] >= record["started_at"]
        assert record["path"] == "/api/chat"


def test_failed_retry_records_both_requests() -> None:
    provider = _provider([_status(500, REPEAT), _status(500, REPEAT)])
    seen = _observe(provider)
    with pytest.raises(LLMServerError):
        provider.generate(REQUEST)
    assert [r["retried"] for r in seen] == [True, False]
    assert [r["outcome"] for r in seen] == ["llm_server_error"] * 2


def test_timeout_is_recorded_and_not_retried() -> None:
    slept: list[float] = []
    provider = _provider([_raise(httpx.ReadTimeout("slow"))], slept)
    seen = _observe(provider)
    with pytest.raises(LLMTimeoutError):
        provider.generate(REQUEST)
    assert slept == []
    assert [(r["outcome"], r["status_code"], r["retried"]) for r in seen] == [
        ("llm_timeout", None, False)
    ]


def test_connection_error_then_success() -> None:
    provider = _provider([_raise(httpx.ConnectError("down")), _status(200, OK)])
    seen = _observe(provider)
    provider.generate(REQUEST)
    assert [(r["outcome"], r["status_code"]) for r in seen] == [
        ("llm_connection_error", None),
        ("ok", 200),
    ]


def test_non_retryable_status_and_invalid_json_are_single_requests() -> None:
    provider = _provider([_status(400, {"error": "bad"})])
    seen = _observe(provider)
    with pytest.raises(LLMResponseError):
        provider.generate(REQUEST)
    assert [(r["status_code"], r["retried"]) for r in seen] == [(400, False)]

    provider = _provider([lambda _r: httpx.Response(200, content=b"not json")])
    seen = _observe(provider)
    with pytest.raises(LLMResponseError):
        provider.generate(REQUEST)
    assert [r["outcome"] for r in seen] == ["llm_invalid_provider_response"]


def test_a_failing_observer_never_changes_the_result() -> None:
    provider = _provider([_status(500, REPEAT), _status(200, OK)])

    def broken(_record: dict[str, Any]) -> None:
        raise RuntimeError("observer bug")

    provider.set_attempt_observer(broken)
    assert provider.generate(REQUEST).output_tokens == 8


def test_recording_links_physical_requests_to_the_logical_call() -> None:
    log = CallLog()
    inner = _provider([_status(500, REPEAT), _status(200, OK), _status(200, OK)])
    recorder = RecordingProvider(inner, log, CallSequence())
    recorder.generate(REQUEST)
    recorder.generate(REQUEST)
    first, second = log.calls
    assert first.http_requests == 2
    assert second.http_requests == 1
    assert {a["call_id"] for a in first.http_attempts or []} == {first.call_id}
    assert first.call_id != second.call_id
    summary = log.summary()
    assert summary["calls"] == 2  # logical calls
    assert summary["http_requests"] == 3  # physical requests
    assert summary["http_retries"] == 1
    assert summary["calls_retried_then_ok"] == 1
    per_call = summary["per_call"]
    assert per_call[0]["http_requests"] == 2
    json.dumps(summary)
    assert inner._attempt_observer is None  # detached after each call


def test_recording_of_a_failed_call_keeps_its_requests() -> None:
    log = CallLog()
    recorder = RecordingProvider(_provider([_status(500, REPEAT), _status(500, REPEAT)]), log)
    with pytest.raises(LLMServerError):
        recorder.generate(REQUEST)
    (call,) = log.calls
    assert call.error_code == "llm_server_error"
    assert call.http_requests == 2
    assert log.summary()["calls_retried_then_ok"] == 0


def test_providers_without_http_report_unknown_request_counts() -> None:
    from app.llm.mock_provider import MockLLMProvider

    log = CallLog()
    RecordingProvider(MockLLMProvider(lambda _r: "{}", model="x"), log).generate(REQUEST)
    summary = log.summary()
    assert summary["http_requests"] is None
    assert summary["http_retries"] is None


def test_token_rates_use_successful_calls_with_durations() -> None:
    calls: list[dict[str, Any]] = [
        {
            "input_tokens": 1000,
            "output_tokens": 100,
            "timings_ms": {"prompt_eval": 2000, "eval": 20000},
        },
        {
            "input_tokens": 500,
            "output_tokens": 50,
            "timings_ms": {"prompt_eval": 1000, "eval": 10000},
        },
        {"input_tokens": 999, "output_tokens": 9, "timings_ms": None, "error_code": "llm_timeout"},
    ]
    assert token_rates(calls) == (500.0, 5.0)
    assert token_rates([]) == (None, None)
