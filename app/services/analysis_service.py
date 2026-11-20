"""Analysis stage: classification -> repository context -> LLM analysis -> persistence.

Status flow (all transitions through the state machine):
* classifier finds no supported category -> ``UNSUPPORTED`` (no LLM call, unless
  ``ANALYZE_UNKNOWN_ERRORS`` is enabled)
* ``FETCHING_CONTEXT`` (source context) -> ``ANALYZING`` (attempt 1 starts, LLM call)
* model declines (``is_supported=false``) -> ``UNSUPPORTED``
* provider error / invalid output -> ``PipelineStageError`` -> ``FAILED`` with explicit code
* supported analysis -> handed to the patch stage (phase 4). Without a patch stage the run
  ends ``FAILED (patch_stage_unavailable)`` and the attempt ``INCOMPLETE``: a successful
  analysis is never reported as a successful repair.

Every path writes one ``analysis_records`` row (metrics) and an ``analysis.json`` artifact.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app.agents.analysis_agent import AgentOutcome, AnalysisAgent
from app.agents.output_models import ValidatedAnalysis
from app.agents.prompts import load_prompts
from app.domain.analysis import Classification, RepositoryContext
from app.domain.ci import WorkflowLogs
from app.domain.enums import AnalysisOutcome, AttemptOutcome, ErrorType, PatchFormat, RunStatus
from app.domain.models import AnalysisRecord, Attempt, AttemptUpdate, Run, RunUpdate
from app.domain.source import SourceProvider
from app.domain.testing import InfraHealth
from app.infrastructure.database.engine import Database
from app.infrastructure.database.repositories import AnalysisRecordRepository
from app.infrastructure.storage.artifacts import ArtifactStore
from app.llm.base import LLMError, LLMProvider
from app.services.context_builder import ContextBuilder
from app.services.log_analyzer import LogAnalyzer
from app.services.prompt_budget import PromptBudget
from app.services.run_service import RunService
from app.services.stage_support import (
    PipelineStageError,
    RunNoLongerActive,
    advance,
    ensure_active,
    finish,
)

logger = logging.getLogger(__name__)

ANALYSIS_ARTIFACT = "analysis.json"
PROMPT_ARTIFACT = "analysis_prompt.json"

SourceFactory = Callable[[Run], AbstractContextManager[SourceProvider]]
ProviderFactory = Callable[[], LLMProvider]


@dataclass(frozen=True, slots=True)
class AnalysisHandoff:
    """Everything the patch stage needs from a successful analysis."""

    run: Run
    attempt: Attempt
    analysis: ValidatedAnalysis
    analysis_record_id: str
    classification: Classification
    context: RepositoryContext


PatchStage = Callable[[AnalysisHandoff], None]


@dataclass(frozen=True, slots=True)
class AnalysisSettings:
    prompt_version: str = "analysis-v1"
    analyze_unknown_errors: bool = False
    allow_test_modification: bool = False
    json_repair_attempts: int = 1
    review_threshold: float = 0.5
    patch_format: PatchFormat = PatchFormat.BLOCK_REPLACEMENT
    experiment_id: str | None = None
    # None = derived from the prompt version (unchanged); "analysis-validation-v3" (FAZ 8C-2D-1)
    validation_version: str | None = None


def _ms(start: float, end: float) -> int:
    return max(0, round((end - start) * 1000))


class AnalysisStage:
    def __init__(
        self,
        *,
        run_service: RunService,
        database: Database,
        artifacts: ArtifactStore,
        source_factory: SourceFactory,
        provider_factory: ProviderFactory,
        analyzer: LogAnalyzer | None = None,
        context_builder: ContextBuilder | None = None,
        settings: AnalysisSettings | None = None,
        patch_stage: PatchStage | None = None,
        preflight: Callable[[], InfraHealth] | None = None,
        prompt_budget: PromptBudget | None = None,
        clock: Callable[[], float] = time.perf_counter,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._runs = run_service
        # FAZ 8C-1A: test-infrastructure preflight before any LLM call. An unhealthy
        # infrastructure ends the run FAILED (infra_preflight_failed) without contacting a model.
        self._preflight = preflight
        # FAZ 8C-1C prompt-budget-v1: exact full-prompt check before every model request.
        self._budget = prompt_budget
        self._db = database
        self._artifacts = artifacts
        self._source_factory = source_factory
        self._provider_factory = provider_factory
        self._analyzer = analyzer or LogAnalyzer()
        self._builder = context_builder or ContextBuilder()
        self._settings = settings or AnalysisSettings()
        self._patch_stage = patch_stage
        self._clock = clock
        self._now = now
        self._last_latency: int | None = None
        # Fail fast at startup on a wrong PROMPT_VERSION rather than on the first run.
        self._prompts = load_prompts(self._settings.prompt_version)

    def __call__(self, run: Run, logs: WorkflowLogs) -> None:
        started = self._clock()
        classification = self._analyzer.classify(logs)
        classified = self._clock()
        base = self._base_record(run, classification, _ms(started, classified))

        if (
            classification.category is ErrorType.UNKNOWN
            and not self._settings.analyze_unknown_errors
        ):
            self._save(run, base, AnalysisOutcome.UNSUPPORTED_BY_CLASSIFIER, classification, None)
            finish(
                self._runs,
                run.id,
                RunStatus.UNSUPPORTED,
                f"unsupported_error_category: {classification.reason}",
                changes=RunUpdate(
                    error_type=ErrorType.UNKNOWN, error_analysis=classification.reason
                ),
            )
            return

        with self._source_factory(run) as source:
            context = self._builder.build(classification, source)
        built = self._clock()
        base.update(self._context_fields(context, _ms(classified, built)))
        ensure_active(self._runs, run.id)

        if self._preflight is not None:
            health = self._preflight()
            if not health.ok:
                finish(
                    self._runs,
                    run.id,
                    RunStatus.FAILED,
                    f"infra_preflight_failed: {health.code or 'unknown'}: {health.detail}",
                )
                return

        advance(self._runs, run.id, RunStatus.ANALYZING)
        attempt = self._runs.start_attempt(run.id, patch_format=self._settings.patch_format)
        base["attempt_id"] = attempt.id

        outcome = self._call_model(run, attempt, base, classification, context, started)
        if outcome.context is not None:
            context = outcome.context  # reduced by the prompt budget: what the model saw
        analysis = outcome.analysis
        assert analysis is not None  # noqa: S101 - _call_model raises otherwise

        if self._runs.is_cancelled(run.id):
            self._save(run, base, AnalysisOutcome.CANCELLED, classification, context, outcome)
            self._finish_attempt(attempt, AttemptOutcome.INCOMPLETE, "run cancelled", analysis)
            raise RunNoLongerActive

        changes = RunUpdate(
            error_type=analysis.final_category, error_analysis=analysis.result.root_cause[:2000]
        )
        if not analysis.result.is_supported:
            self._save(
                run, base, AnalysisOutcome.UNSUPPORTED_BY_MODEL, classification, context, outcome
            )
            self._finish_attempt(attempt, AttemptOutcome.NOT_FIXABLE, None, analysis)
            finish(
                self._runs,
                run.id,
                RunStatus.UNSUPPORTED,
                "model_declined: "
                + (analysis.result.limitations or [analysis.result.root_cause])[0][:300],
                changes=changes,
            )
            return

        record_id = self._save(run, base, AnalysisOutcome.SUCCESS, classification, context, outcome)
        attempt = self._runs.update_attempt(
            attempt.id,
            AttemptUpdate(
                proposal=analysis.model_dump(mode="json"), llm_latency_ms=base.get("llm_latency_ms")
            ),
        )
        if self._patch_stage is not None:
            annotated = self._runs.annotate(run.id, changes)  # diagnosis is known now
            self._patch_stage(
                AnalysisHandoff(
                    run=annotated,
                    attempt=attempt,
                    analysis=analysis,
                    analysis_record_id=record_id,
                    classification=classification,
                    context=context,
                )
            )
            return
        self._finish_attempt(
            attempt, AttemptOutcome.INCOMPLETE, "patch stage not implemented yet", analysis
        )
        finish(
            self._runs,
            run.id,
            RunStatus.FAILED,
            "patch_stage_unavailable: analysis completed; patch generation is not implemented yet",
            changes=changes,
        )

    # ------------------------------------------------------------------ model call
    def _call_model(
        self,
        run: Run,
        attempt: Attempt,
        base: dict[str, Any],
        classification: Classification,
        context: RepositoryContext,
        started: float,
    ) -> AgentOutcome:
        try:
            provider = self._provider_factory()
        except LLMError as exc:
            base.update({"error_code": exc.code, "error_detail": exc.message})
            base["total_analysis_ms"] = _ms(started, self._clock())
            self._save(run, base, AnalysisOutcome.PROVIDER_ERROR, classification, context)
            self._finish_attempt(attempt, AttemptOutcome.ERROR, f"{exc.code}: {exc.message}", None)
            raise PipelineStageError(exc.code, exc.message) from exc

        base.update(
            {
                "provider": provider.name,
                "model": provider.model,
                "model_config_json": provider.config.model_dump(mode="json"),
            }
        )
        agent = AnalysisAgent(
            provider,
            self._prompts,
            allow_test_modification=self._settings.allow_test_modification,
            json_repair_attempts=self._settings.json_repair_attempts,
            review_threshold=self._settings.review_threshold,
            budget=self._budget,
            validation_policy=self._settings.validation_version,
        )
        try:
            outcome = agent.analyze(classification, context)
        finally:
            provider.close()
        base.update(self._call_fields(outcome))
        self._last_latency = base.get("llm_latency_ms")
        base["total_analysis_ms"] = _ms(started, self._clock())
        self._artifacts.write_json(
            run.id,
            PROMPT_ARTIFACT,
            {
                "prompt_version": self._prompts.version,
                "prompt_sha256": self._prompts.sha256,
                "input_sha256": outcome.prompt.input_sha256,
                "system": outcome.prompt.system,
                "user": outcome.prompt.user,
                "raw_outputs": outcome.raw_outputs,
                **(
                    {
                        "prompt_budget": self._budget.describe(),
                        "prompt_fit": outcome.prompt_fit,
                        "prompt_tokens": outcome.prompt_tokens,
                    }
                    if self._budget is not None
                    else {}
                ),
            },
        )

        if outcome.provider_error is not None:
            error = outcome.provider_error
            base.update({"error_code": error.code, "error_detail": error.message})
            self._save(run, base, AnalysisOutcome.PROVIDER_ERROR, classification, context, outcome)
            self._finish_attempt(
                attempt, AttemptOutcome.ERROR, f"{error.code}: {error.message}", None
            )
            raise PipelineStageError(error.code, error.message)
        if outcome.analysis is None:
            reason = outcome.invalid_reason or "unknown validation failure"
            base.update({"error_code": "llm_invalid_output", "error_detail": reason})
            self._save(run, base, AnalysisOutcome.INVALID_OUTPUT, classification, context, outcome)
            self._finish_attempt(
                attempt, AttemptOutcome.INVALID_RESPONSE, reason, None, validation_errors=[reason]
            )
            raise PipelineStageError(
                "llm_invalid_output", f"{reason} (after {outcome.json_attempts} attempt(s))"
            )
        return outcome

    # ------------------------------------------------------------------ records
    def _base_record(
        self, run: Run, classification: Classification, classification_ms: int
    ) -> dict[str, Any]:
        return {
            "run_id": run.id,
            "experiment_id": self._settings.experiment_id,
            "prompt_version": self._prompts.version,
            "prompt_sha256": self._prompts.sha256,
            "classifier_category": classification.category,
            "classifier_ambiguous": classification.ambiguous,
            "findings_count": len(classification.findings),
            "classification_ms": classification_ms,
            "log_excerpt_chars": len(classification.log_excerpt),
        }

    @staticmethod
    def _context_fields(context: RepositoryContext, build_ms: int) -> dict[str, Any]:
        return {
            "context_build_ms": build_ms,
            "context_files": len(context.files),
            "context_snippets": len(context.snippets),
            "context_chars": context.total_chars,
            "context_estimated_tokens": context.estimated_tokens,
            "context_omitted": len(context.omitted),
        }

    @staticmethod
    def _call_fields(outcome: AgentOutcome) -> dict[str, Any]:
        analysis = outcome.analysis
        fields: dict[str, Any] = {
            "input_sha256": outcome.prompt.input_sha256,
            "json_attempts": outcome.json_attempts,
            "llm_calls": outcome.stats.calls,
            "llm_latency_ms": outcome.stats.latency_ms if outcome.stats.calls else None,
            "input_tokens": outcome.stats.input_tokens if outcome.stats.calls else None,
            "output_tokens": outcome.stats.output_tokens if outcome.stats.calls else None,
            "token_source": outcome.stats.token_source if outcome.stats.calls else "unavailable",
            "estimated_input_tokens": outcome.estimated_input_tokens,
            "schema_valid": analysis is not None,
        }
        if analysis is not None:
            fields.update(
                {
                    "model_category": analysis.result.error_category,
                    "final_category": analysis.final_category,
                    "is_supported": analysis.result.is_supported,
                    "requires_human_review": analysis.result.requires_human_review,
                    "confidence": analysis.result.confidence,
                    "warnings": analysis.warnings,
                    "result": analysis.model_dump(mode="json"),
                }
            )
        return fields

    def _save(
        self,
        run: Run,
        base: dict[str, Any],
        outcome: AnalysisOutcome,
        classification: Classification,
        context: RepositoryContext | None,
        agent_outcome: AgentOutcome | None = None,
    ) -> str:
        record = AnalysisRecord(
            id=uuid.uuid4().hex, created_at=self._now(), outcome=outcome, **base
        )
        with self._db.session() as session:
            AnalysisRecordRepository(session).add(record)
        self._artifacts.write_json(
            run.id,
            ANALYSIS_ARTIFACT,
            {
                "outcome": outcome.value,
                "record_id": record.id,
                "classification": classification.model_dump(mode="json"),
                "context": context.model_dump(mode="json") if context else None,
                "analysis": (
                    agent_outcome.analysis.model_dump(mode="json")
                    if agent_outcome and agent_outcome.analysis
                    else None
                ),
                "invalid_reason": agent_outcome.invalid_reason if agent_outcome else None,
            },
        )
        logger.info(
            "analysis recorded",
            extra={
                "run_id": run.id,
                "outcome": outcome.value,
                "classifier_category": classification.category.value,
                "llm_latency_ms": base.get("llm_latency_ms"),
            },
        )
        return record.id

    def _finish_attempt(
        self,
        attempt: Attempt,
        result: AttemptOutcome,
        message: str | None,
        analysis: ValidatedAnalysis | None,
        *,
        validation_errors: list[str] | None = None,
    ) -> None:
        changes: dict[str, Any] = {
            "outcome": result,
            "error_message": message,
            "llm_latency_ms": self._last_latency,
        }
        if analysis is not None:
            changes["proposal"] = analysis.model_dump(mode="json")
        if validation_errors:
            changes["validation_errors"] = validation_errors
        self._runs.finish_attempt(attempt.id, AttemptUpdate(**changes))
