"""Per-call LLM measurement, Ollama phase timings and the warm-up (no real Ollama)."""

from __future__ import annotations

import pytest

from app.benchmark.llm_recording import WARMUP_PROMPT, CallLog, RecordingProvider, warm_up
from app.llm.base import ChatMessage, LLMRequest, LLMResponse, LLMServerError, LLMTimeoutError
from app.llm.mock_provider import MockLLMProvider
from app.llm.ollama_provider import ollama_timings_ms

REQUEST = LLMRequest(messages=[ChatMessage(role="user", content="hi")])


def test_ollama_timings_are_converted_from_nanoseconds() -> None:
    data = {
        "load_duration": 2_500_000_000,
        "prompt_eval_duration": 400_000_000,
        "eval_duration": 1_000_000_000,
        "total_duration": 4_000_000_000,
    }
    assert ollama_timings_ms(data) == {
        "load": 2500,
        "prompt_eval": 400,
        "eval": 1000,
        "total": 4000,
    }


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ({}, None),
        ("not a dict", None),
        ({"load_duration": "fast", "total_duration": True}, None),
        ({"load_duration": -1, "eval_duration": 3_000_000}, {"eval": 3}),
    ],
)
def test_missing_timings_are_never_invented(data: object, expected: object) -> None:
    assert ollama_timings_ms(data) == expected


class _Timed(MockLLMProvider):
    def __init__(self, timings: dict[str, int] | None) -> None:
        super().__init__(lambda _r: "{}", model="m")
        self._timings = timings

    def generate(self, request: LLMRequest) -> LLMResponse:
        response = super().generate(request)
        return response.model_copy(
            update={
                "provider_timings_ms": self._timings,
                "input_tokens": 10,
                "output_tokens": 5,
            }
        )


class _Failing(MockLLMProvider):
    def __init__(self, error: Exception) -> None:
        super().__init__(lambda _r: "{}", model="m")
        self._error = error

    def generate(self, request: LLMRequest) -> LLMResponse:
        raise self._error


def test_recording_provider_is_transparent_and_records_calls() -> None:
    log = CallLog()
    inner = _Timed({"load": 900, "prompt_eval": 50, "eval": 200, "total": 1200})
    provider = RecordingProvider(inner, log)
    assert (provider.name, provider.model, provider.config) == (
        inner.name,
        inner.model,
        inner.config,
    )
    assert provider.generate(REQUEST).text == "{}"
    provider.generate(REQUEST)
    summary = log.summary()
    assert summary["calls"] == 2
    assert summary["failed_calls"] == 0
    assert summary["load_ms"] == 1800
    assert summary["provider_total_ms"] == 2400
    assert summary["max_load_ms"] == 900
    assert summary["per_call"][0]["input_tokens"] == 10
    provider.close()


def test_timeouts_are_counted_separately_and_reraised() -> None:
    log = CallLog()
    with pytest.raises(LLMTimeoutError):
        RecordingProvider(_Failing(LLMTimeoutError("slow")), log).generate(REQUEST)
    with pytest.raises(LLMServerError):
        RecordingProvider(_Failing(LLMServerError("boom")), log).generate(REQUEST)
    summary = log.summary()
    assert summary["timeouts"] == 1
    assert summary["errors"] == {"llm_server_error": 1, "llm_timeout": 1}
    assert summary["failed_calls"] == 2
    assert summary["load_ms"] is None  # no successful call: nothing measured


def test_partial_timings_do_not_produce_understated_sums() -> None:
    log = CallLog()
    RecordingProvider(_Timed({"load": 5, "total": 10}), log).generate(REQUEST)
    RecordingProvider(_Timed(None), log).generate(REQUEST)
    summary = log.summary()
    assert summary["load_ms"] is None
    assert summary["provider_total_ms"] is None
    assert summary["max_load_ms"] == 5


def test_empty_log() -> None:
    summary = CallLog().summary()
    assert summary["calls"] == 0
    assert summary["latency_ms"] is None
    assert summary["max_load_ms"] is None


def test_warm_up_records_cold_load_and_closes() -> None:
    seen: list[str] = []

    class _Provider(_Timed):
        closed = False

        def generate(self, request: LLMRequest) -> LLMResponse:
            seen.append(request.messages[0].content)
            return super().generate(request)

        def close(self) -> None:
            _Provider.closed = True

    record = warm_up(_Provider({"load": 3100, "total": 3500}), now_iso="2026-11-16T00:00:00")
    assert seen == [WARMUP_PROMPT]
    assert record == {
        "at": "2026-11-16T00:00:00",
        "status": "ok",
        "latency_ms": record["latency_ms"],
        "load_ms": 3100,
        "provider_total_ms": 3500,
        "client_overhead_ms": record["latency_ms"] - 3500,
        "error_code": None,
        # FAZ 7D-1: a provider without HTTP observation -> physical requests unknown
        "http_requests": None,
        "http_attempts": None,
    }
    assert _Provider.closed


def test_warm_up_failure_is_recorded_not_raised() -> None:
    record = warm_up(_Failing(LLMTimeoutError("slow")), now_iso="t")
    assert record["status"] == "failed"
    assert record["error_code"] == "llm_timeout"
    assert record["load_ms"] is None
