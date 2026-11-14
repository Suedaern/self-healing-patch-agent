"""Liveness (``/health``) and readiness (``/ready``) probes.

* ``/health`` answers whether the process is alive. It has no dependencies, so a database
  outage does not make an orchestrator restart a healthy process.
* ``/ready`` answers whether the service can accept work: database reachable and the
  background worker running. It returns 503 otherwise.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from starlette.concurrency import run_in_threadpool

from app import __version__
from app.api.dependencies import get_database, get_job_queue
from app.api.schemas import ComponentStatus, HealthResponse, ReadinessResponse
from app.infrastructure.database.engine import Database
from app.workers.queue import JobQueue

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse, summary="Liveness probe")
async def health() -> HealthResponse:
    return HealthResponse(version=__version__)


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    summary="Readiness probe",
    responses={503: {"model": ReadinessResponse, "description": "A dependency is not ready"}},
)
async def ready(
    response: Response,
    database: Annotated[Database, Depends(get_database)],
    queue: Annotated[JobQueue, Depends(get_job_queue)],
) -> ReadinessResponse:
    db_ok = await run_in_threadpool(database.ping)
    components = [
        ComponentStatus(name="database", ok=db_ok, detail=None if db_ok else "unreachable"),
        ComponentStatus(
            name="job_queue",
            ok=queue.is_running,
            detail=f"pending={queue.pending()}" if queue.is_running else "not running",
        ),
    ]
    is_ready = all(c.ok for c in components)
    if not is_ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadinessResponse(status="ready" if is_ready else "not_ready", components=components)
