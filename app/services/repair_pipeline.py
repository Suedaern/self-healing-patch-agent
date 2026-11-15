"""Background repair pipeline executed by the job queue.

Phase 2 implements the first two stages:

* ``VALIDATING``: re-read the workflow run from GitHub and drop stale events (the run was
  re-run, is no longer failed, or points to another commit).
* ``FETCHING_CONTEXT``: list failed jobs, download the log archive, parse it safely and store
  structured, redacted logs as a run artifact.

The analysis stage is injected (phase 3). Without it the run ends as ``FAILED`` with an
explicit ``analysis_unavailable`` reason, so no run is ever left in a non-terminal state.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from contextlib import closing

from app.core.exceptions import ConflictError, NotFoundError
from app.core.security import redact_secrets
from app.domain import state_machine
from app.domain.ci import WorkflowLogs, WorkflowRunInfo
from app.domain.enums import RunStatus
from app.domain.interfaces import CIGateway
from app.domain.models import Run
from app.infrastructure.github.errors import GitHubError
from app.infrastructure.storage.artifacts import ArtifactStore
from app.services.log_archive import ArchiveLimits, LogArchiveError, parse_workflow_logs
from app.services.run_service import RunService
from app.workers.queue import JobHandler, RepairJob

logger = logging.getLogger(__name__)

LOGS_ARTIFACT = "workflow_logs.json"
CIGatewayFactory = Callable[[], CIGateway]
AnalysisStage = Callable[[Run, WorkflowLogs], None]


class _RunNoLongerActive(Exception):  # noqa: N818 - internal control flow
    """The run was cancelled (or otherwise finished) concurrently; stop quietly."""


class RepairPipeline:
    def __init__(
        self,
        *,
        run_service: RunService,
        gateway_factory: CIGatewayFactory,
        artifacts: ArtifactStore,
        archive_limits: ArchiveLimits | None = None,
        analysis_stage: AnalysisStage | None = None,
    ) -> None:
        self._runs = run_service
        self._gateway_factory = gateway_factory
        self._artifacts = artifacts
        self._limits = archive_limits or ArchiveLimits()
        self._analysis_stage = analysis_stage

    def run(self, run_id: str) -> None:
        """Process one run. Never raises: every failure ends in a terminal run status."""
        try:
            run = self._runs.get_run(run_id)
        except NotFoundError:
            logger.error("queued run does not exist", extra={"run_id": run_id})
            return
        if run.status is not RunStatus.RECEIVED:
            logger.warning(
                "skipping run that is not in RECEIVED",
                extra={"run_id": run_id, "status": run.status},
            )
            return

        try:
            logs = self._ingest(run)
            if logs is None:
                return
            if self._analysis_stage is None:
                self._finish(
                    run_id,
                    RunStatus.FAILED,
                    "analysis_unavailable: log analysis stage is not implemented yet",
                )
                return
            self._analysis_stage(run, logs)
        except _RunNoLongerActive:
            logger.info("run stopped: no longer active", extra={"run_id": run_id})
        except GitHubError as exc:
            self._finish(run_id, RunStatus.FAILED, f"{exc.code}: {exc.message}")
        except LogArchiveError as exc:
            self._finish(run_id, RunStatus.FAILED, f"{exc.code}: {exc}")
        except Exception:
            logger.exception("unexpected pipeline error", extra={"run_id": run_id})
            self._finish(run_id, RunStatus.FAILED, "internal_error: unexpected pipeline error")

    # ------------------------------------------------------------------ stages
    def _ingest(self, run: Run) -> WorkflowLogs | None:
        with closing(self._gateway_factory()) as gateway:
            self._advance(run.id, RunStatus.VALIDATING)
            info = gateway.get_workflow_run(run.workflow_run_id)
            stale = self._stale_reason(run, info)
            if stale is not None:
                self._finish(run.id, RunStatus.UNSUPPORTED, stale)
                return None

            self._advance(run.id, RunStatus.FETCHING_CONTEXT)
            jobs = gateway.list_run_jobs(run.workflow_run_id)
            archive = gateway.download_run_logs(run.workflow_run_id)

        logs = parse_workflow_logs(
            archive, workflow_run_id=run.workflow_run_id, jobs=jobs, limits=self._limits
        )
        self._artifacts.write_json(run.id, LOGS_ARTIFACT, logs.model_dump(mode="json"))
        logger.info(
            "workflow logs ingested",
            extra={
                "run_id": run.id,
                "jobs": len(logs.jobs),
                "failed_jobs": len(logs.failed_jobs),
                "matched_failed_jobs": logs.matched_failed_jobs,
                "archive_bytes": logs.archive_bytes,
                "uncompressed_bytes": logs.uncompressed_bytes,
            },
        )
        return logs

    @staticmethod
    def _stale_reason(run: Run, info: WorkflowRunInfo) -> str | None:
        if info.run_attempt > run.workflow_run_attempt:
            return f"stale_event: workflow run was re-run (attempt {info.run_attempt})"
        if not info.is_failed:
            return (
                "stale_event: workflow run is no longer failed "
                f"(status={info.status}, conclusion={info.conclusion})"
            )
        if run.head_sha and info.head_sha != run.head_sha:
            return "stale_event: workflow run head commit differs from the webhook event"
        return None

    # ------------------------------------------------------------------ helpers
    def _advance(self, run_id: str, target: RunStatus) -> None:
        try:
            self._runs.transition(run_id, target)
        except ConflictError as exc:
            if state_machine.is_terminal(self._runs.get_run(run_id).status):
                raise _RunNoLongerActive from exc
            raise

    def _finish(self, run_id: str, target: RunStatus, reason: str) -> None:
        reason = redact_secrets(reason)[:1000]
        try:
            self._runs.transition(run_id, target, reason=reason)
        except ConflictError:
            # Already terminal (e.g. cancelled meanwhile): keep the existing outcome.
            logger.info(
                "run already finished; not overriding",
                extra={"run_id": run_id, "wanted": target.value, "reason": reason},
            )


def make_job_handler(pipeline: RepairPipeline) -> JobHandler:
    """Adapt the synchronous pipeline to the async job queue (runs in a worker thread)."""

    async def handle(job: RepairJob) -> None:
        await asyncio.to_thread(pipeline.run, job.run_id)

    return handle
