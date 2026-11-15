"""Select and configure the LLM provider from settings (the model-switching mechanism)."""

from __future__ import annotations

from collections.abc import Callable

import httpx

from app.core.config import Settings
from app.domain.enums import LLMProviderType
from app.llm.base import GenerationConfig, LLMConfigurationError, LLMProvider
from app.llm.ollama_provider import OllamaProvider
from app.llm.openai_compatible_provider import OpenAICompatibleProvider

LLMProviderFactory = Callable[[], LLMProvider]


def generation_config_from(settings: Settings) -> GenerationConfig:
    return GenerationConfig(
        temperature=settings.llm_temperature,
        max_output_tokens=settings.llm_max_output_tokens,
        seed=settings.llm_seed,
        timeout_seconds=float(settings.llm_timeout_seconds),
        response_format=settings.llm_response_format,
        num_ctx=settings.llm_num_ctx,
    )


def build_llm_provider(
    settings: Settings, *, transport: httpx.BaseTransport | None = None
) -> LLMProvider:
    model = settings.llm_model.strip()
    if not model:
        raise LLMConfigurationError("LLM_MODEL is not configured")
    config = generation_config_from(settings)
    if settings.llm_provider is LLMProviderType.OLLAMA:
        if not settings.ollama_base_url:
            raise LLMConfigurationError("OLLAMA_BASE_URL is not configured")
        return OllamaProvider(
            base_url=settings.ollama_base_url,
            model=model,
            config=config,
            max_retries=settings.llm_max_retries,
            transport=transport,
        )
    if settings.llm_provider is LLMProviderType.OPENAI_COMPATIBLE:
        if not settings.llm_api_base_url:
            raise LLMConfigurationError("LLM_API_BASE_URL is not configured")
        key = settings.llm_api_key.get_secret_value() if settings.llm_api_key else ""
        return OpenAICompatibleProvider(
            base_url=settings.llm_api_base_url,
            model=model,
            config=config,
            headers={"Authorization": f"Bearer {key}"} if key else None,
            max_retries=settings.llm_max_retries,
            transport=transport,
        )
    raise LLMConfigurationError(
        f"unsupported LLM provider: {settings.llm_provider}"
    )  # pragma: no cover
