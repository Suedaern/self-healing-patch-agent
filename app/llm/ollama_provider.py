"""Ollama adapter (``POST /api/chat``, non-streaming).

Works with any locally pulled model (e.g. ``qwen2.5-coder:7b``); nothing assumes a specific
model is installed. A missing model yields ``LLMModelNotFoundError`` with a pull hint.
Structured output: ``format`` receives the JSON schema (``json_schema``) or ``"json"``.
"""

from __future__ import annotations

from typing import Any

from app.llm.base import (
    LLMModelNotFoundError,
    LLMOutputTruncatedError,
    LLMRequest,
    LLMResponse,
    LLMResponseError,
)
from app.llm.http_provider import HttpProviderBase


class OllamaProvider(HttpProviderBase):
    provider_name = "ollama"

    def generate(self, request: LLMRequest) -> LLMResponse:
        cfg = self.config
        options: dict[str, Any] = {
            "temperature": cfg.temperature,
            "num_predict": cfg.max_output_tokens,
        }
        if cfg.seed is not None:
            options["seed"] = cfg.seed
        if cfg.num_ctx is not None:
            options["num_ctx"] = cfg.num_ctx
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [m.model_dump() for m in request.messages],
            "stream": False,
            "options": options,
        }
        if cfg.response_format == "json_schema" and request.json_schema is not None:
            payload["format"] = request.json_schema
        elif cfg.response_format != "none":
            payload["format"] = "json"

        try:
            data, latency_ms = self._post_json("/api/chat", payload)
        except LLMModelNotFoundError as exc:
            raise LLMModelNotFoundError(
                f"{exc.message}. Install it with: ollama pull {self.model}"
            ) from exc

        message = data.get("message") if isinstance(data, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise LLMResponseError("ollama response has no message.content")
        finish = data.get("done_reason")
        if finish == "length":
            raise LLMOutputTruncatedError(
                f"output hit num_predict={cfg.max_output_tokens}; increase LLM_MAX_OUTPUT_TOKENS"
            )
        input_tokens = data.get("prompt_eval_count")
        output_tokens = data.get("eval_count")
        has_counts = isinstance(input_tokens, int) and isinstance(output_tokens, int)
        return LLMResponse(
            text=content,
            provider=self.name,
            model=str(data.get("model") or self.model),
            latency_ms=latency_ms,
            input_tokens=input_tokens if isinstance(input_tokens, int) else None,
            output_tokens=output_tokens if isinstance(output_tokens, int) else None,
            token_source="provider" if has_counts else "unavailable",
            finish_reason=finish if isinstance(finish, str) else None,
            provider_timings_ms=ollama_timings_ms(data),
        )


_OLLAMA_DURATIONS = {
    "load": "load_duration",
    "prompt_eval": "prompt_eval_duration",
    "eval": "eval_duration",
    "total": "total_duration",
}


def ollama_timings_ms(data: object) -> dict[str, int] | None:
    """Ollama reports durations in nanoseconds; missing or non-integer fields are left out."""
    if not isinstance(data, dict):
        return None
    timings = {
        key: round(value / 1_000_000)
        for key, field_name in _OLLAMA_DURATIONS.items()
        if isinstance(value := data.get(field_name), int)
        and not isinstance(value, bool)
        and value >= 0
    }
    return timings or None
