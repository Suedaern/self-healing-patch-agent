"""Shared structured-output loop: call the provider, parse/validate, ask for a repair once
(or ``attempts`` times) when the output is not acceptable, and aggregate call statistics.

Provider errors are returned, never raised, so callers can always record measurements.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from string import Template
from typing import TYPE_CHECKING, Any, TypeVar

from app.agents.output_models import OutputValidationError
from app.llm.base import ChatMessage, LLMError, LLMProvider, LLMRequest, LLMResponse

if TYPE_CHECKING:
    from app.services.prompt_budget import PromptBudget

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
    # prompt-budget-v1: exact prompt tokens of every request that was sent (or refused)
    prompt_tokens: list[int] = field(default_factory=list)


def call_structured[T](
    provider: LLMProvider,
    messages: Sequence[ChatMessage],
    *,
    schema: dict[str, Any],
    parse: Callable[[str], T],
    repair_template: Template,
    repair_attempts: int,
    budget: PromptBudget | None = None,
) -> StructuredOutcome[T]:
    outcome: StructuredOutcome[T] = StructuredOutcome()
    conversation = list(messages)
    for attempt in range(repair_attempts + 1):
        outcome.json_attempts = attempt + 1
        if budget is not None:
            conversation, refused = _fit_request(conversation, budget, outcome, attempt)
            if refused is not None:
                outcome.provider_error = refused
                return outcome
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


def _fit_request(
    conversation: list[ChatMessage],
    budget: PromptBudget,
    outcome: StructuredOutcome[Any],
    attempt: int,
) -> tuple[list[ChatMessage], LLMError | None]:
    """Check a request against the prompt budget just before it is sent. A JSON-repair turn
    may shorten the echoed previous answer (never the original prompt); otherwise refuse."""
    from app.services.prompt_budget import PromptBudgetExceededError

    tokens = budget.count(conversation)
    if tokens <= budget.limit:
        outcome.prompt_tokens.append(tokens)
        return conversation, None
    if attempt > 0 and len(conversation) >= 3 and conversation[-2].role == "assistant":
        echo = conversation[-2].content
        low, high, best = 0, len(echo), -1
        while low <= high:  # longest echo prefix that fits
            middle = (low + high) // 2
            trial = [
                *conversation[:-2],
                conversation[-2].model_copy(update={"content": echo[:middle]}),
                conversation[-1],
            ]
            if budget.count(trial) <= budget.limit:
                best, low = middle, middle + 1
            else:
                high = middle - 1
        if best >= 0:
            fitted = [
                *conversation[:-2],
                conversation[-2].model_copy(update={"content": echo[:best]}),
                conversation[-1],
            ]
            outcome.prompt_tokens.append(budget.count(fitted))
            return fitted, None
    outcome.prompt_tokens.append(tokens)
    kind = "json repair request" if attempt else "request"
    return conversation, PromptBudgetExceededError(
        f"{kind} needs {tokens} prompt tokens > limit {budget.limit} "
        f"(num_ctx {budget.num_ctx} - output reserve {budget.reserve_output}); not sent"
    )
