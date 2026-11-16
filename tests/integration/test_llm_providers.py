from __future__ import annotations

import json
import re
from collections.abc import Iterator

import httpx
import pytest
import respx
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.llm.base import (
    ChatMessage,
    GenerationConfig,
    LLMAuthError,
    LLMConfigurationError,
    LLMConnectionError,
    LLMModelNotFoundError,
    LLMOutputTruncatedError,
    LLMRateLimitError,
    LLMRequest,
    LLMResponseError,
    LLMServerError,
    LLMTimeoutError,
)
from app.llm.factory import build_llm_provider, generation_config_from
from app.llm.ollama_provider import OllamaProvider
from app.llm.openai_compatible_provider import OpenAICompatibleProvider

OLLAMA = "http://ollama.test:11434"
OPENAI = "https://llm.example.test/v1"
API_KEY = "sk-" + "k" * 40
REQUEST = LLMRequest(
    messages=[ChatMessage(role="system", content="sys"), ChatMessage(role="user", content="hi")],
    json_schema={"type": "object"},
)


@pytest.fixture
def mock() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as router:
        yield router


def _ollama(**config: object) -> OllamaProvider:
    return OllamaProvider(
        base_url=OLLAMA,
        model="qwen2.5-coder:7b",
        config=GenerationConfig(**config),  # type: ignore[arg-type]
        max_retries=1,
        sleep=lambda _s: None,
    )


def _openai(key: str | None = API_KEY, **config: object) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(
        base_url=OPENAI,
        model="gpt-test",
        config=GenerationConfig(**config),  # type: ignore[arg-type]
        headers={"Authorization": f"Bearer {key}"} if key else None,
        max_retries=1,
        sleep=lambda _s: None,
    )


def _ollama_ok(**extra: object) -> dict[str, object]:
    return {
        "model": "qwen2.5-coder:7b",
        "message": {"role": "assistant", "content": '{"ok": true}'},
        "done": True,
        "done_reason": "stop",
        "prompt_eval_count": 812,
        "eval_count": 97,
        **extra,
    }


def _openai_ok(**extra: object) -> dict[str, object]:
    return {
        "model": "gpt-test-2026",
        "choices": [
            {"message": {"role": "assistant", "content": '{"ok": true}'}, "finish_reason": "stop"}
        ],
        "usage": {"prompt_tokens": 500, "completion_tokens": 40},
        **extra,
    }


# ------------------------------------------------------------------ Ollama
def test_ollama_request_and_response(mock: respx.MockRouter) -> None:
    route = mock.post(f"{OLLAMA}/api/chat").respond(200, json=_ollama_ok())
    provider = _ollama(temperature=0.0, max_output_tokens=1024, seed=7, num_ctx=8192)
    response = provider.generate(REQUEST)
    body = json.loads(route.calls.last.request.content)
    assert body["model"] == "qwen2.5-coder:7b"
    assert body["stream"] is False
    assert body["format"] == {"type": "object"}
    assert body["options"] == {"temperature": 0.0, "num_predict": 1024, "seed": 7, "num_ctx": 8192}
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert response.text == '{"ok": true}'
    assert (response.input_tokens, response.output_tokens) == (812, 97)
    assert response.token_source == "provider"
    assert response.provider == "ollama"
    assert response.latency_ms >= 0


def test_ollama_phase_timings(mock: respx.MockRouter) -> None:
    timed = _ollama_ok(load_duration=1_500_000_000, total_duration=2_000_000_000)
    mock.post(f"{OLLAMA}/api/chat").respond(200, json=timed)
    response = _ollama().generate(REQUEST)
    assert response.provider_timings_ms == {"load": 1500, "total": 2000}
    mock.post(f"{OLLAMA}/api/chat").respond(200, json=_ollama_ok())
    assert _ollama().generate(REQUEST).provider_timings_ms is None  # not reported: not invented


def test_ollama_json_object_mode_and_no_format(mock: respx.MockRouter) -> None:
    route = mock.post(f"{OLLAMA}/api/chat").respond(200, json=_ollama_ok())
    _ollama(response_format="json_object").generate(REQUEST)
    assert json.loads(route.calls.last.request.content)["format"] == "json"
    _ollama(response_format="none").generate(REQUEST)
    assert "format" not in json.loads(route.calls.last.request.content)


def test_ollama_missing_token_counts_marked_unavailable(mock: respx.MockRouter) -> None:
    data = _ollama_ok()
    del data["prompt_eval_count"]
    mock.post(f"{OLLAMA}/api/chat").respond(200, json=data)
    response = _ollama().generate(REQUEST)
    assert response.input_tokens is None
    assert response.output_tokens == 97
    assert response.token_source == "unavailable"


def test_ollama_model_not_installed(mock: respx.MockRouter) -> None:
    mock.post(f"{OLLAMA}/api/chat").respond(
        404, json={"error": 'model "qwen2.5-coder:7b" not found, try pulling it first'}
    )
    with pytest.raises(LLMModelNotFoundError, match=re.escape("ollama pull qwen2.5-coder:7b")):
        _ollama().generate(REQUEST)


def test_ollama_truncated_output(mock: respx.MockRouter) -> None:
    mock.post(f"{OLLAMA}/api/chat").respond(200, json=_ollama_ok(done_reason="length"))
    with pytest.raises(LLMOutputTruncatedError):
        _ollama().generate(REQUEST)


@pytest.mark.parametrize("body", [{"done": True}, {"message": {"content": 5}}, [1]])
def test_ollama_malformed_response(mock: respx.MockRouter, body: object) -> None:
    mock.post(f"{OLLAMA}/api/chat").respond(200, json=body)
    with pytest.raises(LLMResponseError):
        _ollama().generate(REQUEST)


def test_ollama_non_json_body(mock: respx.MockRouter) -> None:
    mock.post(f"{OLLAMA}/api/chat").respond(200, text="<html>")
    with pytest.raises(LLMResponseError):
        _ollama().generate(REQUEST)


# ------------------------------------------------------------------ transport errors (shared)
def test_timeout_not_retried(mock: respx.MockRouter) -> None:
    route = mock.post(f"{OLLAMA}/api/chat").mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(LLMTimeoutError):
        _ollama(timeout_seconds=5).generate(REQUEST)
    assert route.call_count == 1


def test_connection_error_retried_then_raised(mock: respx.MockRouter) -> None:
    route = mock.post(f"{OLLAMA}/api/chat").mock(side_effect=httpx.ConnectError("refused"))
    with pytest.raises(LLMConnectionError):
        _ollama().generate(REQUEST)
    assert route.call_count == 2


def test_server_error_retried_then_success(mock: respx.MockRouter) -> None:
    mock.post(f"{OLLAMA}/api/chat").mock(
        side_effect=[
            httpx.Response(503, json={"error": "loading"}),
            httpx.Response(200, json=_ollama_ok()),
        ]
    )
    assert _ollama().generate(REQUEST).text


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, LLMAuthError),
        (403, LLMAuthError),
        (429, LLMRateLimitError),
        (500, LLMServerError),
        (400, LLMResponseError),
    ],
)
def test_status_mapping(mock: respx.MockRouter, status: int, error: type[Exception]) -> None:
    mock.post(f"{OPENAI}/chat/completions").respond(status, json={"error": {"message": "nope"}})
    with pytest.raises(error):
        _openai().generate(REQUEST)


def test_error_detail_redacted(mock: respx.MockRouter) -> None:
    mock.post(f"{OPENAI}/chat/completions").respond(
        401, json={"error": {"message": f"bad key {API_KEY}"}}
    )
    with pytest.raises(LLMAuthError) as excinfo:
        _openai().generate(REQUEST)
    assert API_KEY not in str(excinfo.value)


# ------------------------------------------------------------------ OpenAI-compatible
def test_openai_request_and_response(mock: respx.MockRouter) -> None:
    route = mock.post(f"{OPENAI}/chat/completions").respond(200, json=_openai_ok())
    response = _openai(temperature=0.2, max_output_tokens=512, seed=3).generate(REQUEST)
    request = route.calls.last.request
    body = json.loads(request.content)
    assert request.headers["Authorization"] == f"Bearer {API_KEY}"
    assert body["model"] == "gpt-test"
    assert body["max_tokens"] == 512
    assert body["seed"] == 3
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["schema"] == {"type": "object"}
    assert response.model == "gpt-test-2026"
    assert (response.input_tokens, response.output_tokens) == (500, 40)


def test_openai_without_key_sends_no_auth_header(mock: respx.MockRouter) -> None:
    route = mock.post(f"{OPENAI}/chat/completions").respond(200, json=_openai_ok())
    _openai(key=None, response_format="json_object").generate(REQUEST)
    request = route.calls.last.request
    assert "Authorization" not in request.headers
    assert json.loads(request.content)["response_format"] == {"type": "json_object"}


def test_openai_missing_usage(mock: respx.MockRouter) -> None:
    data = _openai_ok()
    del data["usage"]
    mock.post(f"{OPENAI}/chat/completions").respond(200, json=data)
    response = _openai().generate(REQUEST)
    assert response.token_source == "unavailable"
    assert response.input_tokens is None


def test_openai_truncated(mock: respx.MockRouter) -> None:
    data = _openai_ok()
    data["choices"][0]["finish_reason"] = "length"  # type: ignore[index]
    mock.post(f"{OPENAI}/chat/completions").respond(200, json=data)
    with pytest.raises(LLMOutputTruncatedError):
        _openai().generate(REQUEST)


@pytest.mark.parametrize(
    "body", [{"choices": []}, {"choices": [{"message": {}}]}, {"choices": ["x"]}]
)
def test_openai_malformed(mock: respx.MockRouter, body: object) -> None:
    mock.post(f"{OPENAI}/chat/completions").respond(200, json=body)
    with pytest.raises(LLMResponseError):
        _openai().generate(REQUEST)


def test_openai_model_not_found(mock: respx.MockRouter) -> None:
    mock.post(f"{OPENAI}/chat/completions").respond(
        404, json={"error": {"message": "The model does not exist"}}
    )
    with pytest.raises(LLMModelNotFoundError):
        _openai().generate(REQUEST)


# ------------------------------------------------------------------ factory / settings
def _settings(**kwargs: object) -> Settings:
    return Settings(_env_file=None, **kwargs)  # type: ignore[arg-type]


def test_factory_builds_ollama_from_settings() -> None:
    settings = _settings(
        llm_model="qwen2.5-coder:7b", llm_temperature=0.0, llm_seed=42, llm_num_ctx=8192
    )
    provider = build_llm_provider(settings)
    assert isinstance(provider, OllamaProvider)
    assert provider.model == "qwen2.5-coder:7b"
    assert provider.config == generation_config_from(settings)
    assert provider.config.seed == 42
    provider.close()


def test_factory_builds_openai_compatible() -> None:
    settings = _settings(
        llm_provider="openai_compatible",
        llm_api_base_url=OPENAI,
        llm_model="gpt-test",
        llm_api_key=SecretStr(API_KEY),
        llm_response_format="json_object",
    )
    provider = build_llm_provider(settings)
    assert isinstance(provider, OpenAICompatibleProvider)
    assert provider.config.response_format == "json_object"
    provider.close()


def test_factory_requires_model() -> None:
    with pytest.raises(LLMConfigurationError, match="LLM_MODEL"):
        build_llm_provider(_settings(llm_model="  "))


def test_factory_requires_ollama_url() -> None:
    with pytest.raises(LLMConfigurationError, match="OLLAMA_BASE_URL"):
        build_llm_provider(_settings(llm_model="m", ollama_base_url=""))


@pytest.mark.parametrize(
    "kwargs",
    [
        {"llm_provider": "anthropic_magic"},
        {"llm_provider": "openai_compatible"},  # missing base url
        {"llm_response_format": "xml"},
        {"llm_temperature": 3.0},
        {"llm_num_ctx": 10},
        {"prompt_version": "../../etc"},
        {"analysis_review_confidence_threshold": 2},
    ],
)
def test_unsupported_llm_settings_rejected(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _settings(**kwargs)
