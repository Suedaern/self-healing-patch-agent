"""Full-prompt token budget (``prompt-budget-v1``, FAZ 8C-1C).

The context budget of a context builder only covers repository snippets. What the model sees is
the whole rendered chat prompt: chat template and special tokens, system message (with the JSON
schema), task text, log excerpt, repository context and, for the patch step, the analysis
output and earlier-attempt feedback. With Ollama, ``num_ctx`` bounds prompt *plus* output, so the
prompt must leave room for ``num_predict`` output tokens:

    prompt tokens (exact, Qwen2 tokenizer, chat template included) <= num_ctx - reserve_output

Rules (deterministic, fail closed):

1. Count the exact tokens of the rendered request.
2. If it does not fit, remove the lowest-priority context and render again:
   - analysis: repository snippets from the end of the context (v3 orders them by priority);
   - patch: shrink the file view (fewer characters per file) step by step.
3. *Critical* context is never removed: analysis snippets that contain an error location from
   the CI log (finding ``file:line`` or a stack frame), and, for the patch step, those error
   locations inside editable files. If the prompt only fits without them, or does not fit at
   all, no model call is made and the reason ``prompt_budget_exceeded`` is recorded.
4. Every request, including JSON-repair turns, is checked again just before it is sent
   (``call_structured``); a repair turn may shorten the echoed previous answer to fit.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.domain.analysis import Classification, ContextSnippet, RepositoryContext
from app.llm.base import ChatMessage, LLMError
from app.services.token_counter import TokenCounter, chat_messages_text

PROMPT_BUDGET_VERSION = "prompt-budget-v1"

__all__ = [
    "PROMPT_BUDGET_VERSION",
    "PromptBudget",
    "PromptBudgetExceededError",
    "PromptFit",
    "critical_locations",
    "fit_analysis_context",
]


class PromptBudgetExceededError(LLMError):
    """The request does not fit the model's context window; it was not sent."""

    code = "prompt_budget_exceeded"


@dataclass(frozen=True, slots=True)
class PromptBudget:
    counter: TokenCounter  # exact tokenizer of the model family
    num_ctx: int = 8192
    reserve_output: int = 2048

    def __post_init__(self) -> None:
        if self.reserve_output < 0 or self.num_ctx <= self.reserve_output:
            raise ValueError("num_ctx must be larger than the output reserve")

    @property
    def limit(self) -> int:
        return self.num_ctx - self.reserve_output

    def count(self, messages: Sequence[ChatMessage]) -> int:
        return self.counter.count(chat_messages_text([(m.role, m.content) for m in messages]))

    def describe(self) -> dict[str, Any]:
        return {
            "version": PROMPT_BUDGET_VERSION,
            "num_ctx": self.num_ctx,
            "reserve_output": self.reserve_output,
            "limit": self.limit,
            "counter": self.counter.name,
        }


@dataclass(slots=True)
class PromptFit:
    """What the budget check did for one prompt (stored with the prompt artifact)."""

    stage: str
    limit: int
    tokens_initial: int = 0
    tokens_final: int = 0
    steps: int = 0
    removed: list[str] = field(default_factory=list)
    critical_locations: list[str] = field(default_factory=list)
    critical_kept: bool = True
    ok: bool = True
    reason: str | None = None

    @property
    def reduced(self) -> bool:
        return self.steps > 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": PROMPT_BUDGET_VERSION,
            "stage": self.stage,
            "limit": self.limit,
            "tokens_initial": self.tokens_initial,
            "tokens_final": self.tokens_final,
            "reduced": self.reduced,
            "steps": self.steps,
            "removed": self.removed[:100],
            "critical_locations": self.critical_locations[:50],
            "critical_kept": self.critical_kept,
            "ok": self.ok,
            "reason": self.reason,
        }

    def error(self) -> PromptBudgetExceededError:
        return PromptBudgetExceededError(self.reason or "prompt does not fit the budget")


def critical_locations(classification: Classification) -> list[tuple[str, int]]:
    """Error locations reported by the CI log: finding ``file:line`` and stack frames."""
    found: list[tuple[str, int]] = []
    for finding in classification.findings:
        if finding.file and finding.line:
            found.append((finding.file, finding.line))
        for frame in finding.frames:
            if frame.repo_path and frame.line:
                found.append((frame.repo_path, frame.line))
    return list(dict.fromkeys(found))


def _contains(snippet: ContextSnippet, location: tuple[str, int]) -> bool:
    path, line = location
    return snippet.path == path and snippet.start_line <= line <= snippet.end_line


def fit_analysis_context(
    classification: Classification,
    context: RepositoryContext,
    budget: PromptBudget,
    render: Callable[[RepositoryContext], Sequence[ChatMessage]],
) -> tuple[RepositoryContext, PromptFit]:
    """Drop non-critical snippets from the end until the rendered prompt fits."""
    locations = critical_locations(classification)
    present = [loc for loc in locations if any(_contains(s, loc) for s in context.snippets)]
    fit = PromptFit(
        stage="analysis",
        limit=budget.limit,
        critical_locations=[f"{p}:{n}" for p, n in present],
    )
    snippets = list(context.snippets)
    current = context
    tokens = budget.count(render(current))
    fit.tokens_initial = tokens
    while tokens > budget.limit:
        removable = [
            i for i, s in enumerate(snippets) if not any(_contains(s, loc) for loc in present)
        ]
        if not removable:
            fit.ok = False
            fit.reason = (
                f"prompt needs {tokens} tokens > limit {budget.limit} even with only the "
                "critical error context"
                if snippets
                else f"prompt needs {tokens} tokens > limit {budget.limit} without any context"
            )
            break
        victim = snippets.pop(removable[-1])
        fit.removed.append(f"{victim.path}:{victim.start_line}-{victim.end_line}")
        fit.steps += 1
        current = _with_snippets(context, snippets)
        tokens = budget.count(render(current))
    fit.tokens_final = tokens
    return current, fit


def _with_snippets(context: RepositoryContext, snippets: list[ContextSnippet]) -> RepositoryContext:
    chars = sum(len(s.content) for s in snippets)
    return context.model_copy(
        update={
            "snippets": snippets,
            "total_chars": chars,
            "estimated_tokens": -(-chars // 4),
        }
    )
