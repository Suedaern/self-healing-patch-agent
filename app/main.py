"""FastAPI application factory and lifecycle wiring."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool

from app import __version__
from app.api.errors import install_error_handlers, install_request_id_middleware
from app.api.routes import health, webhooks
from app.api.schemas import ErrorResponse
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.core.security import register_secrets
from app.infrastructure.database.engine import Database
from app.infrastructure.github.factory import build_github_client
from app.infrastructure.storage.artifacts import ArtifactStore
from app.services.log_archive import ArchiveLimits
from app.services.repair_pipeline import CIGatewayFactory, RepairPipeline, make_job_handler
from app.services.run_service import RunService
from app.services.webhook_service import WebhookService
from app.workers.queue import InProcessJobQueue, JobQueue

logger = logging.getLogger(__name__)


def archive_limits_from(settings: Settings) -> ArchiveLimits:
    return ArchiveLimits(
        max_archive_bytes=settings.log_archive_max_bytes,
        max_total_uncompressed_bytes=settings.log_max_uncompressed_bytes,
        max_entry_bytes=settings.log_max_entry_bytes,
        max_entries=settings.log_max_entries,
        max_compression_ratio=settings.log_max_compression_ratio,
    )


def create_app(
    settings: Settings | None = None,
    *,
    job_queue: JobQueue | None = None,
    ci_gateway_factory: CIGatewayFactory | None = None,
) -> FastAPI:
    """Build the application. Tests inject ``settings``, ``job_queue`` or a CI gateway."""
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_format.value)
    register_secrets(settings.secret_values())

    database = Database(settings.database_url)
    run_service = RunService(database)
    resolved_settings = settings
    pipeline = RepairPipeline(
        run_service=run_service,
        gateway_factory=ci_gateway_factory or (lambda: build_github_client(resolved_settings)),
        artifacts=ArtifactStore(settings.artifacts_dir),
        archive_limits=archive_limits_from(settings),
    )
    queue: JobQueue = job_queue or InProcessJobQueue(
        make_job_handler(pipeline),
        maxsize=settings.job_queue_maxsize,
        concurrency=settings.job_worker_concurrency,
    )
    webhook_service = WebhookService(
        settings=settings, database=database, run_service=run_service, job_queue=queue
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await run_in_threadpool(database.create_schema)
        recovered = await run_in_threadpool(run_service.recover_interrupted_runs)
        await queue.start()
        logger.info(
            "service started",
            extra={"env": settings.app_env.value, "recovered_runs": recovered},
        )
        try:
            yield
        finally:
            await queue.stop()
            database.dispose()
            logger.info("service stopped")

    app = FastAPI(
        title="Self-Healing Patch Agent",
        version=__version__,
        description=(
            "Analyzes failed GitHub Actions runs, generates LLM patches, validates them in an "
            "isolated Docker environment and opens pull requests for human review. "
            "It never merges."
        ),
        lifespan=lifespan,
        responses={500: {"model": ErrorResponse}},
    )
    app.state.settings = settings
    app.state.database = database
    app.state.run_service = run_service
    app.state.job_queue = queue
    app.state.pipeline = pipeline
    app.state.webhook_service = webhook_service

    install_request_id_middleware(app)
    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(webhooks.router)
    return app


def run() -> None:  # pragma: no cover - thin CLI wrapper
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "app.main:create_app",
        factory=True,
        host=settings.app_host,
        port=settings.app_port,
        log_config=None,
    )


if __name__ == "__main__":  # pragma: no cover
    run()
