"""Shared structured-output loop: call the provider, parse/validate, ask for a repair once
(or ``attempts`` times) when the output is not acceptable, and aggregate call statistics.

Provider errors are returned, never raised, so callers can always record measurements.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from string import Template
from typing import Any, TypeVar

from app.agents.output_models import OutputValidationError
from app.llm.base import ChatMessage, LLMError, LLMProvider, LLMRequest, LLMResponse

logger = logging.getLogger(__name__)

T = TypeVar("T")
_MAX_ASSISTANT_ECHO = 4000


@dataclass(slots=True)
class CallStats:
    calls: int = 0
    latency_ms: int = 0
    input_tokens: int | None = 0
    output_tokens: int | None = 0
    token_source: str = "provider"

    def add(self, response: LLMResponse) -> None:
        self.calls += 1
        self.latency_ms += response.latency_ms
        if response.token_source != "provider" or self.token_source != "provider":
            # One call without provider counts makes the total unknown: never mix in guesses.
            self.input_tokens = None
            self.output_tokens = None
            self.token_source = "unavailable"
            return
        self.input_tokens = (self.input_tokens or 0) + (response.input_tokens or 0)
        self.output_tokens = (self.output_tokens or 0) + (response.output_tokens or 0)


@dataclass(slots=True)
class StructuredOutcome[T]:
    stats: CallStats = field(default_factory=CallStats)
    value: T | None = None
    invalid_reason: str | None = None
    provider_error: LLMError | None = None
    json_attempts: int = 0
    raw_outputs: list[str] = field(default_factory=list)


def call_structured[T](
    provider: LLMProvider,
    messages: Sequence[ChatMessage],
    *,
    schema: dict[str, Any],
    parse: Callable[[str], T],
    repair_template: Template,
    repair_attempts: int,
) -> StructuredOutcome[T]:
    outcome: StructuredOutcome[T] = StructuredOutcome()
    conversation = list(messages)
    for attempt in range(repair_attempts + 1):
        outcome.json_attempts = attempt + 1
        try:
            response = provider.generate(LLMRequest(messages=conversation, json_schema=schema))
        except LLMError as exc:
            outcome.provider_error = exc
            return outcome
        outcome.stats.add(response)
        outcome.raw_outputs.append(response.text)
        try:
            outcome.value = parse(response.text)
            outcome.invalid_reason = None
            return outcome
        except OutputValidationError as exc:
            outcome.invalid_reason = exc.reason
            logger.warning(
                "llm output rejected", extra={"reason": exc.reason, "attempt": attempt + 1}
            )
            conversation = [
                *conversation,
                ChatMessage(role="assistant", content=response.text[:_MAX_ASSISTANT_ECHO]),
                ChatMessage(role="user", content=repair_template.substitute(error=exc.reason)),
            ]
    return outcome
