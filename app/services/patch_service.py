"""Patch stage: ValidatedAnalysis -> patch generation -> schema -> security policy ->
isolated workspace -> atomic application -> post-apply validation -> artifact.

Status flow (state machine unchanged): ``ANALYZING`` -> ``PATCH_GENERATED`` (schema-valid
proposal) -> ``PATCH_APPLIED`` (validated, applied and committed on ``self-healing/<run>``).
Rejections end the run ``FAILED (patch_rejected: <code>)``; a declining model ends it
``UNSUPPORTED``. An applied patch is handed to the test stage (phase 5); without one the
attempt is ``READY_FOR_TESTING`` and the run ends ``FAILED (test_stage_unavailable)``:
an applied patch is never counted as a successful repair.

Atomicity: every change is computed in memory against the verified base and validated first;
``git apply`` is all-or-nothing; base file hashes are re-checked right before applying; any
failure after the working tree was touched rolls the workspace back (``reset --hard`` +
``clean``) and the commit happens only after the real ``git diff`` passed validation.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.agents.analysis_agent import RenderedPrompt
from app.agents.patch_agent import PatchAgentOutcome, PatchGenerationAgent, PatchInput
from app.agents.prompts import load_prompts
from app.core.security import redact_secrets
from app.domain.enums import AttemptOutcome, PatchFormat, PatchOutcome, RunStatus
from app.domain.models import Attempt, AttemptUpdate, PatchRecord, Run, RunUpdate
from app.infrastructure.database.engine import Database
from app.infrastructure.database.repositories import (
    PatchAttemptDiagnosticRepository,
    PatchRecordRepository,
)
from app.infrastructure.git.runner import GitError
from app.infrastructure.git.workspace import GitWorkspace, sha256_bytes
from app.infrastructure.storage.artifacts import ArtifactStore
from app.llm.base import LLMError, LLMProvider
from app.services.analysis_service import AnalysisHandoff
from app.services.patch_diagnostics import AttemptDiagnostics, build_record
from app.services.patching.builder import build_edits
from app.services.patching.canonical import diff_stats, render_unified_diff
from app.services.patching.marker_escape import (
    MARKER_ESCAPES,
    MarkerEscapeError,
    unescape_block,
    unescape_v2,
)
from app.services.patching.models import (
    BlockReplacementOutput,
    FileEdit,
    PatchOutput,
    PatchProposal,
    PatchRejected,
    PatchRejectionCode,
    PatchStats,
)
from app.services.patching.safe_apply import APPLY_POLICIES
from app.services.patching.validator import PatchPolicy, PatchValidator
from app.services.prompt_budget import PromptBudget, critical_locations
from app.services.run_service import RunService
from app.services.stage_support import (
    PipelineStageError,
    RunNoLongerActive,
    advance,
    ensure_active,
    finish,
)

logger = logging.getLogger(__name__)

PATCH_ARTIFACT = "patch.json"
PATCH_DIFF_ARTIFACT = "patch.diff"
PATCH_PROMPT_ARTIFACT = "patch_prompt.json"

WorkspaceProvider = Callable[[Run], GitWorkspace]
ProviderFactory = Callable[[], LLMProvider]


@dataclass(frozen=True, slots=True)
class PatchSettings:
    patch_format: PatchFormat = PatchFormat.BLOCK_REPLACEMENT
    prompt_version: str = "patch-v1"
    json_repair_attempts: int = 1
    max_context_chars: int = 30_000
    policy: PatchPolicy = field(default_factory=PatchPolicy)
    author_name: str = "self-healing-agent"
    author_email: str = "self-healing-agent@localhost"
    experiment_id: str | None = None
    # Diagnostic copy of each attempt (raw output, parsed proposal, feedback shown).
    record_diagnostics: bool = True
    # Block application policy: exact-v1 (unchanged default) or safe-v2 (FAZ 8C-1C).
    apply_policy: str = "exact-v1"
    # Prompt-marker escaping of shown file content: zwsp-v1 (unchanged default) or
    # reversible-v2 (FAZ 8C-2D-1, ``patching/marker_escape.py``).
    marker_escape: str = "zwsp-v1"


@dataclass(frozen=True, slots=True)
class PatchHandoff:
    """Result handed to the test stage (phase 5)."""

    run: Run
    attempt: Attempt
    proposal: PatchProposal
    workspace: GitWorkspace
    commit_sha: str
    patch_record_id: str


TestStage = Callable[[PatchHandoff], None]


@dataclass(frozen=True, slots=True)
class PatchAttemptResult:
    """Outcome of one patch attempt (consumed by the repair loop)."""

    outcome: PatchOutcome
    record_id: str
    code: str | None = None
    detail: str | None = None
    proposal: PatchProposal | None = None
    commit_sha: str | None = None
    workspace: GitWorkspace | None = None

    @property
    def declined(self) -> bool:
        return self.code == "model_declined"

    @property
    def infrastructure_error(self) -> bool:
        return self.outcome in (PatchOutcome.PROVIDER_ERROR, PatchOutcome.WORKSPACE_ERROR)

    @property
    def failure_reason(self) -> str:
        if self.outcome is PatchOutcome.APPLY_FAILED:
            return f"patch_apply_failed: {self.code}: {self.detail}"
        if self.outcome is PatchOutcome.SCHEMA_INVALID:
            return f"llm_invalid_patch_output: {self.detail}"
        return f"patch_rejected: {self.code}: {self.detail}"


def _ms(start: float, end: float) -> int:
    return max(0, round((end - start) * 1000))


def _reverse_marker_escape(
    output: PatchOutput, bases: dict[str, str]
) -> tuple[PatchOutput, list[dict[str, object]] | None]:
    """marker escape reversible-v2: undo the prompt's separators in the model output.

    Unknown paths are left untouched (the apply step rejects them as before). An undecodable
    U+200B rejects the proposal (``marker_escape_invalid``); nothing is guessed."""
    report: list[dict[str, object]] = []
    try:
        if isinstance(output, BlockReplacementOutput):
            changes = []
            for number, change in enumerate(output.changes, start=1):
                base = bases.get(change.path.strip())
                if base is None:
                    changes.append(change)
                    continue
                old, new, info = unescape_block(change.old_block, change.new_block, base)
                if info.old_mode != "unchanged" or info.new_mode != "unchanged":
                    report.append({"path": change.path.strip(), "change": number, **info.as_dict()})
                changes.append(change.model_copy(update={"old_block": old, "new_block": new}))
            output = output.model_copy(update={"changes": changes})
        else:
            diffs = []
            for number, diff_change in enumerate(output.changes, start=1):
                decoded = unescape_v2(diff_change.diff)
                if decoded != diff_change.diff:
                    report.append(
                        {"path": diff_change.path.strip(), "change": number, "diff": "decoded"}
                    )
                diffs.append(diff_change.model_copy(update={"diff": decoded}))
            output = output.model_copy(update={"changes": diffs})
    except MarkerEscapeError as exc:
        raise PatchRejected(PatchRejectionCode.MARKER_ESCAPE_INVALID, str(exc)) from exc
    return output, (report or None)


class PatchStage:
    def __init__(
        self,
        *,
        run_service: RunService,
        database: Database,
        artifacts: ArtifactStore,
        workspace_provider: WorkspaceProvider,
        provider_factory: ProviderFactory,
        settings: PatchSettings | None = None,
        test_stage: TestStage | None = None,
        prompt_budget: PromptBudget | None = None,
        clock: Callable[[], float] = time.perf_counter,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._runs = run_service
        self._db = database
        self._artifacts = artifacts
        # FAZ 8C-1C prompt-budget-v1: exact full-prompt check before every patch request.
        self._budget = prompt_budget
        self._workspace_provider = workspace_provider
        self._provider_factory = provider_factory
        self._settings = settings or PatchSettings()
        self._validator = PatchValidator(self._settings.policy)
        self._test_stage = test_stage
        self._clock = clock
        self._now = now
        self._prompts = load_prompts(self._settings.prompt_version)
        if self._settings.apply_policy not in APPLY_POLICIES:
            raise ValueError(f"unknown apply policy {self._settings.apply_policy!r}")
        if self._settings.marker_escape not in MARKER_ESCAPES:
            raise ValueError(f"unknown marker escape {self._settings.marker_escape!r}")

    @property
    def patch_format(self) -> PatchFormat:
        return self._settings.patch_format

    @property
    def prompt_version(self) -> str:
        return self._prompts.version

    @property
    def prompt_sha256(self) -> str:
        return self._prompts.sha256

    # ------------------------------------------------------------------ entry points
    def __call__(self, handoff: AnalysisHandoff) -> None:
        """Single-shot mode (no repair loop): one attempt, then a terminal run status."""
        run, attempt = handoff.run, handoff.attempt
        result = self.attempt(handoff, attempt)
        if result.outcome is PatchOutcome.APPLIED:
            assert result.proposal is not None  # noqa: S101 - APPLIED carries all three
            assert result.workspace is not None  # noqa: S101
            assert result.commit_sha is not None  # noqa: S101
            if self._test_stage is not None:
                self._test_stage(
                    PatchHandoff(
                        run=self._runs.get_run(run.id),
                        attempt=attempt,
                        proposal=result.proposal,
                        workspace=result.workspace,
                        commit_sha=result.commit_sha,
                        patch_record_id=result.record_id,
                    )
                )
                return
            self._finish_attempt(attempt, AttemptOutcome.READY_FOR_TESTING, None)
            finish(
                self._runs,
                run.id,
                RunStatus.FAILED,
                f"test_stage_unavailable: patch applied on {result.workspace.branch} "
                f"({result.commit_sha[:12]}); tests are not implemented yet",
            )
            return
        if result.declined:
            finish(
                self._runs,
                run.id,
                RunStatus.UNSUPPORTED,
                "model_declined_patch: " + (result.detail or "no reason given")[:300],
            )
            return
        if result.outcome in (PatchOutcome.PROVIDER_ERROR, PatchOutcome.WORKSPACE_ERROR):
            raise PipelineStageError(result.code or "error", result.detail or "")
        if result.outcome is PatchOutcome.SCHEMA_INVALID:
            raise PipelineStageError(result.code or "llm_invalid_patch_output", result.detail or "")
        finish(self._runs, run.id, RunStatus.FAILED, result.failure_reason)

    def attempt(
        self,
        handoff: AnalysisHandoff,
        attempt: Attempt,
        *,
        feedback: str | None = None,
        retry_notice: str | None = None,
        feedback_version: str | None = None,
    ) -> PatchAttemptResult:
        """Generate, validate and apply ONE patch for ``attempt``.

        Moves the run to ``PATCH_GENERATED`` / ``PATCH_APPLIED`` and records the attempt's
        outcome for failures; never moves the run to a terminal status (the caller decides).
        Raises ``RunNoLongerActive`` if the run was cancelled.

        ``feedback`` (test feedback of earlier attempts) and ``retry_notice`` (neutral notice of
        the ``retry_no_feedback`` strategy) fill the same prompt slot and are mutually
        exclusive; ``feedback_version`` labels whichever is given in the diagnostics.
        """
        if feedback and retry_notice:
            raise ValueError("feedback and retry_notice are mutually exclusive")
        run = handoff.run
        started = self._clock()
        rec: dict[str, Any] = {
            "run_id": run.id,
            "attempt_id": attempt.id,
            "attempt_number": attempt.number,
            "analysis_record_id": handoff.analysis_record_id,
            "experiment_id": self._settings.experiment_id,
            "patch_format": self._settings.patch_format,
            "prompt_version": self._prompts.version,
            "prompt_sha256": self._prompts.sha256,
            "base_commit_sha": run.head_sha,
            "feedback_chars": len(feedback) if feedback else 0,
            # Private (underscore) entries are not PatchRecord fields; see _record.
            "_diag": AttemptDiagnostics(
                feedback_kind="test_feedback"
                if feedback
                else ("neutral_notice" if retry_notice else "none"),
                feedback_version=feedback_version if (feedback or retry_notice) else None,
                feedback_text=feedback or retry_notice,
            ),
        }
        ensure_active(self._runs, run.id)

        # 1. isolated workspace at the verified commit
        try:
            workspace = self._workspace_provider(run)
            workspace.ensure_clean()
        except GitError as exc:
            rec["total_ms"] = _ms(started, self._clock())
            record_id = self._record(
                rec, PatchOutcome.WORKSPACE_ERROR, code=exc.code, detail=exc.message
            )
            self._finish_attempt(attempt, AttemptOutcome.ERROR, f"{exc.code}: {exc.message}")
            return PatchAttemptResult(
                PatchOutcome.WORKSPACE_ERROR, record_id, exc.code, exc.message
            )
        rec.update(
            {
                "workspace_ms": workspace.prepare_ms,
                "branch_name": workspace.branch,
                "base_commit_sha": workspace.base_sha,
            }
        )

        # 2. editable files = policy-allowed context files with verified base content
        bases, focus = self._verified_bases(handoff, workspace)
        if not bases:
            return self._reject(
                rec,
                attempt,
                PatchRejected(
                    PatchRejectionCode.NO_EDITABLE_FILES,
                    "no context file is both allowed by the patch policy and readable",
                ),
                started,
            )

        # 3. generation
        ensure_active(self._runs, run.id)
        generation_started = self._clock()
        outcome, failure = self._generate(
            rec, attempt, handoff, bases, focus, workspace, started, feedback, retry_notice
        )
        rec["generation_ms"] = _ms(generation_started, self._clock())
        if failure is not None:
            return failure
        output = outcome.output
        assert output is not None  # noqa: S101 - _generate returns a failure otherwise
        if self._runs.is_cancelled(run.id):
            self._cancelled(rec, attempt, started)
        if output.declined:
            rec.update({"declined": True, "total_ms": _ms(started, self._clock())})
            record_id = self._record(
                rec, PatchOutcome.REJECTED, code="model_declined", detail=output.decline_reason
            )
            self._finish_attempt(attempt, AttemptOutcome.NOT_FIXABLE, "model declined to patch")
            return PatchAttemptResult(
                PatchOutcome.REJECTED, record_id, "model_declined", output.decline_reason
            )
        advance(self._runs, run.id, RunStatus.PATCH_GENERATED)

        # 4. schema-level + security validation, in memory
        validation_started = self._clock()
        try:
            proposal, stats, edits = self._validate(
                output,
                outcome.shown_files,
                bases,
                handoff,
                workspace,
                rec["_diag"],
                shown_ranges=outcome.shown_ranges,
            )
        except PatchRejected as exc:
            rec["validation_ms"] = _ms(validation_started, self._clock())
            rec["security_valid"] = False
            return self._reject(rec, attempt, exc, started)
        rec.update(
            {
                "validation_ms": _ms(validation_started, self._clock()),
                "security_valid": True,
                "files_changed": stats.files_changed,
                "lines_added": stats.lines_added,
                "lines_removed": stats.lines_removed,
                "patch_bytes": stats.patch_bytes,
                "patch_sha256": stats.patch_sha256,
                "proposal": proposal.model_dump(mode="json"),
            }
        )
        self._runs.update_attempt(
            attempt.id,
            AttemptUpdate(
                patch=proposal.canonical_diff,
                patch_sha256=stats.patch_sha256,
                changed_files=proposal.target_files,
            ),
        )
        self._write_patch_artifacts(run.id, attempt.number, proposal)

        # 5. atomic application + post-apply validation + local commit
        ensure_active(self._runs, run.id)
        apply_started = self._clock()
        try:
            commit_sha = self._apply(workspace, proposal, edits, stats, run)
        except PatchRejected as exc:
            rec["apply_ms"] = _ms(apply_started, self._clock())
            if exc.code is PatchRejectionCode.BASE_CHANGED:
                # Unexpected concurrent change: stop, discard it, record as failed application.
                self._safe_rollback(workspace)
                rec["total_ms"] = _ms(started, self._clock())
                record_id = self._record(
                    rec, PatchOutcome.APPLY_FAILED, code=exc.code.value, detail=exc.detail
                )
                self._finish_attempt(
                    attempt, AttemptOutcome.APPLY_FAILED, f"{exc.code.value}: {exc.detail}"
                )
                return PatchAttemptResult(
                    PatchOutcome.APPLY_FAILED, record_id, exc.code.value, exc.detail, proposal
                )
            return self._reject(rec, attempt, exc, started, post_apply=True, proposal=proposal)
        except RunNoLongerActive:
            self._cancelled(rec, attempt, started)
        except GitError as exc:
            self._safe_rollback(workspace)
            rec.update(
                {
                    "apply_ms": _ms(apply_started, self._clock()),
                    "total_ms": _ms(started, self._clock()),
                }
            )
            record_id = self._record(
                rec, PatchOutcome.APPLY_FAILED, code=exc.code, detail=exc.message
            )
            self._finish_attempt(attempt, AttemptOutcome.APPLY_FAILED, f"{exc.code}: {exc.message}")
            return PatchAttemptResult(
                PatchOutcome.APPLY_FAILED, record_id, exc.code, exc.message, proposal
            )
        rec.update(
            {
                "apply_ms": _ms(apply_started, self._clock()),
                "applied": True,
                "result_commit_sha": commit_sha,
                "total_ms": _ms(started, self._clock()),
            }
        )
        advance(
            self._runs,
            run.id,
            RunStatus.PATCH_APPLIED,
            changes=RunUpdate(branch_name=workspace.branch),
        )
        record_id = self._record(rec, PatchOutcome.APPLIED)
        logger.info(
            "patch applied on isolated branch",
            extra={"run_id": run.id, "branch": workspace.branch, "commit": commit_sha},
        )
        return PatchAttemptResult(
            PatchOutcome.APPLIED,
            record_id,
            proposal=proposal,
            commit_sha=commit_sha,
            workspace=workspace,
        )

    # ------------------------------------------------------------------ steps
    def _verified_bases(
        self, handoff: AnalysisHandoff, workspace: GitWorkspace
    ) -> tuple[dict[str, str], dict[str, list[tuple[int, int]]]]:
        from app.agents.analysis_agent import AnalysisAgent

        allowed = AnalysisAgent.allowed_files(handoff.classification, handoff.context)
        ordered = [
            *handoff.analysis.result.affected_files,
            *sorted(allowed - set(handoff.analysis.result.affected_files)),
        ]
        bases: dict[str, str] = {}
        for path in self._validator.editable(p for p in ordered if p in allowed):
            try:
                self._validator.check_workspace_file(workspace, path)
                data = workspace.read_bytes(path)
                text = data.decode("utf-8")
            except (PatchRejected, GitError, UnicodeDecodeError, OSError):
                continue  # not editable: special file, untracked, binary, unreadable
            if "\x00" in text:
                continue
            bases[path] = text
        focus: dict[str, list[tuple[int, int]]] = {}
        for snippet in handoff.context.snippets:
            focus.setdefault(snippet.path, []).append((snippet.start_line, snippet.end_line))
        for finding in handoff.classification.findings:
            if finding.file and finding.line:
                focus.setdefault(finding.file, []).append((finding.line, finding.line))
        return bases, focus

    def _generate(
        self,
        rec: dict[str, Any],
        attempt: Attempt,
        handoff: AnalysisHandoff,
        bases: dict[str, str],
        focus: dict[str, list[tuple[int, int]]],
        workspace: GitWorkspace,
        started: float,
        feedback: str | None = None,
        retry_notice: str | None = None,
    ) -> tuple[PatchAgentOutcome, PatchAttemptResult | None]:
        try:
            provider = self._provider_factory()
        except LLMError as exc:
            rec["total_ms"] = _ms(started, self._clock())
            record_id = self._record(
                rec, PatchOutcome.PROVIDER_ERROR, code=exc.code, detail=exc.message
            )
            self._finish_attempt(attempt, AttemptOutcome.ERROR, f"{exc.code}: {exc.message}")
            empty = PatchAgentOutcome(
                prompt=RenderedPrompt(system="", user="", input_sha256="", boundary=""),
                shown_files=[],
                estimated_input_tokens=0,
            )
            return empty, PatchAttemptResult(
                PatchOutcome.PROVIDER_ERROR, record_id, exc.code, exc.message
            )
        rec.update(
            {
                "provider": provider.name,
                "model": provider.model,
                "model_config_json": provider.config.model_dump(mode="json"),
            }
        )
        agent = PatchGenerationAgent(
            provider,
            self._prompts,
            patch_format=self._settings.patch_format,
            policy=self._settings.policy,
            json_repair_attempts=self._settings.json_repair_attempts,
            max_context_chars=self._settings.max_context_chars,
            budget=self._budget,
            marker_escape=self._settings.marker_escape,
        )
        try:
            outcome = agent.generate(
                PatchInput(
                    analysis=handoff.analysis,
                    files=bases,
                    focus=focus,
                    base_commit=workspace.base_sha,
                    feedback=feedback,
                    attempt_number=attempt.number,
                    max_attempts=handoff.run.max_attempts,
                    retry_notice=retry_notice,
                    critical=critical_locations(handoff.classification),
                )
            )
        finally:
            provider.close()
        diag: AttemptDiagnostics = rec["_diag"]
        diag.raw_outputs = list(outcome.raw_outputs)
        diag.parsed_output = (
            outcome.output.model_dump(mode="json") if outcome.output is not None else None
        )
        diag.base_file_sha256 = {
            p: sha256_bytes(bases[p].encode("utf-8")) for p in outcome.shown_files if p in bases
        }
        rec.update(
            {
                "input_sha256": outcome.prompt.input_sha256,
                "json_attempts": outcome.json_attempts,
                "llm_calls": outcome.stats.calls,
                "llm_latency_ms": outcome.stats.latency_ms if outcome.stats.calls else None,
                "input_tokens": outcome.stats.input_tokens if outcome.stats.calls else None,
                "output_tokens": outcome.stats.output_tokens if outcome.stats.calls else None,
                "token_source": outcome.stats.token_source
                if outcome.stats.calls
                else "unavailable",
                "estimated_input_tokens": outcome.estimated_input_tokens,
                "files_shown": len(outcome.shown_files),
                "schema_valid": outcome.output is not None,
            }
        )
        prompt_record: dict[str, Any] = {
            "prompt_version": self._prompts.version,
            "prompt_sha256": self._prompts.sha256,
            "patch_format": self._settings.patch_format.value,
            "input_sha256": outcome.prompt.input_sha256,
            "shown_files": outcome.shown_files,
            "system": outcome.prompt.system,
            "user": outcome.prompt.user,
            "raw_outputs": outcome.raw_outputs,
            "attempt_number": attempt.number,
            "feedback_included": bool(feedback),
            "retry_notice_included": bool(retry_notice),
        }
        if self._budget is not None:
            prompt_record["prompt_budget"] = self._budget.describe()
            prompt_record["prompt_fit"] = outcome.prompt_fit
            prompt_record["prompt_tokens"] = outcome.prompt_tokens
        self._artifacts.write_json(handoff.run.id, PATCH_PROMPT_ARTIFACT, prompt_record)
        self._artifacts.write_json(
            handoff.run.id, f"attempt-{attempt.number}-{PATCH_PROMPT_ARTIFACT}", prompt_record
        )
        if outcome.provider_error is not None:
            error = outcome.provider_error
            rec["total_ms"] = _ms(started, self._clock())
            record_id = self._record(
                rec, PatchOutcome.PROVIDER_ERROR, code=error.code, detail=error.message
            )
            self._finish_attempt(attempt, AttemptOutcome.ERROR, f"{error.code}: {error.message}")
            return outcome, PatchAttemptResult(
                PatchOutcome.PROVIDER_ERROR, record_id, error.code, error.message
            )
        if outcome.output is None:
            reason = outcome.invalid_reason or "unknown validation failure"
            detail = f"{reason} (after {outcome.json_attempts} attempt(s))"
            rec["total_ms"] = _ms(started, self._clock())
            record_id = self._record(
                rec, PatchOutcome.SCHEMA_INVALID, code="llm_invalid_patch_output", detail=reason
            )
            self._finish_attempt(
                attempt, AttemptOutcome.INVALID_RESPONSE, reason, validation_errors=[reason]
            )
            return outcome, PatchAttemptResult(
                PatchOutcome.SCHEMA_INVALID, record_id, "llm_invalid_patch_output", detail
            )
        return outcome, None

    def _validate(
        self,
        output: PatchOutput,
        shown_files: list[str],
        bases: dict[str, str],
        handoff: AnalysisHandoff,
        workspace: GitWorkspace,
        diag: AttemptDiagnostics | None = None,
        *,
        shown_ranges: dict[str, list[tuple[int, int]]] | None = None,
    ) -> tuple[PatchProposal, PatchStats, list[FileEdit]]:
        # Only files whose verified content the model actually saw are editable.
        changed = self._validator.check_declared(output, shown_files)
        visible = {p: bases[p] for p in shown_files}
        escape_report: list[dict[str, object]] | None = None
        if self._settings.marker_escape == "reversible-v2":
            # Reverse only the separators the prompt inserted (position-bound where possible),
            # BEFORE matching, the security checks and the syntax check below.
            output, escape_report = _reverse_marker_escape(output, visible)
        for path in changed:
            self._validator.check_workspace_file(workspace, path)
        policy = self._settings.apply_policy
        edits = build_edits(output, visible, policy=policy, shown_ranges=shown_ranges)
        diff = render_unified_diff(edits)
        stats = diff_stats(diff, files_changed=len(edits))
        if diag is not None:
            diag.patch_sha256 = stats.patch_sha256  # also for rejected (e.g. duplicate) patches
        self._validator.check_edits(edits, stats)
        if stats.patch_sha256 in self._runs.tried_patch_hashes(handoff.run.id):
            raise PatchRejected(
                PatchRejectionCode.DUPLICATE_PATCH, "identical patch already tried in this run"
            )
        proposal = PatchProposal(
            patch_format=self._settings.patch_format,
            target_files=sorted(changed),
            changes=[c.model_dump() for c in output.changes],
            rationale=redact_secrets(output.rationale),
            related_error_category=output.related_error_category,
            analysis_record_id=handoff.analysis_record_id,
            base_commit_sha=workspace.base_sha,
            canonical_diff=diff,
            files_changed=stats.files_changed,
            lines_added=stats.lines_added,
            lines_removed=stats.lines_removed,
            patch_bytes=stats.patch_bytes,
            patch_sha256=stats.patch_sha256,
            base_file_sha256={e.path: sha256_bytes(e.original.encode("utf-8")) for e in edits},
            new_file_sha256={e.path: sha256_bytes(e.new.encode("utf-8")) for e in edits},
            apply_policy=policy if policy != "exact-v1" else None,
            applied_changes=(
                [{"path": e.path, **m} for e in edits for m in e.matches]
                if policy != "exact-v1"
                else None
            ),
            marker_escape=escape_report,
        )
        return proposal, stats, edits

    def _apply(
        self,
        workspace: GitWorkspace,
        proposal: PatchProposal,
        edits: list[FileEdit],
        stats: PatchStats,
        run: Run,
    ) -> str:
        # Concurrent modification guard: the base must be exactly what was validated.
        for path, expected in proposal.base_file_sha256.items():
            if workspace.file_sha256(path) != expected:
                raise PatchRejected(
                    PatchRejectionCode.BASE_CHANGED, f"{path} changed after validation"
                )
        if workspace.head_sha() != proposal.base_commit_sha:
            raise PatchRejected(PatchRejectionCode.BASE_CHANGED, "workspace HEAD moved")
        workspace.ensure_clean()  # also catches unexpected new/untracked files
        workspace.apply_diff(proposal.canonical_diff)
        try:
            self._validator.check_post_apply(workspace, proposal.new_file_sha256, stats)
            if self._runs.is_cancelled(run.id):
                raise RunNoLongerActive
            category = proposal.related_error_category.value.lower()
            message = (
                f"fix({category}): self-healing run {run.id}\n\n"
                f"{proposal.rationale[:1500]}\n\n"
                f"Analysis record: {proposal.analysis_record_id}\n"
                "Generated automatically; NOT yet tested. Requires developer review."
            )
            commit_sha = workspace.commit(
                [e.path for e in edits],
                message,
                author_name=self._settings.author_name,
                author_email=self._settings.author_email,
            )
            workspace.ensure_clean()
            return commit_sha
        except BaseException:
            self._safe_rollback(workspace)
            raise

    # ------------------------------------------------------------------ outcomes
    def _reject(
        self,
        rec: dict[str, Any],
        attempt: Attempt,
        exc: PatchRejected,
        started: float,
        *,
        post_apply: bool = False,
        proposal: PatchProposal | None = None,
    ) -> PatchAttemptResult:
        rec["total_ms"] = _ms(started, self._clock())
        outcome = PatchOutcome.POST_APPLY_REJECTED if post_apply else PatchOutcome.REJECTED
        if post_apply:
            rec["security_valid"] = False
        record_id = self._record(rec, outcome, code=exc.code.value, detail=exc.detail)
        self._finish_attempt(
            attempt,
            AttemptOutcome.DUPLICATE_PATCH
            if exc.code is PatchRejectionCode.DUPLICATE_PATCH
            else AttemptOutcome.PATCH_REJECTED,
            f"{exc.code.value}: {exc.detail}",
            validation_errors=[f"{exc.code.value}: {exc.detail}"],
        )
        return PatchAttemptResult(outcome, record_id, exc.code.value, exc.detail, proposal)

    def _cancelled(self, rec: dict[str, Any], attempt: Attempt, started: float) -> None:
        rec["total_ms"] = _ms(started, self._clock())
        self._record(rec, PatchOutcome.CANCELLED)
        self._finish_attempt(attempt, AttemptOutcome.INCOMPLETE, "run cancelled")
        raise RunNoLongerActive

    @staticmethod
    def _safe_rollback(workspace: GitWorkspace) -> None:
        try:
            workspace.rollback()
        except GitError:
            logger.exception("workspace rollback failed; discarding workspace")
            workspace.cleanup()

    def _write_patch_artifacts(self, run_id: str, number: int, proposal: PatchProposal) -> None:
        data = proposal.model_dump(mode="json")
        self._artifacts.write_json(run_id, PATCH_ARTIFACT, data)
        self._artifacts.write_json(run_id, f"attempt-{number}-{PATCH_ARTIFACT}", data)
        self._write_diff(run_id, proposal.canonical_diff)
        path = self._artifacts.path_for(run_id, f"attempt-{number}-{PATCH_DIFF_ARTIFACT}")
        path.write_bytes(proposal.canonical_diff.encode("utf-8"))

    def _write_diff(self, run_id: str, diff: str) -> None:
        path = self._artifacts.path_for(run_id, PATCH_DIFF_ARTIFACT)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(diff.encode("utf-8"))

    def _record(
        self,
        rec: dict[str, Any],
        outcome: PatchOutcome,
        *,
        code: str | None = None,
        detail: str | None = None,
    ) -> str:
        diag = rec.get("_diag")
        record = PatchRecord(
            id=uuid.uuid4().hex,
            created_at=self._now(),
            outcome=outcome,
            rejection_code=code,
            rejection_detail=redact_secrets(detail)[:2000] if detail else None,
            **{k: v for k, v in rec.items() if not k.startswith("_")},
        )
        with self._db.session() as session:
            PatchRecordRepository(session).add(record)
            if self._settings.record_diagnostics and isinstance(diag, AttemptDiagnostics):
                PatchAttemptDiagnosticRepository(session).add(
                    build_record(
                        diag,
                        patch_record_id=record.id,
                        run_id=record.run_id,
                        experiment_id=record.experiment_id,
                        attempt_number=record.attempt_number,
                        outcome=outcome.value,
                        rejection_code=code,
                        now=record.created_at,
                    )
                )
        logger.info(
            "patch recorded",
            extra={"run_id": rec["run_id"], "outcome": outcome.value, "code": code},
        )
        return record.id

    def _finish_attempt(
        self,
        attempt: Attempt,
        result: AttemptOutcome,
        message: str | None,
        *,
        validation_errors: list[str] | None = None,
    ) -> None:
        changes: dict[str, Any] = {"outcome": result, "error_message": message}
        if validation_errors:
            changes["validation_errors"] = validation_errors
        self._runs.finish_attempt(attempt.id, AttemptUpdate(**changes))
