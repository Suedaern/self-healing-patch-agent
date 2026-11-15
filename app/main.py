"""FastAPI application factory and lifecycle wiring."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool

from app import __version__
from app.api.errors import install_error_handlers, install_request_id_middleware
from app.api.routes import health, webhooks
from app.api.schemas import ErrorResponse
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.core.security import register_secrets
from app.domain.models import Run
from app.domain.source import SourceProvider
from app.infrastructure.database.engine import Database
from app.infrastructure.github.factory import build_github_client
from app.infrastructure.source.providers import GitHubContentSource
from app.infrastructure.storage.artifacts import ArtifactStore
from app.llm.factory import LLMProviderFactory, build_llm_provider
from app.services.analysis_service import AnalysisSettings, AnalysisStage, SourceFactory
from app.services.context_builder import ContextBudget, ContextBuilder
from app.services.log_analyzer import LogAnalyzer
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


def github_source_factory(settings: Settings) -> SourceFactory:
    """Repository sources read through the Contents API at the run's exact commit."""

    @contextmanager
    def factory(run: Run) -> Iterator[SourceProvider]:
        client = build_github_client(settings)
        try:
            yield GitHubContentSource(
                client, run.head_sha or "HEAD", max_file_bytes=settings.context_max_file_bytes
            )
        finally:
            client.close()

    return factory


def build_analysis_stage(
    settings: Settings,
    *,
    run_service: RunService,
    database: Database,
    artifacts: ArtifactStore,
    llm_provider_factory: LLMProviderFactory | None = None,
    source_factory: SourceFactory | None = None,
) -> AnalysisStage:
    return AnalysisStage(
        run_service=run_service,
        database=database,
        artifacts=artifacts,
        source_factory=source_factory or github_source_factory(settings),
        provider_factory=llm_provider_factory or (lambda: build_llm_provider(settings)),
        analyzer=LogAnalyzer(excerpt_max_chars=settings.log_excerpt_max_chars),
        context_builder=ContextBuilder(
            ContextBudget(
                window_lines=settings.context_window_lines,
                max_file_bytes=settings.context_max_file_bytes,
                max_snippet_chars=settings.context_max_snippet_chars,
                max_files=settings.context_max_files,
                max_tokens=settings.context_max_tokens,
            )
        ),
        settings=AnalysisSettings(
            prompt_version=settings.prompt_version,
            analyze_unknown_errors=settings.analyze_unknown_errors,
            allow_test_modification=settings.allow_test_modification,
            json_repair_attempts=settings.llm_json_repair_attempts,
            review_threshold=settings.analysis_review_confidence_threshold,
            patch_format=settings.patch_format,
            experiment_id=settings.experiment_id,
        ),
    )


def create_app(
    settings: Settings | None = None,
    *,
    job_queue: JobQueue | None = None,
    ci_gateway_factory: CIGatewayFactory | None = None,
    llm_provider_factory: LLMProviderFactory | None = None,
    source_factory: SourceFactory | None = None,
) -> FastAPI:
    """Build the application. Tests inject settings, queue, CI gateway, LLM and sources."""
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_format.value)
    register_secrets(settings.secret_values())

    database = Database(settings.database_url)
    run_service = RunService(database)
    resolved_settings = settings
    artifacts = ArtifactStore(settings.artifacts_dir)
    analysis_stage = build_analysis_stage(
        settings,
        run_service=run_service,
        database=database,
        artifacts=artifacts,
        llm_provider_factory=llm_provider_factory,
        source_factory=source_factory,
    )
    pipeline = RepairPipeline(
        run_service=run_service,
        gateway_factory=ci_gateway_factory or (lambda: build_github_client(resolved_settings)),
        artifacts=artifacts,
        archive_limits=archive_limits_from(settings),
        analysis_stage=analysis_stage,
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
