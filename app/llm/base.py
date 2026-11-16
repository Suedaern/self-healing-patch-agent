"""Provider-independent LLM interface, request/response models and error types."""

from __future__ import annotations

from typing import Any, ClassVar, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

TokenSource = Literal["provider", "unavailable"]


class ChatMessage(BaseModel):
    model_config = ConfigDict(frozen=True)

    role: Literal["system", "user", "assistant"]
    content: str


class GenerationConfig(BaseModel):
    """Generation parameters; recorded verbatim with every analysis for reproducibility."""

    model_config = ConfigDict(frozen=True)

    temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    max_output_tokens: int = Field(default=4096, ge=1)
    seed: int | None = None
    timeout_seconds: float = Field(default=120.0, gt=0)
    response_format: Literal["json_schema", "json_object", "none"] = "json_schema"
    num_ctx: int | None = Field(default=None, description="Ollama context window, if set")


class LLMRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    messages: list[ChatMessage]
    json_schema: dict[str, Any] | None = None


class LLMResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    text: str
    provider: str
    model: str
    latency_ms: int
    input_tokens: int | None = None
    output_tokens: int | None = None
    token_source: TokenSource = "unavailable"
    finish_reason: str | None = None
    # Provider-reported phase durations in ms (Ollama: load, prompt_eval, eval, total); only the
    # keys the provider actually reported are present. ``None``: provider reports no timings.
    provider_timings_ms: dict[str, int] | None = None


class LLMError(Exception):
    code: ClassVar[str] = "llm_error"
    retryable: ClassVar[bool] = False

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class LLMConfigurationError(LLMError):
    code = "llm_not_configured"


class LLMAuthError(LLMError):
    code = "llm_unauthorized"


class LLMModelNotFoundError(LLMError):
    code = "llm_model_not_found"


class LLMTimeoutError(LLMError):
    code = "llm_timeout"


class LLMConnectionError(LLMError):
    code = "llm_connection_error"
    retryable = True


class LLMRateLimitError(LLMError):
    code = "llm_rate_limited"
    retryable = True


class LLMServerError(LLMError):
    code = "llm_server_error"
    retryable = True


class LLMResponseError(LLMError):
    """The provider answered, but not in the documented shape."""

    code = "llm_invalid_provider_response"


class LLMOutputTruncatedError(LLMError):
    code = "llm_output_truncated"


class LLMProvider(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def model(self) -> str: ...

    @property
    def config(self) -> GenerationConfig: ...

    def generate(self, request: LLMRequest) -> LLMResponse: ...

    def close(self) -> None: ...
