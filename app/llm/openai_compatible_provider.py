"""OpenAI-compatible Chat Completions adapter (``POST {base}/chat/completions``).

Covers hosted APIs and self-hosted servers exposing the same schema (vLLM, LM Studio,
llama.cpp server, Ollama's ``/v1`` endpoint, ...). The API key is sent only if configured.
"""

from __future__ import annotations

from typing import Any

from app.llm.base import LLMOutputTruncatedError, LLMRequest, LLMResponse, LLMResponseError
from app.llm.http_provider import HttpProviderBase


class OpenAICompatibleProvider(HttpProviderBase):
    provider_name = "openai_compatible"

    def generate(self, request: LLMRequest) -> LLMResponse:
        cfg = self.config
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [m.model_dump() for m in request.messages],
            "temperature": cfg.temperature,
            "max_tokens": cfg.max_output_tokens,
        }
        if cfg.seed is not None:
            payload["seed"] = cfg.seed
        if cfg.response_format == "json_schema" and request.json_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "analysis", "schema": request.json_schema},
            }
        elif cfg.response_format != "none":
            payload["response_format"] = {"type": "json_object"}

        data, latency_ms = self._post_json("/chat/completions", payload)
        choices = data.get("choices") if isinstance(data, dict) else None
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise LLMResponseError("response has no choices")
        message = choices[0].get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise LLMResponseError("response has no choices[0].message.content")
        finish = choices[0].get("finish_reason")
        if finish == "length":
            raise LLMOutputTruncatedError(
                f"output hit max_tokens={cfg.max_output_tokens}; increase LLM_MAX_OUTPUT_TOKENS"
            )
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        prompt_tokens = usage.get("prompt_tokens")
        completion_tokens = usage.get("completion_tokens")
        has_counts = isinstance(prompt_tokens, int) and isinstance(completion_tokens, int)
        return LLMResponse(
            text=content,
            provider=self.name,
            model=str(data.get("model") or self.model),
            latency_ms=latency_ms,
            input_tokens=prompt_tokens if isinstance(prompt_tokens, int) else None,
            output_tokens=completion_tokens if isinstance(completion_tokens, int) else None,
            token_source="provider" if has_counts else "unavailable",
            finish_reason=finish if isinstance(finish, str) else None,
        )
