"""Ports the pipeline depends on. Infrastructure adapters implement these protocols."""

from __future__ import annotations

from typing import Protocol

from app.domain.ci import WorkflowJob, WorkflowRunInfo


class CIGateway(Protocol):
    """Read access to the CI provider needed by the validation and log-ingestion stages."""

    def get_workflow_run(self, run_id: int) -> WorkflowRunInfo: ...

    def list_run_jobs(self, run_id: int) -> list[WorkflowJob]: ...

    def download_run_logs(self, run_id: int) -> bytes: ...

    def close(self) -> None: ...
