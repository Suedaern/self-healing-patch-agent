"""Run a scenario end to end through the real pipeline, without GitHub.

A local CI gateway serves the scenario's workflow run, failed job and log archive, so the run
goes through exactly the production stages (log ingestion -> analysis -> repair loop with
baseline, patches and tests). The model is either the scenario's scripted mock or a real
provider; the test runner is the scenario oracle (fake) or Docker.
"""

from __future__ import annotations

import io
import itertools
import zipfile
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from app.agents.retry_notice import DEFAULT_RETRY_NOTICE
from app.domain.ci import WorkflowJob, WorkflowRunInfo
from app.domain.enums import AttemptOutcome, PatchFormat, RepairOutcomeKind, RunStatus
from app.domain.interfaces import BranchPublisher
from app.domain.models import NewRun, PullRequestOperation, RepairOutcome, Run
from app.domain.testing import ProjectTestRunner, check_runner_health
from app.experiments.fake_github import FakeGitHub
from app.experiments.scenarios import Scenario
from app.infrastructure.database.engine import Database
from app.infrastructure.database.migrator import upgrade_database
from app.infrastructure.database.repositories import (
    PullRequestOperationRepository,
    RepairOutcomeRepository,
)
from app.infrastructure.git.publisher import GitBranchPublisher
from app.infrastructure.git.runner import GitRunner
from app.infrastructure.git.workspace import CloneSource, GitWorkspace, WorkspaceManager
from app.infrastructure.source.providers import LocalRepositorySource
from app.infrastructure.storage.artifacts import ArtifactStore
from app.llm.base import LLMProvider, LLMRequest
from app.llm.mock_provider import MockLLMProvider
from app.services.analysis_service import AnalysisSettings, AnalysisStage
from app.services.context_builder import ContextBudget, ContextBuilder, ContextBuilderVersion
from app.services.patch_service import PatchSettings, PatchStage
from app.services.prompt_budget import PromptBudget
from app.services.pull_requests.stage import PullRequestSettings, PullRequestStage
from app.services.repair_controller import RepairController, RepairSettings, RetryFeedback
from app.services.repair_pipeline import RepairPipeline
from app.services.run_service import RunService
from app.services.testing.fake_runner import FakeTestRunner

_RUN_IDS = itertools.count(1)


class LocalCIGateway:
    """Serves one failed workflow run whose only job log is the scenario's CI log."""

    def __init__(self, run_id: int, head_sha: str, log: str) -> None:
        self._run_id = run_id
        self._sha = head_sha
        self._log = log

    def get_workflow_run(self, run_id: int) -> WorkflowRunInfo:
        return WorkflowRunInfo(
            id=self._run_id,
            name="CI",
            head_branch="main",
            head_sha=self._sha,
            status="completed",
            conclusion="failure",
        )

    def list_run_jobs(self, run_id: int) -> list[WorkflowJob]:
        return [WorkflowJob(id=1, name="test", conclusion="failure")]

    def download_run_logs(self, run_id: int) -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("0_test.txt", self._log)
        return buffer.getvalue()

    def close(self) -> None:
        return None


def scripted_provider(scenario: Scenario) -> MockLLMProvider:
    """Analysis JSON for the analysis prompt; the scenario's patches in order afterwards."""
    patches = itertools.count()

    def respond(request: LLMRequest) -> str:
        if "patch-generation component" in request.messages[0].content:
            return scenario.patch_json(next(patches))
        return scenario.analysis_json()

    return MockLLMProvider(respond, model="scripted-mock")


# Fixed identity and timestamps: the same files always produce the same commit SHA, so a
# benchmark snapshot can be identified (and verified) by its commit.
DETERMINISTIC_GIT_ENV = {
    "GIT_AUTHOR_NAME": "benchmark",
    "GIT_AUTHOR_EMAIL": "benchmark@localhost",
    "GIT_AUTHOR_DATE": "2026-01-01T00:00:00+0000",
    "GIT_COMMITTER_NAME": "benchmark",
    "GIT_COMMITTER_EMAIL": "benchmark@localhost",
    "GIT_COMMITTER_DATE": "2026-01-01T00:00:00+0000",
}


class SnapshotMismatchError(RuntimeError):
    """The recreated repository does not match the recorded snapshot commit."""


def create_local_repo(path: Path, files: dict[str, str], runner: GitRunner) -> str:
    path.mkdir(parents=True, exist_ok=True)
    runner.run(["init", "--quiet", "--template", str(runner.template_dir)], cwd=path)
    for rel, content in files.items():
        target = path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content.encode("utf-8"))
    runner.run(["add", "-A"], cwd=path)
    runner.run(
        ["commit", "--quiet", "--no-verify", "-m", "snapshot"],
        cwd=path,
        env_extra=DETERMINISTIC_GIT_ENV,
    )
    return runner.run(["rev-parse", "HEAD"], cwd=path).text.strip()


@dataclass(slots=True)
class ScenarioResult:
    scenario: str
    run_id: str
    status: RunStatus
    failure_reason: str | None
    outcome: RepairOutcome | None
    attempt_outcomes: list[AttemptOutcome] = field(default_factory=list)
    pull_request: PullRequestOperation | None = None
    github: FakeGitHub | None = None
    pr_stage: PullRequestStage | None = None
    database: Database | None = None

    @property
    def outcome_kind(self) -> RepairOutcomeKind | None:
        return self.outcome.outcome if self.outcome else None


def run_scenario(
    scenario: Scenario,
    *,
    workdir: Path,
    database: Database | None = None,
    test_runner: ProjectTestRunner | None = None,
    provider_factory: Callable[[], LLMProvider] | None = None,
    experiment_id: str | None = None,
    max_attempts: int = 3,
    patch_format: PatchFormat = PatchFormat.BLOCK_REPLACEMENT,
    pull_requests: Literal["off", "fake", "git"] = "off",
    github_setup: Callable[[FakeGitHub], None] | None = None,
    repository: str | None = None,
    workflow_run_id: int | None = None,
    expected_commit: str | None = None,
    patch_prompt_version: str = "patch-v2",
    context_builder_version: ContextBuilderVersion = "v1",
    retry_feedback: RetryFeedback = "test_feedback",
    retry_notice_version: str = DEFAULT_RETRY_NOTICE,
    run_baseline: bool = True,
    context_max_tokens: int | None = None,
    prompt_budget: PromptBudget | None = None,
    analysis_prompt_version: str = "analysis-v1",
    patch_apply_policy: str = "exact-v1",
    patch_marker_escape: str = "zwsp-v1",
    analysis_validation: str | None = None,
) -> ScenarioResult:
    """``pull_requests``: ``fake`` = in-memory GitHub double; ``git`` = the same double backed
    by a local bare repository that receives a REAL ``git push`` (never a real GitHub)."""
    workdir = workdir.resolve()  # git clone sources must not depend on the cwd
    workdir.mkdir(parents=True, exist_ok=True)
    git = GitRunner(sandbox_dir=workdir / ".sandbox", timeout_seconds=120)
    number = next(_RUN_IDS)
    repo = workdir / "repos" / f"{scenario.name}-{number}"
    # The counter restarts with every process; a resumed experiment shares ``workdir`` with
    # the earlier session, so never reuse a directory that already exists.
    while repo.exists() or (workdir / "remotes" / f"{scenario.name}-{number}.git").exists():
        number = next(_RUN_IDS)
        repo = workdir / "repos" / f"{scenario.name}-{number}"
    sha = create_local_repo(repo, scenario.files, git)
    if expected_commit is not None and sha != expected_commit:
        raise SnapshotMismatchError(
            f"{scenario.name}: snapshot commit {sha} != recorded {expected_commit}"
        )

    db = database or Database(f"sqlite:///{(workdir / 'experiments.db').as_posix()}")
    upgrade_database(db.engine)
    runs = RunService(db)
    artifacts = ArtifactStore(workdir / "artifacts")
    manager = WorkspaceManager(
        root=workdir / "workspaces",
        runner_factory=lambda: git,
        source_for=lambda _repo: CloneSource(url=str(repo)),
    )
    scripted = scripted_provider(scenario)  # one instance: patch sequence spans attempts
    provider = provider_factory or (lambda: scripted)
    runner = test_runner or FakeTestRunner(scenario.rules)
    repository = repository or f"local/{scenario.name}"
    github: FakeGitHub | None = None
    pr_stage: PullRequestStage | None = None
    if pull_requests != "off":
        github = FakeGitHub(repository=repository, default_branch_sha=sha)
        publisher: BranchPublisher = github
        if pull_requests == "git":
            bare = workdir / "remotes" / f"{scenario.name}-{number}.git"
            bare.parent.mkdir(parents=True, exist_ok=True)
            git.run(["clone", "--bare", "--quiet", "--", str(repo), str(bare)], cwd=bare.parent)
            github.remote_path, github.git = bare, git
            publisher = GitBranchPublisher(runner_factory=lambda: git, url=str(bare))
        if github_setup is not None:
            github_setup(github)
        fake = github
        pr_stage = PullRequestStage(
            run_service=runs,
            database=db,
            artifacts=artifacts,
            gateway_factory=lambda: fake,
            publisher=publisher,
            workspace_locator=lambda run_obj: str(manager.existing_path(run_obj.id)),
            settings=PullRequestSettings(repository=repository, experiment_id=experiment_id),
        )

    def workspace(run_obj: Run) -> GitWorkspace:
        return manager.prepare(run_obj.id, run_obj.head_sha or "", run_obj.repository)

    patch_stage = PatchStage(
        run_service=runs,
        database=db,
        artifacts=artifacts,
        workspace_provider=workspace,
        provider_factory=provider,
        settings=PatchSettings(
            patch_format=patch_format,
            prompt_version=patch_prompt_version,
            experiment_id=experiment_id,
            apply_policy=patch_apply_policy,
            marker_escape=patch_marker_escape,
        ),
        prompt_budget=prompt_budget,
    )
    controller = RepairController(
        run_service=runs,
        database=db,
        artifacts=artifacts,
        patch_stage=patch_stage,
        test_runner=runner,
        workspace_provider=workspace,
        settings=RepairSettings(
            run_baseline=run_baseline,
            experiment_id=experiment_id,
            retry_feedback=retry_feedback,
            retry_notice_version=retry_notice_version,
        ),
        on_verified=pr_stage,
    )
    analysis = AnalysisStage(
        run_service=runs,
        database=db,
        artifacts=artifacts,
        source_factory=lambda run_obj: nullcontext(LocalRepositorySource(workspace(run_obj).path)),
        provider_factory=provider,
        context_builder=ContextBuilder(
            ContextBudget(max_tokens=context_max_tokens) if context_max_tokens else None,
            version=context_builder_version,
        ),
        settings=AnalysisSettings(
            experiment_id=experiment_id,
            patch_format=patch_format,
            prompt_version=analysis_prompt_version,
            validation_version=analysis_validation,
        ),
        patch_stage=controller,
        preflight=lambda: check_runner_health(runner),
        prompt_budget=prompt_budget,
    )
    workflow_run_id = workflow_run_id or 10_000 + number
    pipeline = RepairPipeline(
        run_service=runs,
        gateway_factory=lambda: LocalCIGateway(workflow_run_id, sha, scenario.ci_log),
        artifacts=artifacts,
        analysis_stage=analysis,
    )
    run = runs.register_run(
        NewRun(
            repository=repository,
            workflow_run_id=workflow_run_id,
            head_sha=sha,
            max_attempts=max_attempts,
            llm_provider="experiment",
        )
    )
    pipeline.run(run.id)

    final = runs.get_run(run.id)
    with db.session() as session:
        outcome = RepairOutcomeRepository(session).get_for_run(run.id)
        operation = PullRequestOperationRepository(session).get_for_run(run.id)
    result = ScenarioResult(
        scenario=scenario.name,
        run_id=run.id,
        status=final.status,
        failure_reason=final.failure_reason,
        outcome=outcome,
        attempt_outcomes=[a.outcome for a in runs.list_attempts(run.id)],
        pull_request=operation,
        github=github,
        pr_stage=pr_stage,
        database=database,
    )
    if database is None:
        db.dispose()
    return result
