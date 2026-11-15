"""Deterministic in-process provider for tests and dry runs (no network, no model).

Responses are scripted: a list consumed in order (``str`` = model text, ``Exception`` =
raised), or a callable computing the text from the request. Every request is recorded.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from app.llm.base import GenerationConfig, LLMRequest, LLMResponse

Script = Sequence[str | Exception] | Callable[[LLMRequest], str]


class MockLLMProvider:
    def __init__(
        self,
        script: Script,
        *,
        model: str = "mock-model",
        config: GenerationConfig | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        latency_ms: int = 5,
    ) -> None:
        self._script = script
        self._index = 0
        self._model = model
        self._config = config or GenerationConfig()
        self._input_tokens = input_tokens
        self._output_tokens = output_tokens
        self._latency_ms = latency_ms
        self.requests: list[LLMRequest] = []
        self.closed = False

    @property
    def name(self) -> str:
        return "mock"

    @property
    def model(self) -> str:
        return self._model

    @property
    def config(self) -> GenerationConfig:
        return self._config

    def generate(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        if callable(self._script):
            text = self._script(request)
        else:
            if self._index >= len(self._script):
                raise AssertionError("MockLLMProvider script exhausted")
            item = self._script[self._index]
            self._index += 1
            if isinstance(item, Exception):
                raise item
            text = item
        has_counts = self._input_tokens is not None and self._output_tokens is not None
        return LLMResponse(
            text=text,
            provider=self.name,
            model=self._model,
            latency_ms=self._latency_ms,
            input_tokens=self._input_tokens,
            output_tokens=self._output_tokens,
            token_source="provider" if has_counts else "unavailable",
            finish_reason="stop",
        )

    def close(self) -> None:
        self.closed = True
