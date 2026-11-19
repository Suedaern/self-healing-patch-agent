"""FastAPI application factory and lifecycle wiring."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool

from app import __version__
from app.api.errors import install_error_handlers, install_request_id_middleware
from app.api.routes import health, runs, webhooks
from app.api.schemas import ErrorResponse
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.core.security import register_secrets
from app.domain.enums import RunStatus
from app.domain.interfaces import BranchPublisher, PullRequestGateway
from app.domain.models import Run
from app.domain.source import SourceProvider
from app.domain.testing import ProjectTestRunner, check_runner_health
from app.infrastructure.database.engine import Database
from app.infrastructure.database.migrator import upgrade_database
from app.infrastructure.docker.test_runner import DockerRunnerConfig, DockerTestRunner
from app.infrastructure.git.publisher import GitBranchPublisher
from app.infrastructure.git.runner import GitRunner
from app.infrastructure.git.workspace import GitWorkspace, WorkspaceManager, github_clone_source
from app.infrastructure.github.factory import build_github_client, build_token_provider
from app.infrastructure.source.providers import GitHubContentSource, LocalRepositorySource
from app.infrastructure.storage.artifacts import ArtifactStore
from app.llm.factory import LLMProviderFactory, build_llm_provider
from app.services.analysis_service import AnalysisSettings, AnalysisStage, SourceFactory
from app.services.analysis_service import PatchStage as PatchStageCallable
from app.services.context_builder import ContextBudget, ContextBuilder
from app.services.log_analyzer import LogAnalyzer
from app.services.log_archive import ArchiveLimits
from app.services.patch_service import PatchSettings, PatchStage
from app.services.patching.validator import PatchPolicy
from app.services.prompt_budget import PromptBudget
from app.services.pull_requests.stage import (
    GatewayFactory,
    PullRequestSettings,
    PullRequestStage,
)
from app.services.repair_controller import RepairController, RepairSettings
from app.services.repair_pipeline import CIGatewayFactory, RepairPipeline, make_job_handler
from app.services.run_actions import RunActions
from app.services.run_service import RunService
from app.services.token_counter import BpeTokenizer, load_context_tokenizer
from app.services.webhook_service import WebhookService
from app.workers.queue import InProcessJobQueue, JobQueue, RepairJob

logger = logging.getLogger(__name__)


def archive_limits_from(settings: Settings) -> ArchiveLimits:
    return ArchiveLimits(
        max_archive_bytes=settings.log_archive_max_bytes,
        max_total_uncompressed_bytes=settings.log_max_uncompressed_bytes,
        max_entry_bytes=settings.log_max_entry_bytes,
        max_entries=settings.log_max_entries,
        max_compression_ratio=settings.log_max_compression_ratio,
    )


def build_workspace_manager(settings: Settings) -> WorkspaceManager:
    root = Path(settings.workspaces_dir)
    token = settings.github_token.get_secret_value() if settings.github_token else None
    return WorkspaceManager(
        root=root,
        runner_factory=lambda: GitRunner(
            sandbox_dir=root / ".sandbox", timeout_seconds=settings.git_timeout_seconds
        ),
        source_for=lambda repository: github_clone_source(
            repository, token, clone_url=settings.git_clone_url
        ),
    )


def prepare_workspace(manager: WorkspaceManager, run: Run) -> GitWorkspace:
    return manager.prepare(run.id, run.head_sha or "", run.repository)


def workspace_source_factory(manager: WorkspaceManager, settings: Settings) -> SourceFactory:
    """Analysis reads sources from the run's isolated clone at the failing commit."""

    @contextmanager
    def factory(run: Run) -> Iterator[SourceProvider]:
        workspace = prepare_workspace(manager, run)
        yield LocalRepositorySource(workspace.path, max_file_bytes=settings.context_max_file_bytes)

    return factory


def github_source_factory(settings: Settings) -> SourceFactory:
    """Alternative: sources read through the Contents API at the run's exact commit."""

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


def build_prompt_budget(settings: Settings) -> PromptBudget | None:
    """prompt-budget-v1 for the product pipeline; fails at startup (never silently off) when
    the budget is requested but the exact tokenizer cannot be loaded."""
    if settings.prompt_budget_num_ctx is None:
        return None
    if not settings.context_tokenizer_gguf:
        raise ValueError("PROMPT_BUDGET_NUM_CTX requires CONTEXT_TOKENIZER_GGUF")
    counter = BpeTokenizer.from_gguf(settings.context_tokenizer_gguf)
    return PromptBudget(
        counter,
        num_ctx=settings.prompt_budget_num_ctx,
        reserve_output=settings.prompt_budget_reserve_output,
    )


def build_patch_stage(
    settings: Settings,
    *,
    run_service: RunService,
    database: Database,
    artifacts: ArtifactStore,
    manager: WorkspaceManager,
    llm_provider_factory: LLMProviderFactory | None = None,
) -> PatchStage:
    return PatchStage(
        run_service=run_service,
        database=database,
        artifacts=artifacts,
        workspace_provider=lambda run: prepare_workspace(manager, run),
        provider_factory=llm_provider_factory or (lambda: build_llm_provider(settings)),
        settings=PatchSettings(
            patch_format=settings.patch_format,
            prompt_version=settings.patch_prompt_version,
            json_repair_attempts=settings.llm_json_repair_attempts,
            max_context_chars=settings.patch_context_max_chars,
            policy=PatchPolicy(
                max_files=settings.patch_max_files,
                max_changed_lines=settings.patch_max_changed_lines,
                max_patch_bytes=settings.patch_max_bytes,
                allow_test_modification=settings.allow_test_modification,
            ),
            author_name=settings.git_author_name,
            author_email=settings.git_author_email,
            experiment_id=settings.experiment_id,
            apply_policy=settings.patch_apply_policy,
        ),
        prompt_budget=build_prompt_budget(settings),
    )


def build_test_runner(settings: Settings) -> DockerTestRunner | None:
    if settings.test_runner == "none":
        return None
    return DockerTestRunner(
        DockerRunnerConfig(
            image=settings.docker_image,
            memory=settings.docker_memory_limit,
            cpus=settings.docker_cpu_limit,
            pids_limit=settings.docker_pids_limit,
            tmpfs_size=settings.docker_tmpfs_size,
            file_size_limit_bytes=settings.docker_file_size_limit_bytes,
            nofile_limit=settings.docker_nofile_limit,
            test_timeout_seconds=settings.test_timeout_seconds,
            install_timeout_seconds=settings.test_install_timeout_seconds,
            install_network=settings.test_install_network,
            pip_index_url=settings.test_pip_index_url,
            requirements_files=tuple(settings.test_requirements_files),
            pytest_args=tuple(settings.test_pytest_args),
            collect_stats=settings.test_collect_stats,
        )
    )


def build_branch_publisher(settings: Settings) -> BranchPublisher:
    """Real ``git push`` of the verified commit; the token is fetched at push time and passed
    as an HTTP header scoped to the GitHub host (never in URL, argv or git config)."""
    root = Path(settings.workspaces_dir)
    url = settings.git_push_url or (
        f"{settings.github_web_url.rstrip('/')}/{settings.github_repository}.git"
    )
    provider = build_token_provider(settings)

    def auth_env() -> dict[str, str] | None:
        source = github_clone_source(
            settings.github_repository,
            provider.token(),
            clone_url=url,
            web_url=settings.github_web_url,
        )
        return dict(source.auth_env) if source.auth_env else None

    return GitBranchPublisher(
        runner_factory=lambda: GitRunner(
            sandbox_dir=root / ".sandbox", timeout_seconds=settings.git_timeout_seconds
        ),
        url=url,
        auth_env=auth_env,
    )


def build_pull_request_stage(
    settings: Settings,
    *,
    run_service: RunService,
    database: Database,
    artifacts: ArtifactStore,
    manager: WorkspaceManager,
    gateway_factory: GatewayFactory | None = None,
    publisher: BranchPublisher | None = None,
) -> PullRequestStage | None:
    """``None`` unless ``PR_ENABLED=true``: nothing is pushed to GitHub by default."""
    if not settings.pr_enabled:
        return None
    return PullRequestStage(
        run_service=run_service,
        database=database,
        artifacts=artifacts,
        gateway_factory=gateway_factory or (lambda: build_github_client(settings)),
        publisher=publisher or build_branch_publisher(settings),
        workspace_locator=lambda run: str(manager.existing_path(run.id)),
        settings=PullRequestSettings(
            repository=settings.github_repository,
            draft=settings.pr_draft,
            draft_fallback=settings.pr_draft_fallback,
            lease_seconds=settings.pr_lease_seconds,
            experiment_id=settings.experiment_id,
        ),
    )


def build_repair_stage(
    settings: Settings,
    *,
    run_service: RunService,
    database: Database,
    artifacts: ArtifactStore,
    manager: WorkspaceManager,
    patch_stage: PatchStage,
    test_runner: ProjectTestRunner | None,
    pull_request_stage: PullRequestStage | None = None,
) -> PatchStageCallable:
    """With a test runner: the iterative repair loop; without: single-shot patching."""
    if test_runner is None:
        return patch_stage
    return RepairController(
        run_service=run_service,
        database=database,
        artifacts=artifacts,
        patch_stage=patch_stage,
        test_runner=test_runner,
        workspace_provider=lambda run: prepare_workspace(manager, run),
        settings=RepairSettings(
            run_baseline=settings.run_baseline_tests,
            feedback_max_chars=settings.feedback_max_chars,
            experiment_id=settings.experiment_id,
        ),
        on_verified=pull_request_stage,
    )


def build_analysis_stage(
    settings: Settings,
    *,
    run_service: RunService,
    database: Database,
    artifacts: ArtifactStore,
    source_factory: SourceFactory,
    llm_provider_factory: LLMProviderFactory | None = None,
    patch_stage: PatchStageCallable | None = None,
    test_runner: ProjectTestRunner | None = None,
) -> AnalysisStage:
    return AnalysisStage(
        run_service=run_service,
        database=database,
        artifacts=artifacts,
        source_factory=source_factory,
        provider_factory=llm_provider_factory or (lambda: build_llm_provider(settings)),
        analyzer=LogAnalyzer(excerpt_max_chars=settings.log_excerpt_max_chars),
        context_builder=ContextBuilder(
            ContextBudget(
                window_lines=settings.context_window_lines,
                max_file_bytes=settings.context_max_file_bytes,
                max_snippet_chars=settings.context_max_snippet_chars,
                max_files=settings.context_max_files,
                max_tokens=settings.context_max_tokens,
            ),
            version=settings.context_builder_version,
            tokenizer=load_context_tokenizer(settings.context_tokenizer_gguf)
            if settings.context_builder_version == "v3"
            else None,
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
        patch_stage=patch_stage,
        preflight=(lambda: check_runner_health(test_runner)) if test_runner is not None else None,
        prompt_budget=build_prompt_budget(settings),
    )


def create_app(
    settings: Settings | None = None,
    *,
    job_queue: JobQueue | None = None,
    ci_gateway_factory: CIGatewayFactory | None = None,
    llm_provider_factory: LLMProviderFactory | None = None,
    source_factory: SourceFactory | None = None,
    workspace_manager: WorkspaceManager | None = None,
    test_runner: ProjectTestRunner | Literal["default"] | None = "default",
    pull_request_gateway_factory: Callable[[], PullRequestGateway] | None = None,
    branch_publisher: BranchPublisher | None = None,
) -> FastAPI:
    """Build the application. Tests inject settings, queue, CI gateway, LLM, sources,
    the workspace manager and the test runner (``None`` = single-shot patching)."""
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_format.value)
    register_secrets(settings.secret_values())

    database = Database(settings.database_url)
    run_service = RunService(database)
    resolved_settings = settings
    artifacts = ArtifactStore(settings.artifacts_dir)
    manager = workspace_manager or build_workspace_manager(settings)
    patch_stage = build_patch_stage(
        settings,
        run_service=run_service,
        database=database,
        artifacts=artifacts,
        manager=manager,
        llm_provider_factory=llm_provider_factory,
    )
    runner: ProjectTestRunner | None = (
        build_test_runner(settings) if test_runner == "default" else test_runner
    )
    pr_stage = build_pull_request_stage(
        settings,
        run_service=run_service,
        database=database,
        artifacts=artifacts,
        manager=manager,
        gateway_factory=pull_request_gateway_factory,
        publisher=branch_publisher,
    )
    repair_stage = build_repair_stage(
        settings,
        run_service=run_service,
        database=database,
        artifacts=artifacts,
        manager=manager,
        patch_stage=patch_stage,
        test_runner=runner,
        pull_request_stage=pr_stage,
    )
    analysis_stage = build_analysis_stage(
        settings,
        run_service=run_service,
        database=database,
        artifacts=artifacts,
        source_factory=source_factory or workspace_source_factory(manager, settings),
        llm_provider_factory=llm_provider_factory,
        patch_stage=repair_stage,
        test_runner=runner,
    )
    pipeline = RepairPipeline(
        run_service=run_service,
        gateway_factory=ci_gateway_factory or (lambda: build_github_client(resolved_settings)),
        artifacts=artifacts,
        archive_limits=archive_limits_from(settings),
        analysis_stage=analysis_stage,
    )
    queue: JobQueue = job_queue or InProcessJobQueue(
        make_job_handler(pipeline, pr_stage),
        maxsize=settings.job_queue_maxsize,
        concurrency=settings.job_worker_concurrency,
    )
    webhook_service = WebhookService(
        settings=settings, database=database, run_service=run_service, job_queue=queue
    )
    run_actions = RunActions(
        settings=settings, database=database, run_service=run_service, job_queue=queue
    )

    def reconcile_pull_requests() -> int:
        """Re-queue the (idempotent) PR stage for VERIFIED runs left by a previous process."""
        if pr_stage is None:
            return 0
        verified, _ = run_service.list_runs(status=RunStatus.VERIFIED, limit=1000)
        queued = 0
        for item in verified:
            try:
                queue.enqueue(RepairJob(item.id, kind="pull_request"))
                queued += 1
            except Exception:
                logger.warning("could not queue PR reconciliation", extra={"run_id": item.id})
        return queued

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        # Alembic migrations (never drops data; legacy create_all databases are stamped).
        await run_in_threadpool(upgrade_database, database.engine)
        recovered = await run_in_threadpool(run_service.recover_interrupted_runs)
        if isinstance(runner, DockerTestRunner):
            # Containers/volumes of runs interrupted by a crash are removed (best effort).
            await run_in_threadpool(runner.cleanup_orphans)
        await queue.start()
        reconciling = reconcile_pull_requests()
        logger.info(
            "service started",
            extra={
                "env": settings.app_env.value,
                "recovered_runs": recovered,
                "pr_reconciliations": reconciling,
                "pr_enabled": pr_stage is not None,
            },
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
    app.state.workspace_manager = manager
    app.state.test_runner = runner
    app.state.repair_stage = repair_stage
    app.state.pull_request_stage = pr_stage
    app.state.run_actions = run_actions

    install_request_id_middleware(app)
    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(webhooks.router)
    app.include_router(runs.router)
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
