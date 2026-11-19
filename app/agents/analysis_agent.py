"""Single-agent failure analysis: render prompt -> call provider -> validate -> ground.

Untrusted data (log excerpt, source snippets) is placed between boundary markers whose id is
derived from a hash of the data itself: identical inputs give byte-identical prompts (needed
for reproducible model comparisons), while the data cannot contain its own boundary id.
Marker-like sequences inside the data are neutralised as well.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field

from app.agents.output_models import (
    ValidatedAnalysis,
    analysis_json_schema,
    ground_analysis,
    ground_analysis_v2,
    parse_model_output,
    parse_model_output_v2,
)
from app.agents.prompts import PromptTemplates
from app.agents.structured import CallStats, call_structured
from app.domain.analysis import Classification, RepositoryContext
from app.llm.base import ChatMessage, LLMError, LLMProvider
from app.services.context_builder import estimate_tokens
from app.services.prompt_budget import PromptBudget, fit_analysis_context

# Prompt version -> validation policy. analysis-v1 keeps the original checks unchanged.
VALIDATION_POLICIES = {"analysis-v2": "analysis-validation-v2"}

logger = logging.getLogger(__name__)

__all__ = ["AgentOutcome", "AnalysisAgent", "CallStats", "RenderedPrompt", "neutralize_markers"]


def neutralize_markers(text: str) -> str:
    return text.replace("<<<", "<​<<").replace(">>>", ">>​>")


def _attr(value: str) -> str:
    return neutralize_markers(value).replace('"', "'").replace("\n", " ")[:300]


@dataclass(frozen=True, slots=True)
class RenderedPrompt:
    system: str
    user: str
    input_sha256: str
    boundary: str


@dataclass(slots=True)
class AgentOutcome:
    prompt: RenderedPrompt
    stats: CallStats
    estimated_input_tokens: int
    analysis: ValidatedAnalysis | None = None
    invalid_reason: str | None = None
    provider_error: LLMError | None = None
    json_attempts: int = 0
    raw_outputs: list[str] = field(default_factory=list)
    # prompt-budget-v1 (only with a budget): context actually rendered, fit report, tokens
    context: RepositoryContext | None = None
    prompt_fit: dict[str, object] | None = None
    prompt_tokens: list[int] = field(default_factory=list)


class AnalysisAgent:
    def __init__(
        self,
        provider: LLMProvider,
        prompts: PromptTemplates,
        *,
        allow_test_modification: bool = False,
        json_repair_attempts: int = 1,
        review_threshold: float = 0.5,
        budget: PromptBudget | None = None,
    ) -> None:
        self._provider = provider
        self._prompts = prompts
        self._allow_tests = allow_test_modification
        self._repair_attempts = json_repair_attempts
        self._review_threshold = review_threshold
        self._schema = analysis_json_schema()
        self._budget = budget
        self.validation_policy = VALIDATION_POLICIES.get(prompts.version, "analysis-validation-v1")

    # ------------------------------------------------------------------ prompt
    def render(self, classification: Classification, context: RepositoryContext) -> RenderedPrompt:
        log_excerpt = neutralize_markers(classification.log_excerpt or "(no log excerpt)")
        material = json.dumps(
            {
                "version": self._prompts.version,
                "log": log_excerpt,
                "snippets": [s.model_dump() for s in context.snippets],
                "category": classification.category.value,
            },
            sort_keys=True,
        )
        boundary = hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]

        blocks: list[str] = []
        for snippet in context.snippets:
            blocks.append(
                f'<<<BEGIN_UNTRUSTED_FILE id={boundary} path="{_attr(snippet.path)}" '
                f'lines={snippet.start_line}-{snippet.end_line} reason="{_attr(snippet.reason)}"'
                f"{' truncated=true' if snippet.truncated else ''}>>>\n"
                f"{neutralize_markers(snippet.content)}\n"
                f"<<<END_UNTRUSTED_FILE id={boundary}>>>"
            )
        allowed = self.allowed_files(classification, context)
        system = self._prompts.system.substitute(
            output_schema=json.dumps(self._schema, indent=2, sort_keys=True),
            allow_test_modification="yes" if self._allow_tests else "no",
        )
        user = self._prompts.user.substitute(
            classifier_category=classification.category.value,
            classifier_reason=_attr(classification.reason),
            allowed_files="\n".join(f"- {p}" for p in sorted(allowed)) or "(none)",
            boundary=boundary,
            log_excerpt=log_excerpt,
            context_blocks="\n\n".join(blocks) or "(no repository files could be provided)",
        )
        digest = hashlib.sha256((system + "\0" + user).encode("utf-8")).hexdigest()
        return RenderedPrompt(system=system, user=user, input_sha256=digest, boundary=boundary)

    @staticmethod
    def allowed_files(classification: Classification, context: RepositoryContext) -> set[str]:
        """Files grounded in evidence: provided context plus in-repo paths from the log."""
        allowed = set(context.files)
        for finding in classification.findings:
            if finding.file:
                allowed.add(finding.file)
            allowed.update(f.repo_path for f in finding.frames if f.repo_path)
        return allowed

    # ------------------------------------------------------------------ run
    @staticmethod
    def messages(prompt: RenderedPrompt) -> list[ChatMessage]:
        return [
            ChatMessage(role="system", content=prompt.system),
            ChatMessage(role="user", content=prompt.user),
        ]

    def analyze(self, classification: Classification, context: RepositoryContext) -> AgentOutcome:
        fit = None
        if self._budget is not None:
            context, fit = fit_analysis_context(
                classification,
                context,
                self._budget,
                lambda ctx: self.messages(self.render(classification, ctx)),
            )
        prompt = self.render(classification, context)
        outcome = AgentOutcome(
            prompt=prompt,
            stats=CallStats(),
            estimated_input_tokens=estimate_tokens(len(prompt.system) + len(prompt.user)),
        )
        if fit is not None:
            outcome.context = context
            outcome.prompt_fit = fit.to_dict()
            if not fit.ok:
                outcome.prompt_tokens = [fit.tokens_final]
                outcome.provider_error = fit.error()  # no model call
                return outcome
        allowed = self.allowed_files(classification, context)
        ranges: dict[str, list[tuple[int, int]]] = {}
        for snippet in context.snippets:
            ranges.setdefault(snippet.path, []).append((snippet.start_line, snippet.end_line))
        strict = self.validation_policy == "analysis-validation-v2"

        def parse(text: str) -> ValidatedAnalysis:
            if strict:
                return ground_analysis_v2(
                    parse_model_output_v2(text),
                    allowed_files=allowed,
                    classifier_category=classification.category,
                    review_threshold=self._review_threshold,
                    context_ranges=ranges,
                    allow_test_modification=self._allow_tests,
                )
            return ground_analysis(
                parse_model_output(text),
                allowed_files=allowed,
                classifier_category=classification.category,
                review_threshold=self._review_threshold,
            )

        result = call_structured(
            self._provider,
            [
                ChatMessage(role="system", content=prompt.system),
                ChatMessage(role="user", content=prompt.user),
            ],
            schema=self._schema,
            parse=parse,
            repair_template=self._prompts.repair,
            repair_attempts=self._repair_attempts,
            budget=self._budget,
        )
        outcome.prompt_tokens = result.prompt_tokens
        outcome.stats = result.stats
        outcome.analysis = result.value
        outcome.invalid_reason = result.invalid_reason
        outcome.provider_error = result.provider_error
        outcome.json_attempts = result.json_attempts
        outcome.raw_outputs = result.raw_outputs
        return outcome
