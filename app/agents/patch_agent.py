"""Patch generation agent (separate from the analysis agent).

Input: the validated analysis plus the *verified base content* of the files the policy allows
to change (read from the isolated workspace at the target commit). Output: a schema-valid
``BlockReplacementOutput`` or ``UnifiedDiffOutput``; nothing here applies or trusts it.

Only files whose content is actually shown to the model become editable. If the prompt budget
does not allow a full file, an excerpt around the relevant lines is shown instead (block
replacements must still match the *whole* file exactly once; diff hunks must still match at
their line numbers).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace

from app.agents.analysis_agent import RenderedPrompt, neutralize_markers
from app.agents.output_models import (
    OutputValidationError,
    ValidatedAnalysis,
    extract_json_object,
    inline_schema,
    validate_json_model,
)
from app.agents.prompts import PromptTemplates
from app.agents.structured import CallStats, call_structured
from app.domain.enums import PatchFormat
from app.llm.base import ChatMessage, LLMError, LLMProvider
from app.services.context_builder import estimate_tokens
from app.services.patching.marker_escape import MARKER_ESCAPES, escape_v2
from app.services.patching.models import OUTPUT_MODELS, PatchOutput
from app.services.patching.validator import PatchPolicy
from app.services.prompt_budget import PromptBudget, PromptFit

_EXCERPT_MARGIN = 20
# prompt-budget-v1: file-view sizes tried (share of max_context_chars) when a prompt is too long
_BUDGET_STEPS = (1.0, 0.8, 0.6, 0.45, 0.3, 0.2, 0.12)


@dataclass(frozen=True, slots=True)
class PatchInput:
    analysis: ValidatedAnalysis
    files: Mapping[str, str]  # editable path -> verified base content (priority order)
    focus: Mapping[str, Sequence[tuple[int, int]]]  # path -> relevant 1-based line ranges
    base_commit: str
    feedback: str | None = None  # rendered history of earlier attempts (repair loop)
    attempt_number: int = 1
    max_attempts: int = 1
    # Pre-rendered neutral notice (retry_no_feedback); trusted system text, never test output.
    # Mutually exclusive with ``feedback``.
    retry_notice: str | None = None
    # prompt-budget-v1: error locations (path, line) from the CI log that must stay visible
    critical: Sequence[tuple[str, int]] = ()


@dataclass(slots=True)
class PatchAgentOutcome:
    prompt: RenderedPrompt
    shown_files: list[str]
    estimated_input_tokens: int
    stats: CallStats = field(default_factory=CallStats)
    output: PatchOutput | None = None
    invalid_reason: str | None = None
    provider_error: LLMError | None = None
    json_attempts: int = 0
    raw_outputs: list[str] = field(default_factory=list)
    # line ranges of every shown file ((1, n) for a complete file)
    shown_ranges: dict[str, list[tuple[int, int]]] = field(default_factory=dict)
    prompt_fit: dict[str, object] | None = None
    prompt_tokens: list[int] = field(default_factory=list)


def _merge(ranges: Sequence[tuple[int, int]], total: int) -> list[tuple[int, int]]:
    expanded = sorted(
        (max(1, a - _EXCERPT_MARGIN), min(total, b + _EXCERPT_MARGIN)) for a, b in ranges
    )
    merged: list[tuple[int, int]] = []
    for start, end in expanded:
        if merged and start <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


class PatchGenerationAgent:
    def __init__(
        self,
        provider: LLMProvider,
        prompts: PromptTemplates,
        *,
        patch_format: PatchFormat,
        policy: PatchPolicy,
        json_repair_attempts: int = 1,
        max_context_chars: int = 30_000,
        budget: PromptBudget | None = None,
        marker_escape: str = "zwsp-v1",
    ) -> None:
        if marker_escape not in MARKER_ESCAPES:
            raise ValueError(f"unknown marker escape {marker_escape!r}")
        # zwsp-v1: neutralize_markers (unchanged); reversible-v2: escape_v2 (FAZ 8C-2D-1)
        self._escape_body = escape_v2 if marker_escape == "reversible-v2" else neutralize_markers
        self._provider = provider
        self._prompts = prompts
        self._format = patch_format
        self._policy = policy
        self._repair_attempts = json_repair_attempts
        self._max_chars = max_context_chars
        self._budget = budget
        self._model = OUTPUT_MODELS[patch_format]
        self.schema = inline_schema(self._model)

    # ------------------------------------------------------------------ rendering
    def _view(self, lines: list[str], start: int, end: int) -> str:
        chunk = lines[start - 1 : end]
        if self._format is PatchFormat.UNIFIED_DIFF:
            return "\n".join(f"{start + i:>5}| {line}" for i, line in enumerate(chunk))
        return "\n".join(chunk)

    def _file_blocks(self, inp: PatchInput, boundary: str) -> tuple[list[str], list[str]]:
        blocks, shown, _ranges = self._file_view(inp, boundary, self._max_chars)
        return blocks, shown

    def _file_view(
        self, inp: PatchInput, boundary: str, max_chars: int
    ) -> tuple[list[str], list[str], dict[str, list[tuple[int, int]]]]:
        blocks: list[str] = []
        shown: list[str] = []
        shown_ranges: dict[str, list[tuple[int, int]]] = {}
        remaining = max_chars
        for path, text in inp.files.items():
            lines = text.splitlines()
            total = len(lines)
            ranges = [(1, total)] if total else []
            body = self._view(lines, 1, total) if total else ""
            label = f"lines=1-{total} complete=true"
            if len(body) > remaining:
                focus = _merge(inp.focus.get(path, []), total) or [(1, min(total, 80))]
                ranges = focus
                body = "\n...\n".join(self._view(lines, a, b) for a, b in focus)
                label = "excerpt=" + ",".join(f"{a}-{b}" for a, b in focus) + " complete=false"
                if len(body) > remaining:
                    continue  # not shown -> not editable
            if not ranges:
                continue
            remaining -= len(body)
            shown.append(path)
            shown_ranges[path] = list(ranges)
            safe_path = neutralize_markers(path)
            blocks.append(
                f'<<<BEGIN_UNTRUSTED_FILE id={boundary} path="{safe_path}" {label}>>>\n'
                f"{self._escape_body(body)}\n"
                f"<<<END_UNTRUSTED_FILE id={boundary}>>>"
            )
        return blocks, shown, shown_ranges

    @property
    def supports_feedback(self) -> bool:
        return (
            "feedback" in self._prompts.extras
            and "$feedback_section" in self._prompts.user.template
        )

    def _feedback_section(self, inp: PatchInput, boundary: str) -> str:
        if inp.feedback and inp.retry_notice:
            raise ValueError("feedback and retry_notice are mutually exclusive")
        if inp.retry_notice:
            return inp.retry_notice
        if not inp.feedback:
            return ""
        if not self.supports_feedback:
            raise ValueError(
                f"prompt version {self._prompts.version!r} has no feedback template; "
                "use a version with feedback.md (e.g. patch-v2)"
            )
        return self._prompts.named("feedback").substitute(
            attempt_number=inp.attempt_number,
            max_attempts=inp.max_attempts,
            remaining=max(0, inp.max_attempts - inp.attempt_number),
            boundary=boundary,
            feedback=neutralize_markers(inp.feedback),
        )

    def render(self, inp: PatchInput) -> tuple[RenderedPrompt, list[str]]:
        prompt, shown, _ranges = self.render_view(inp, self._max_chars)
        return prompt, shown

    def render_view(
        self, inp: PatchInput, max_chars: int
    ) -> tuple[RenderedPrompt, list[str], dict[str, list[tuple[int, int]]]]:
        result = inp.analysis.result
        analysis_text = json.dumps(
            {
                "error_category": inp.analysis.final_category.value,
                "root_cause": result.root_cause,
                "explanation": result.explanation,
                "proposed_fix": result.proposed_fix,
                "affected_files": result.affected_files,
                "evidence": result.evidence[:10],
            },
            indent=2,
            ensure_ascii=False,
        )
        material = json.dumps(
            {
                "version": self._prompts.version,
                "format": self._format.value,
                "analysis": analysis_text,
                "files": dict(inp.files),
                "base": inp.base_commit,
                "feedback": inp.feedback,
            },
            sort_keys=True,
        )
        boundary = hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]
        blocks, shown, shown_ranges = self._file_view(inp, boundary, max_chars)
        system = self._prompts.system.substitute(
            allow_test_modification="yes" if self._policy.allow_test_modification else "no",
            max_files=self._policy.max_files,
            max_changed_lines=self._policy.max_changed_lines,
            format_instructions=self._prompts.named(f"format_{self._format.value}").template,
            output_schema=json.dumps(self.schema, indent=2, sort_keys=True),
        )
        user = self._prompts.user.substitute(
            error_category=inp.analysis.final_category.value,
            boundary=boundary,
            analysis=neutralize_markers(analysis_text),
            editable_files="\n".join(f"- {p}" for p in shown) or "(none)",
            base_commit=inp.base_commit,
            file_blocks="\n\n".join(blocks) or "(no files could be provided)",
            feedback_section=self._feedback_section(inp, boundary),
        )
        digest = hashlib.sha256((system + "\0" + user).encode("utf-8")).hexdigest()
        prompt = RenderedPrompt(system=system, user=user, input_sha256=digest, boundary=boundary)
        return prompt, shown, shown_ranges

    # ------------------------------------------------------------------ generation
    def _parse(self, text: str) -> PatchOutput:
        data = extract_json_object(text)
        if data.get("patch_format") != self._format.value:
            raise OutputValidationError(
                f"patch_format must be {self._format.value!r}, got {data.get('patch_format')!r}"
            )
        return validate_json_model(self._model, data)

    @staticmethod
    def _messages(prompt: RenderedPrompt) -> list[ChatMessage]:
        return [
            ChatMessage(role="system", content=prompt.system),
            ChatMessage(role="user", content=prompt.user),
        ]

    def _fit(
        self, inp: PatchInput, budget: PromptBudget
    ) -> tuple[RenderedPrompt, list[str], dict[str, list[tuple[int, int]]], PromptFit]:
        """Reduce the file view deterministically until the whole prompt fits.

        Order: for each view size (share of ``max_context_chars``; a smaller size turns complete
        files into excerpts), drop non-critical focus ranges one at a time, lowest priority
        (last) first. Critical error lines in editable files must stay visible; if no variant
        fits with them, the fit fails and no model call is made."""
        critical = [(p, n) for p, n in inp.critical if p in inp.files]
        focus = {p: list(r) for p, r in inp.focus.items()}
        for path, line in critical:  # critical lines are always part of an excerpt view
            focus.setdefault(path, []).append((line, line))
        removable = [
            (path, rng)
            for path, ranges in inp.focus.items()
            for rng in ranges
            if not any(p == path and rng[0] <= n <= rng[1] for p, n in critical)
        ]
        fit = PromptFit(
            stage="patch", limit=budget.limit, critical_locations=[f"{p}:{n}" for p, n in critical]
        )
        best: tuple[RenderedPrompt, list[str], dict[str, list[tuple[int, int]]]] | None = None
        step = 0
        for share in _BUDGET_STEPS:
            chars = max(1, int(self._max_chars * share))
            for dropped in range(len(removable) + 1):
                gone = removable[len(removable) - dropped :]
                view = {p: [r for r in ranges if (p, r) not in gone] for p, ranges in focus.items()}
                prompt, shown, ranges = self.render_view(replace(inp, focus=view), chars)
                tokens = budget.count(self._messages(prompt))
                if step == 0:
                    fit.tokens_initial = tokens
                    best = (prompt, shown, ranges)
                fit.tokens_final = tokens
                visible = shown and all(
                    any(a <= n <= b for a, b in ranges.get(p, [])) for p, n in critical
                )
                if visible and tokens <= budget.limit:
                    fit.steps = step
                    if step:
                        fit.removed = [f"file view limited to {chars} characters"] * (
                            share < 1.0
                        ) + [f"{p}:{a}-{b}" for p, (a, b) in gone]
                    return prompt, shown, ranges, fit
                step += 1
                if dropped == 0 and len(removable) == 0:
                    break
        fit.steps = step
        fit.ok = False
        fit.critical_kept = False
        fit.reason = (
            f"no file view fits the limit {budget.limit} while keeping the critical error "
            f"location(s) {', '.join(fit.critical_locations) or '(none)'} and an editable file "
            f"visible (initial prompt {fit.tokens_initial} tokens)"
        )
        assert best is not None  # noqa: S101 - at least one variant was rendered
        return best[0], best[1], best[2], fit

    def generate(self, inp: PatchInput) -> PatchAgentOutcome:
        fit: PromptFit | None = None
        if self._budget is not None:
            prompt, shown, ranges, fit = self._fit(inp, self._budget)
        else:
            prompt, shown, ranges = self.render_view(inp, self._max_chars)
        outcome = PatchAgentOutcome(
            prompt=prompt,
            shown_files=shown,
            estimated_input_tokens=estimate_tokens(len(prompt.system) + len(prompt.user)),
            shown_ranges=ranges,
        )
        if fit is not None:
            outcome.prompt_fit = fit.to_dict()
            if not fit.ok:
                outcome.prompt_tokens = [fit.tokens_final]
                outcome.provider_error = fit.error()  # no model call
                return outcome
        result = call_structured(
            self._provider,
            self._messages(prompt),
            schema=self.schema,
            parse=self._parse,
            repair_template=self._prompts.repair,
            repair_attempts=self._repair_attempts,
            budget=self._budget,
        )
        outcome.prompt_tokens = result.prompt_tokens
        outcome.stats = result.stats
        outcome.output = result.value
        outcome.invalid_reason = result.invalid_reason
        outcome.provider_error = result.provider_error
        outcome.json_attempts = result.json_attempts
        outcome.raw_outputs = result.raw_outputs
        return outcome
