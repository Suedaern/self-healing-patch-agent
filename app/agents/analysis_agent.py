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
    OutputValidationError,
    ValidatedAnalysis,
    analysis_json_schema,
    ground_analysis,
    parse_model_output,
)
from app.agents.prompts import PromptTemplates
from app.domain.analysis import Classification, RepositoryContext
from app.llm.base import ChatMessage, LLMError, LLMProvider, LLMRequest, LLMResponse
from app.services.context_builder import estimate_tokens

logger = logging.getLogger(__name__)

_MAX_ASSISTANT_ECHO = 4000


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
class AgentOutcome:
    prompt: RenderedPrompt
    stats: CallStats
    estimated_input_tokens: int
    analysis: ValidatedAnalysis | None = None
    invalid_reason: str | None = None
    provider_error: LLMError | None = None
    json_attempts: int = 0
    raw_outputs: list[str] = field(default_factory=list)


class AnalysisAgent:
    def __init__(
        self,
        provider: LLMProvider,
        prompts: PromptTemplates,
        *,
        allow_test_modification: bool = False,
        json_repair_attempts: int = 1,
        review_threshold: float = 0.5,
    ) -> None:
        self._provider = provider
        self._prompts = prompts
        self._allow_tests = allow_test_modification
        self._repair_attempts = json_repair_attempts
        self._review_threshold = review_threshold
        self._schema = analysis_json_schema()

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
    def analyze(self, classification: Classification, context: RepositoryContext) -> AgentOutcome:
        prompt = self.render(classification, context)
        outcome = AgentOutcome(
            prompt=prompt,
            stats=CallStats(),
            estimated_input_tokens=estimate_tokens(len(prompt.system) + len(prompt.user)),
        )
        messages = [
            ChatMessage(role="system", content=prompt.system),
            ChatMessage(role="user", content=prompt.user),
        ]
        allowed = self.allowed_files(classification, context)

        for attempt in range(self._repair_attempts + 1):
            outcome.json_attempts = attempt + 1
            try:
                response = self._provider.generate(
                    LLMRequest(messages=messages, json_schema=self._schema)
                )
            except LLMError as exc:
                outcome.provider_error = exc
                return outcome
            outcome.stats.add(response)
            outcome.raw_outputs.append(response.text)
            try:
                parsed = parse_model_output(response.text)
                outcome.analysis = ground_analysis(
                    parsed,
                    allowed_files=allowed,
                    classifier_category=classification.category,
                    review_threshold=self._review_threshold,
                )
                outcome.invalid_reason = None
                return outcome
            except OutputValidationError as exc:
                outcome.invalid_reason = exc.reason
                logger.warning(
                    "llm output rejected",
                    extra={"reason": exc.reason, "attempt": attempt + 1},
                )
                messages = [
                    *messages,
                    ChatMessage(role="assistant", content=response.text[:_MAX_ASSISTANT_ECHO]),
                    ChatMessage(
                        role="user", content=self._prompts.repair.substitute(error=exc.reason)
                    ),
                ]
        return outcome
