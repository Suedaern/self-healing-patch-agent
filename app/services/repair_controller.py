"""Iterative repair controller: baseline tests -> up to N patch attempts with test feedback.

Flow (per run, after a successful analysis):

1. **Baseline**: run the tests on the unpatched base commit. If the failure is not reproduced
   (tests pass / no tests) the run ends ``UNSUPPORTED (failure_not_reproduced)`` without any
   patch generation. Verification policy ``fail-closed-v1`` (FAZ 8C-1A): if the baseline cannot
   be evaluated (infrastructure error, timeout, failed install, incomplete or foreign result)
   the run ends ``FAILED (baseline_<code>)`` with outcome ``INFRA_ERROR`` before any patch is
   generated; it is never treated as a test failure. (Earlier runs, policy ``verify-v1``,
   continued the loop and could end ``PASSED_UNVERIFIED_BASELINE``.)
2. **Attempts** (``max_attempts``, default 3; invalid, rejected and failed patches all consume the
   budget). Every attempt starts from a clean workspace at the verified base commit (the previous
   attempt's commit is discarded); earlier attempts only reach the model as structured feedback.
3. **Testing**: the committed patch is exported with ``git archive`` and tested in Docker. The
   verdict compares against the baseline (targets fixed, no new failures, no removed or newly
   skipped tests, >=1 test). Infrastructure failures stop the run without blaming the patch.
4. Success -> ``VERIFIED`` only if the stored records pass the evidence check of
   ``app.services.verification`` (baseline, patched test run, patch identity); the outcome
   stores that evidence, and crash recovery and the PR stage re-check it, so a VERIFIED run
   without evidence is never published or restored. A passing patch without a verified
   baseline (``run_baseline=False``) ends ``FAILED (verification_unavailable)`` with outcome
   ``PASSED_UNVERIFIED_BASELINE`` and is never published. Budget exhausted ->
   ``FAILED (repair_failed: ...)``.

Exactly one ``repair_outcomes`` row is written per run that enters the loop.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal

from app.agents.retry_notice import DEFAULT_RETRY_NOTICE, load_retry_notice
from app.core.security import redact_secrets
from app.domain.enums import AttemptOutcome, PatchOutcome, RepairOutcomeKind, RunStatus
from app.domain.models import (
    AnalysisRecord,
    Attempt,
    AttemptUpdate,
    PatchRecord,
    RepairOutcome,
    Run,
    TestRecord,
)
from app.domain.testing import (
    SUCCESS_VERDICTS,
    ProjectTestRunner,
    RepairVerdict,
    TestComparison,
    TestKind,
    TestRunResult,
    TestRunStatus,
)
from app.infrastructure.database.engine import Database
from app.infrastructure.database.repositories import (
    AnalysisRecordRepository,
    PatchRecordRepository,
    RepairOutcomeRepository,
    TestRecordRepository,
)
from app.infrastructure.git.runner import GitError
from app.infrastructure.git.workspace import GitWorkspace
from app.infrastructure.storage.artifacts import ArtifactStore
from app.services.analysis_service import AnalysisHandoff
from app.services.patch_service import PatchAttemptResult, PatchStage
from app.services.repair_feedback import (
    FEEDBACK_RENDER_VERSION,
    AttemptFeedback,
    render_feedback,
)
from app.services.run_service import RunService
from app.services.stage_support import RunNoLongerActive, advance, ensure_active, finish
from app.services.testing.results import compare, decide, failure_categories
from app.services.verification import VERIFICATION_POLICY, assess_baseline, check_evidence

logger = logging.getLogger(__name__)

WorkspaceProvider = Callable[[Run], GitWorkspace]


RetryFeedback = Literal["test_feedback", "neutral_notice", "none"]


@dataclass(frozen=True, slots=True)
class RepairSettings:
    run_baseline: bool = True
    feedback_max_chars: int = 8000
    experiment_id: str | None = None
    # Only "clean" is implemented; the hook exists so a cumulative strategy can be studied later.
    workspace_strategy: str = "clean"
    # What the model receives about earlier attempts (attempt >= 2):
    # test_feedback  - rendered history (patch, rejection, test results); default, FAZ 6 behaviour
    # neutral_notice - the fixed retry notice only (retry_no_feedback strategy)
    # none           - nothing (the prompt is the same as in attempt 1)
    retry_feedback: RetryFeedback = "test_feedback"
    retry_notice_version: str = DEFAULT_RETRY_NOTICE


@dataclass(slots=True)
class _LoopState:
    started: float
    baseline: TestRunResult | None = None
    baseline_record_id: str | None = None
    reproduced: bool | None = None
    attempts_used: int = 0
    final_patch_sha: str | None = None
    verified_commit: str | None = None
    summaries: list[dict[str, Any]] | None = None


class RepairController:
    def __init__(
        self,
        *,
        run_service: RunService,
        database: Database,
        artifacts: ArtifactStore,
        patch_stage: PatchStage,
        test_runner: ProjectTestRunner,
        workspace_provider: WorkspaceProvider,
        settings: RepairSettings | None = None,
        clock: Callable[[], float] = time.perf_counter,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        on_verified: Callable[[str], object] | None = None,
    ) -> None:
        if (settings or RepairSettings()).workspace_strategy != "clean":
            raise ValueError("only the 'clean' attempt workspace strategy is implemented")
        if (settings or RepairSettings()).retry_feedback == "neutral_notice":
            load_retry_notice((settings or RepairSettings()).retry_notice_version)  # fail fast
        self._runs = run_service
        self._db = database
        self._artifacts = artifacts
        self._patch = patch_stage
        self._runner = test_runner
        self._workspace_provider = workspace_provider
        self._settings = settings or RepairSettings()
        self._clock = clock
        self._now = now
        self._on_verified = on_verified

    # ------------------------------------------------------------------ entry point
    def __call__(self, handoff: AnalysisHandoff) -> None:
        state = _LoopState(started=self._clock(), summaries=[])
        run = handoff.run
        try:
            self._loop(handoff, state)
        except RunNoLongerActive:
            self._outcome(run, state, RepairOutcomeKind.CANCELLED, "run cancelled")
            raise

    def _loop(self, handoff: AnalysisHandoff, state: _LoopState) -> None:
        run = handoff.run
        attempt = handoff.attempt
        ensure_active(self._runs, run.id)
        try:
            workspace = self._workspace_provider(run)
        except GitError as exc:
            self._fail_infra(run, attempt, state, exc.code, exc.message)
            return

        if self._settings.run_baseline and not self._baseline(run, attempt, workspace, state):
            return

        history: list[AttemptFeedback] = []
        while True:
            state.attempts_used = attempt.number
            if attempt.number > 1:
                try:
                    discarded = workspace.reset_to_base()
                except GitError as exc:
                    self._fail_infra(run, attempt, state, exc.code, exc.message)
                    return
                logger.info(
                    "clean workspace for next attempt",
                    extra={"run_id": run.id, "attempt": attempt.number, "discarded": discarded},
                )
            feedback, notice, version = self._model_feedback(
                history, attempt.number, run.max_attempts
            )
            current = replace(handoff, run=self._runs.get_run(run.id), attempt=attempt)
            result = self._patch.attempt(
                current, attempt, feedback=feedback, retry_notice=notice, feedback_version=version
            )
            self._summarise_patch(state, attempt, result)

            if result.declined:
                finish(
                    self._runs,
                    run.id,
                    RunStatus.UNSUPPORTED,
                    "model_declined_patch: " + (result.detail or "no reason given")[:300],
                )
                self._outcome(run, state, RepairOutcomeKind.MODEL_DECLINED, result.detail)
                return
            if result.infrastructure_error:
                kind = (
                    RepairOutcomeKind.PROVIDER_ERROR
                    if result.outcome is PatchOutcome.PROVIDER_ERROR
                    else RepairOutcomeKind.INFRA_ERROR
                )
                reason = f"{result.code}: {result.detail}"
                finish(self._runs, run.id, RunStatus.FAILED, reason)
                self._outcome(run, state, kind, reason, infra_code=result.code)
                return

            if result.outcome is PatchOutcome.APPLIED:
                verdict, entry = self._test(run, attempt, result, workspace, state)
                if verdict is RepairVerdict.INFRA_ERROR:
                    return
                if verdict in SUCCESS_VERDICTS:
                    self._verified(run, attempt, result, verdict, state)
                    return
                history.append(entry)
            else:
                history.append(
                    AttemptFeedback(
                        number=attempt.number,
                        patch_outcome=result.outcome.value,
                        rejection=f"{result.code}: {result.detail}",
                        diff=result.proposal.canonical_diff if result.proposal else None,
                        rationale=result.proposal.rationale if result.proposal else None,
                    )
                )

            if attempt.number >= run.max_attempts:
                last = (
                    history[-1].rejection
                    or f"tests {history[-1].test_status} ({history[-1].verdict})"
                )
                reason = f"repair_failed: max_attempts_exceeded ({run.max_attempts}); last: {last}"
                finish(self._runs, run.id, RunStatus.FAILED, redact_secrets(reason)[:900])
                self._outcome(run, state, RepairOutcomeKind.FAILED_MAX_ATTEMPTS, reason)
                return
            if self._runs.get_run(run.id).status is not RunStatus.REPAIRING:
                advance(self._runs, run.id, RunStatus.REPAIRING)
            attempt = self._runs.start_attempt(run.id, patch_format=attempt.patch_format)

    def _model_feedback(
        self, history: list[AttemptFeedback], number: int, max_attempts: int
    ) -> tuple[str | None, str | None, str | None]:
        """(test feedback, retry notice, version label) for the next patch prompt.

        The history is always collected (it also yields the final failure reason); the retry
        strategy only decides what of it reaches the model.
        """
        mode = self._settings.retry_feedback
        if mode == "test_feedback":
            text = render_feedback(history, max_chars=self._settings.feedback_max_chars) or None
            return text, None, FEEDBACK_RENDER_VERSION if text else None
        if mode == "neutral_notice" and number > 1:
            notice = load_retry_notice(self._settings.retry_notice_version)
            return (
                None,
                notice.render(attempt_number=number, max_attempts=max_attempts),
                notice.version,
            )
        return None, None, None

    # ------------------------------------------------------------------ baseline
    def _baseline(
        self, run: Run, attempt: Attempt, workspace: GitWorkspace, state: _LoopState
    ) -> bool:
        """Run the unpatched tests. Returns False if the run was finished here."""
        try:
            archive = workspace.archive(workspace.base_sha)
        except GitError as exc:
            self._fail_infra(run, attempt, state, exc.code, exc.message)
            return False
        result = self._runner.run(
            archive,
            ref=workspace.base_sha,
            label=f"{run.id}-baseline",
            cancel_check=lambda: self._runs.is_cancelled(run.id),
        )
        if result.status is TestRunStatus.CANCELLED:
            self._finish_attempt(attempt, AttemptOutcome.INCOMPLETE, "run cancelled")
            raise RunNoLongerActive
        state.baseline = result
        assessment = assess_baseline(result, expected_ref=workspace.base_sha)
        state.reproduced = (
            True
            if assessment.reproduced
            else False
            if assessment.decision == "not_reproduced"
            else None
        )
        state.baseline_record_id = self._record_test(
            run, None, None, TestKind.BASELINE, result, None, None
        )
        self._artifacts.write_json(run.id, "baseline-tests.json", result.model_dump(mode="json"))
        if assessment.decision == "not_reproduced":
            reason = (
                f"failure_not_reproduced: baseline tests {result.status.value.lower()} "
                f"({result.passed} passed, {result.total} total) in the test environment"
            )
            self._finish_attempt(attempt, AttemptOutcome.NOT_FIXABLE, reason)
            finish(self._runs, run.id, RunStatus.UNSUPPORTED, reason)
            self._outcome(run, state, RepairOutcomeKind.NOT_REPRODUCED, reason)
            return False
        if not assessment.reproduced:
            # Fail closed: no repair attempt (and no LLM patch call) on an unverifiable baseline.
            code = assessment.code or "baseline_unverifiable"
            logger.warning(
                "baseline could not be evaluated; repair not started",
                extra={"run_id": run.id, "status": result.status.value, "code": code},
            )
            self._fail_infra(run, attempt, state, code, assessment.detail)
            return False
        return True

    # ------------------------------------------------------------------ testing
    def _test(
        self,
        run: Run,
        attempt: Attempt,
        patch: PatchAttemptResult,
        workspace: GitWorkspace,
        state: _LoopState,
    ) -> tuple[RepairVerdict, AttemptFeedback]:
        assert patch.proposal is not None  # noqa: S101 - APPLIED carries a proposal
        assert patch.commit_sha is not None  # noqa: S101
        advance(self._runs, run.id, RunStatus.TESTING)
        try:
            # The tested tree must be exactly the committed patch on top of the verified base.
            head = workspace.head_sha()
            if head != patch.commit_sha:
                self._fail_infra(
                    run,
                    attempt,
                    state,
                    "workspace_identity_mismatch",
                    f"workspace HEAD {head[:12]} is not the patch commit {patch.commit_sha[:12]}",
                )
                return RepairVerdict.INFRA_ERROR, AttemptFeedback(attempt.number, "APPLIED")
            archive = workspace.archive(patch.commit_sha)
        except GitError as exc:
            self._fail_infra(run, attempt, state, exc.code, exc.message)
            return RepairVerdict.INFRA_ERROR, AttemptFeedback(attempt.number, "APPLIED")
        result = self._runner.run(
            archive,
            ref=patch.commit_sha,
            label=f"{run.id}-attempt{attempt.number}",
            cancel_check=lambda: self._runs.is_cancelled(run.id),
        )
        if result.status is TestRunStatus.CANCELLED:
            self._finish_attempt(attempt, AttemptOutcome.INCOMPLETE, "run cancelled during tests")
            raise RunNoLongerActive
        if result.source_ref != patch.commit_sha:
            # A result that cannot be tied to the tested commit is not evidence of anything.
            result = result.model_copy(
                update={
                    "status": TestRunStatus.INFRA_ERROR,
                    "infra_error_code": "test_result_identity_mismatch",
                    "infra_error_detail": (
                        f"result is for {result.source_ref[:12]!r}, "
                        f"tested commit {patch.commit_sha[:12]!r}"
                    ),
                }
            )
        comparison = compare(state.baseline if state.reproduced else None, result)
        verdict = decide(result, comparison)
        record_id = self._record_test(
            run,
            attempt,
            patch.record_id,
            TestKind.PATCHED,
            result,
            verdict,
            comparison,
            baseline_record_id=state.baseline_record_id,
        )
        summary = {
            "test_record_id": record_id,
            "status": result.status.value,
            "verdict": verdict.value,
            "total": result.total,
            "passed": result.passed,
            "failed": result.failed,
            "errors": result.errors,
            "failing": [c.nodeid for c in result.failing][:20],
        }
        self._runs.update_attempt(attempt.id, AttemptUpdate(test_result=summary))
        self._artifacts.write_json(
            run.id,
            f"attempt-{attempt.number}-tests.json",
            {
                "result": result.model_dump(mode="json"),
                "comparison": comparison.model_dump(),
                "verdict": verdict.value,
            },
        )
        assert state.summaries is not None  # noqa: S101
        state.summaries[-1].update({"test_status": result.status.value, "verdict": verdict.value})

        if verdict is RepairVerdict.INFRA_ERROR:
            code = result.infra_error_code or "test_infra_error"
            self._finish_attempt(attempt, AttemptOutcome.ERROR, f"test infrastructure: {code}")
            reason = f"test_infra_error: {code}: {result.infra_error_detail or ''}".strip()
            finish(self._runs, run.id, RunStatus.FAILED, reason[:900])
            self._outcome(run, state, RepairOutcomeKind.INFRA_ERROR, reason, infra_code=code)
            return verdict, AttemptFeedback(attempt.number, "APPLIED")
        entry = AttemptFeedback.from_test(
            attempt.number,
            diff=patch.proposal.canonical_diff,
            rationale=patch.proposal.rationale,
            result=result,
            verdict=verdict.value,
            comparison=comparison,
        )
        if verdict not in SUCCESS_VERDICTS:
            self._finish_attempt(attempt, AttemptOutcome.TESTS_FAILED, f"verdict {verdict.value}")
        return verdict, entry

    def _verified(
        self,
        run: Run,
        attempt: Attempt,
        patch: PatchAttemptResult,
        verdict: RepairVerdict,
        state: _LoopState,
    ) -> None:
        self._finish_attempt(attempt, AttemptOutcome.TESTS_PASSED, None)
        state.final_patch_sha = patch.proposal.patch_sha256 if patch.proposal else None
        if verdict is not RepairVerdict.VERIFIED:
            # Tests pass but the baseline was never verified (only possible with
            # run_baseline=False): recorded, never VERIFIED, never published.
            reason = "verification_unavailable: tests pass but no verified baseline exists"
            finish(self._runs, run.id, RunStatus.FAILED, reason)
            self._outcome(run, state, RepairOutcomeKind.PASSED_UNVERIFIED_BASELINE, reason)
            return
        with self._db.session() as session:
            patches = PatchRecordRepository(session).list_records(run_id=run.id)
            tests = TestRecordRepository(session).list_records(run_id=run.id)
        check = check_evidence(
            self._runs.get_run(run.id),
            patches,
            tests,
            commit_sha=patch.commit_sha,
            patch_sha256=state.final_patch_sha,
        )
        if not check.ok:
            code = f"verification_evidence_invalid:{check.code}"
            self._fail_infra(run, attempt, state, code, check.detail)
            return
        state.verified_commit = patch.commit_sha
        # Status first (a concurrent cancel wins and raises here, so a cancelled run never gets
        # a VERIFIED outcome), then the outcome with its evidence. A crash in between leaves a
        # VERIFIED run without outcome: crash recovery fails it and the PR stage refuses it,
        # because both re-check the stored evidence.
        advance(self._runs, run.id, RunStatus.VERIFIED)
        self._outcome(run, state, RepairOutcomeKind.VERIFIED, None, evidence=check.evidence)
        logger.info(
            "repair verified by tests",
            extra={"run_id": run.id, "attempt": attempt.number, "verdict": verdict.value},
        )
        if self._on_verified is not None:
            try:
                self._on_verified(run.id)  # PR stage (idempotent, records its own failures)
            except Exception:
                # The run stays VERIFIED and is reconciled later; never undo a verified repair.
                logger.exception("pull request stage failed", extra={"run_id": run.id})

    # ------------------------------------------------------------------ records
    def _summarise_patch(
        self, state: _LoopState, attempt: Attempt, result: PatchAttemptResult
    ) -> None:
        assert state.summaries is not None  # noqa: S101
        state.summaries.append(
            {
                "attempt": attempt.number,
                "patch_outcome": result.outcome.value,
                "code": result.code,
                "patch_sha256": result.proposal.patch_sha256 if result.proposal else None,
                "patch_record_id": result.record_id,
            }
        )
        if result.proposal is not None:
            state.final_patch_sha = result.proposal.patch_sha256

    def _record_test(
        self,
        run: Run,
        attempt: Attempt | None,
        patch_record_id: str | None,
        kind: TestKind,
        result: TestRunResult,
        verdict: RepairVerdict | None,
        comparison: TestComparison | None,
        baseline_record_id: str | None = None,
    ) -> str:
        env = result.environment
        install = result.install
        record = TestRecord(
            id=uuid.uuid4().hex,
            run_id=run.id,
            attempt_id=attempt.id if attempt else None,
            attempt_number=attempt.number if attempt else None,
            patch_record_id=patch_record_id,
            baseline_record_id=baseline_record_id,
            experiment_id=self._settings.experiment_id,
            created_at=self._now(),
            kind=kind,
            status=result.status,
            verdict=verdict,
            source_ref=result.source_ref[:64],
            exit_code=result.exit_code,
            timed_out=result.timed_out,
            collected=result.collected,
            total=result.total,
            passed=result.passed,
            failed=result.failed,
            errors=result.errors,
            skipped=result.skipped,
            xfailed=result.xfailed,
            xpassed=result.xpassed,
            duration_ms=result.duration_ms
            or (result.test_phase.duration_ms if result.test_phase else None),
            install_status=install.status if install else None,
            install_duration_ms=install.duration_ms if install else None,
            install_exit_code=install.exit_code if install else None,
            infra_error_code=result.infra_error_code,
            infra_error_detail=redact_secrets(result.infra_error_detail or "")[:1000] or None,
            runner=env.runner if env else self._runner.name,
            image=env.image if env else None,
            image_id=env.image_id if env else None,
            image_digest=env.image_digest if env else None,
            python_version=env.python_version if env else None,
            pytest_version=env.pytest_version if env else None,
            install_network=env.install_network if env else None,
            dependencies_sha256=env.dependencies_sha256 if env else None,
            dependencies=env.dependencies if env else None,
            limits=env.limits if env else None,
            peak_memory_bytes=result.peak_memory_bytes,
            max_cpu_percent=result.max_cpu_percent,
            cgroup_memory_peak_bytes=result.cgroup_memory_peak_bytes,
            cgroup_cpu_usage_usec=result.cgroup_cpu_usage_usec,
            failure_categories=failure_categories(result),
            failed_tests=[
                {
                    "nodeid": c.nodeid,
                    "outcome": c.outcome,
                    "exception_type": c.exception_type,
                    "message": redact_secrets(c.message or "")[:500],
                }
                for c in result.failing[:50]
            ],
            comparison=comparison.model_dump() if comparison else None,
            output_tail=redact_secrets(
                (result.test_phase.output_tail if result.test_phase else "") or ""
            )[-4000:]
            or None,
        )
        with self._db.session() as session:
            TestRecordRepository(session).add(record)
        return record.id

    def _outcome(
        self,
        run: Run,
        state: _LoopState,
        kind: RepairOutcomeKind,
        reason: str | None,
        *,
        infra_code: str | None = None,
        evidence: dict[str, Any] | None = None,
    ) -> None:
        with self._db.session() as session:
            repo = RepairOutcomeRepository(session)
            if repo.get_for_run(run.id) is not None:
                return
            analyses = AnalysisRecordRepository(session).list_records(run_id=run.id)
            patches = PatchRecordRepository(session).list_records(run_id=run.id)
            tests = TestRecordRepository(session).list_records(run_id=run.id)
            steps: list[AnalysisRecord | PatchRecord] = [*analyses, *patches]
            calls = sum(s.llm_calls for s in steps)
            latency = sum(s.llm_latency_ms or 0 for s in steps)
            called = [s for s in steps if s.llm_calls]
            provider_tokens = bool(called) and all(s.token_source == "provider" for s in called)
            current = self._runs.get_run(run.id)
            total_ms = (
                round((self._now() - current.started_at).total_seconds() * 1000)
                if current.started_at
                else None
            )
            successful = kind in (
                RepairOutcomeKind.VERIFIED,
                RepairOutcomeKind.PASSED_UNVERIFIED_BASELINE,
            )
            repo.add(
                RepairOutcome(
                    id=uuid.uuid4().hex,
                    run_id=run.id,
                    experiment_id=self._settings.experiment_id,
                    created_at=self._now(),
                    outcome=kind,
                    error_category=current.error_type,
                    provider=patches[-1].provider
                    if patches
                    else (analyses[-1].provider if analyses else None),
                    model=patches[-1].model
                    if patches
                    else (analyses[-1].model if analyses else None),
                    patch_format=self._patch.patch_format,  # configured, even if no patch ran
                    analysis_prompt_version=analyses[-1].prompt_version if analyses else None,
                    patch_prompt_version=self._patch.prompt_version,
                    patch_prompt_sha256=self._patch.prompt_sha256,
                    max_attempts=current.max_attempts,
                    attempts_used=state.attempts_used,
                    attempts_to_success=state.attempts_used if successful else None,
                    baseline_status=state.baseline.status.value if state.baseline else None,
                    baseline_reproduced=state.reproduced,
                    total_repair_ms=total_ms,
                    loop_ms=max(0, round((self._clock() - state.started) * 1000)),
                    total_test_ms=sum(
                        (t.duration_ms or 0) + (t.install_duration_ms or 0) for t in tests
                    ),
                    total_llm_calls=calls,
                    total_llm_latency_ms=latency if calls else None,
                    total_input_tokens=sum(s.input_tokens or 0 for s in called)
                    if provider_tokens
                    else None,
                    total_output_tokens=sum(s.output_tokens or 0 for s in called)
                    if provider_tokens
                    else None,
                    token_source="provider" if provider_tokens else "unavailable",
                    final_patch_sha256=state.final_patch_sha,
                    verified_commit_sha=state.verified_commit if successful else None,
                    failure_reason=redact_secrets(reason)[:1000] if reason else None,
                    infra_error_code=infra_code,
                    attempt_summaries=state.summaries,
                    verification_policy=VERIFICATION_POLICY,
                    verification_evidence=evidence,
                )
            )
        logger.info("repair outcome recorded", extra={"run_id": run.id, "outcome": kind.value})

    # ------------------------------------------------------------------ helpers
    def _fail_infra(
        self, run: Run, attempt: Attempt, state: _LoopState, code: str, detail: str
    ) -> None:
        self._finish_attempt(attempt, AttemptOutcome.ERROR, f"{code}: {detail}")
        finish(self._runs, run.id, RunStatus.FAILED, f"{code}: {detail}")
        self._outcome(
            run, state, RepairOutcomeKind.INFRA_ERROR, f"{code}: {detail}", infra_code=code
        )

    def _finish_attempt(
        self, attempt: Attempt, result: AttemptOutcome, message: str | None
    ) -> None:
        current = next(
            (a for a in self._runs.list_attempts(attempt.run_id) if a.id == attempt.id), None
        )
        if current is not None and current.outcome is not AttemptOutcome.PENDING:
            return  # already finished (e.g. by the patch stage)
        self._runs.finish_attempt(attempt.id, AttemptUpdate(outcome=result, error_message=message))


__all__ = ["RepairController", "RepairSettings"]
