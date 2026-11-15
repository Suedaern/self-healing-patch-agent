"""Run management API (``X-API-Key`` required; disabled when ADMIN_API_KEY is unset).

* ``GET  /runs/{id}``               run status, retry chain and PR publication state
* ``POST /runs/{id}/retry``         new run linked with ``retry_of`` (idempotent: 201 / 200)
* ``POST /runs/{id}/cancel``        cancel a non-terminal run (idempotent)
* ``POST /runs/{id}/pull-request``  (re)queue the idempotent PR stage for a VERIFIED run
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request, Response, status
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from app.api.dependencies import get_database, get_run_service, require_admin_api_key
from app.api.schemas import ErrorResponse
from app.core.exceptions import ConflictError, ServiceUnavailableError
from app.domain.enums import RunStatus
from app.domain.models import Run
from app.infrastructure.database.engine import Database
from app.infrastructure.database.repositories import PullRequestOperationRepository
from app.services.run_actions import RunActions
from app.services.run_service import RunService
from app.workers.queue import JobQueue, RepairJob

router = APIRouter(
    prefix="/runs",
    tags=["runs"],
    dependencies=[Depends(require_admin_api_key)],
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)

RunId = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,64}$")]


class PullRequestSummary(BaseModel):
    state: str
    branch: str
    pr_url: str | None
    pr_number: int | None
    draft: bool | None
    failure_code: str | None
    run_cancelled: bool


class RunResponse(BaseModel):
    id: str
    status: RunStatus
    repository: str
    workflow_run_id: int
    head_sha: str | None
    failure_reason: str | None
    attempts_count: int
    max_attempts: int
    branch_name: str | None
    pr_url: str | None
    retry_of: str | None
    retry_root: str | None
    retry_number: int
    created_at: datetime
    finished_at: datetime | None
    pull_request: PullRequestSummary | None = None


class RunActionResponse(BaseModel):
    run: RunResponse
    changed: bool


def _actions(request: Request) -> RunActions:
    actions: RunActions = request.app.state.run_actions
    return actions


def _response(run: Run, database: Database) -> RunResponse:
    with database.session() as session:
        op = PullRequestOperationRepository(session).get_for_run(run.id)
    summary = (
        PullRequestSummary(
            state=op.state.value,
            branch=op.branch_name,
            pr_url=op.pr_url,
            pr_number=op.pr_number,
            draft=op.pr_draft,
            failure_code=op.failure_code,
            run_cancelled=op.run_cancelled,
        )
        if op
        else None
    )
    return RunResponse(
        id=run.id,
        status=run.status,
        repository=run.repository,
        workflow_run_id=run.workflow_run_id,
        head_sha=run.head_sha,
        failure_reason=run.failure_reason,
        attempts_count=run.attempts_count,
        max_attempts=run.max_attempts,
        branch_name=run.branch_name,
        pr_url=run.pr_url,
        retry_of=run.retry_of,
        retry_root=run.retry_root,
        retry_number=run.retry_number,
        created_at=run.created_at,
        finished_at=run.finished_at,
        pull_request=summary,
    )


@router.get("/{run_id}", response_model=RunResponse)
async def get_run(
    run_id: RunId,
    runs: Annotated[RunService, Depends(get_run_service)],
    database: Annotated[Database, Depends(get_database)],
) -> RunResponse:
    run = await run_in_threadpool(runs.get_run, run_id)
    return await run_in_threadpool(_response, run, database)


@router.post(
    "/{run_id}/retry",
    response_model=RunActionResponse,
    status_code=status.HTTP_201_CREATED,
    responses={200: {"model": RunActionResponse, "description": "already retried"}},
)
async def retry_run(
    run_id: RunId,
    response: Response,
    actions: Annotated[RunActions, Depends(_actions)],
    database: Annotated[Database, Depends(get_database)],
) -> RunActionResponse:
    result = await run_in_threadpool(actions.retry, run_id)
    if not result.created:
        response.status_code = status.HTTP_200_OK
    run = await run_in_threadpool(_response, result.run, database)
    return RunActionResponse(run=run, changed=result.created)


@router.post("/{run_id}/cancel", response_model=RunActionResponse)
async def cancel_run(
    run_id: RunId,
    actions: Annotated[RunActions, Depends(_actions)],
    database: Annotated[Database, Depends(get_database)],
) -> RunActionResponse:
    result = await run_in_threadpool(actions.cancel, run_id)
    run = await run_in_threadpool(_response, result.run, database)
    return RunActionResponse(run=run, changed=result.changed)


@router.post(
    "/{run_id}/pull-request",
    response_model=RunResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def publish_pull_request(
    run_id: RunId,
    request: Request,
    runs: Annotated[RunService, Depends(get_run_service)],
    database: Annotated[Database, Depends(get_database)],
) -> RunResponse:
    if request.app.state.pull_request_stage is None:
        raise ServiceUnavailableError("pull request creation is disabled (PR_ENABLED=false)")
    run = await run_in_threadpool(runs.get_run, run_id)
    if run.status is not RunStatus.VERIFIED:
        raise ConflictError(
            f"run is {run.status.value}; a pull request can only be created for VERIFIED runs"
        )
    queue: JobQueue = request.app.state.job_queue
    queue.enqueue(RepairJob(run.id, kind="pull_request"))
    return await run_in_threadpool(_response, run, database)
