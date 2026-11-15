from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import respx
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.domain.ci import WorkflowJob, WorkflowLogs, WorkflowRunInfo
from app.domain.enums import RunStatus
from app.domain.models import NewRun, Run
from app.infrastructure.github.client import GitHubClient
from app.infrastructure.github.errors import (
    GitHubConfigurationError,
    GitHubNotFoundError,
    GitHubRateLimitError,
)
from app.infrastructure.storage.artifacts import ArtifactStore
from app.main import create_app
from app.services.log_archive import ArchiveLimits
from app.services.repair_pipeline import LOGS_ARTIFACT, RepairPipeline, make_job_handler
from app.services.run_service import RunService
from app.workers.queue import InProcessJobQueue, RepairJob
from tests.helpers import (
    API,
    REPO,
    SHA,
    TOKEN,
    WEBHOOK_SECRET,
    github_log_zip,
    jobs_json,
    make_zip,
    signed_headers,
    to_body,
    webhook_payload,
    workflow_run_json,
)

S = RunStatus


class FakeGateway:
    def __init__(
        self,
        *,
        run: WorkflowRunInfo | None = None,
        jobs: list[WorkflowJob] | None = None,
        archive: bytes | None = None,
        error: Exception | None = None,
        on_call: Callable[[str], None] | None = None,
    ) -> None:
        self.run = run or WorkflowRunInfo.model_validate(workflow_run_json())
        self.jobs = (
            jobs
            if jobs is not None
            else [WorkflowJob.model_validate(j) for j in jobs_json()["jobs"]]
        )
        self.archive = archive if archive is not None else github_log_zip()
        self.error = error
        self.on_call = on_call
        self.calls: list[str] = []
        self.closed = False

    def _call(self, name: str) -> None:
        self.calls.append(name)
        if self.on_call:
            self.on_call(name)
        if self.error is not None and name == "get_workflow_run":
            raise self.error

    def get_workflow_run(self, run_id: int) -> WorkflowRunInfo:
        self._call("get_workflow_run")
        return self.run

    def list_run_jobs(self, run_id: int) -> list[WorkflowJob]:
        self._call("list_run_jobs")
        return self.jobs

    def download_run_logs(self, run_id: int) -> bytes:
        self._call("download_run_logs")
        return self.archive

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def artifacts(tmp_path: Path) -> ArtifactStore:
    return ArtifactStore(tmp_path / "artifacts")


@pytest.fixture
def new_run(run_service: RunService, make_new_run: Callable[..., NewRun]) -> Run:
    return run_service.register_run(make_new_run(workflow_run_id=42, head_sha=SHA))


def _pipeline(
    run_service: RunService,
    artifacts: ArtifactStore,
    gateway: FakeGateway | Callable[[], FakeGateway],
    **kwargs: object,
) -> RepairPipeline:
    factory = (
        gateway if callable(gateway) and not isinstance(gateway, FakeGateway) else (lambda: gateway)
    )
    return RepairPipeline(
        run_service=run_service,
        gateway_factory=factory,
        artifacts=artifacts,
        **kwargs,  # type: ignore[arg-type]
    )


def _statuses(run_service: RunService, run_id: str) -> list[S]:
    return [t.to_status for t in run_service.list_transitions(run_id)]


# ------------------------------------------------------------------ happy path
def test_logs_ingested_and_run_ends_explicitly_without_analysis_stage(
    run_service: RunService, artifacts: ArtifactStore, new_run: Run
) -> None:
    gateway = FakeGateway()
    _pipeline(run_service, artifacts, gateway).run(new_run.id)

    run = run_service.get_run(new_run.id)
    assert run.status is S.FAILED
    assert run.failure_reason is not None
    assert run.failure_reason.startswith("analysis_unavailable")
    assert _statuses(run_service, new_run.id) == [
        S.RECEIVED,
        S.VALIDATING,
        S.FETCHING_CONTEXT,
        S.FAILED,
    ]
    assert gateway.calls == ["get_workflow_run", "list_run_jobs", "download_run_logs"]
    assert gateway.closed

    logs = WorkflowLogs.model_validate(artifacts.read_json(new_run.id, LOGS_ARTIFACT))
    assert logs.matched_failed_jobs
    [job] = logs.failed_jobs
    assert job.name == "test"
    assert any(s.failed and "AssertionError" in s.content for s in job.steps)


def test_analysis_stage_receives_structured_logs(
    run_service: RunService, artifacts: ArtifactStore, new_run: Run
) -> None:
    received: list[tuple[str, WorkflowLogs]] = []

    def analysis(run: Run, logs: WorkflowLogs) -> None:
        received.append((run.id, logs))
        run_service.transition(run.id, S.ANALYZING)
        run_service.transition(run.id, S.UNSUPPORTED, reason="test stage")

    _pipeline(run_service, artifacts, FakeGateway(), analysis_stage=analysis).run(new_run.id)
    [(run_id, logs)] = received
    assert run_id == new_run.id
    assert logs.failed_jobs
    assert run_service.get_run(new_run.id).status is S.UNSUPPORTED


def test_artifact_contains_no_secrets(
    run_service: RunService, artifacts: ArtifactStore, new_run: Run
) -> None:
    archive = make_zip({"0_test.txt": f"Using token {TOKEN}\nE   boom"})
    _pipeline(run_service, artifacts, FakeGateway(archive=archive)).run(new_run.id)
    raw = artifacts.path_for(new_run.id, LOGS_ARTIFACT).read_text(encoding="utf-8")
    assert TOKEN not in raw
    assert "boom" in raw


# ------------------------------------------------------------------ stale events
@pytest.mark.parametrize(
    ("overrides", "fragment"),
    [
        ({"run_attempt": 2}, "re-run"),
        ({"conclusion": "success"}, "no longer failed"),
        ({"status": "in_progress", "conclusion": None}, "no longer failed"),
        ({"head_sha": "b" * 40}, "head commit differs"),
    ],
)
def test_stale_events_end_unsupported(
    run_service: RunService,
    artifacts: ArtifactStore,
    new_run: Run,
    overrides: dict[str, object],
    fragment: str,
) -> None:
    gateway = FakeGateway(run=WorkflowRunInfo.model_validate(workflow_run_json(**overrides)))
    _pipeline(run_service, artifacts, gateway).run(new_run.id)
    run = run_service.get_run(new_run.id)
    assert run.status is S.UNSUPPORTED
    assert run.failure_reason is not None
    assert run.failure_reason.startswith("stale_event")
    assert fragment in run.failure_reason
    assert gateway.calls == ["get_workflow_run"]  # no log download for stale events


def test_timed_out_run_counts_as_failed(
    run_service: RunService, artifacts: ArtifactStore, new_run: Run
) -> None:
    gateway = FakeGateway(
        run=WorkflowRunInfo.model_validate(workflow_run_json(conclusion="timed_out"))
    )
    _pipeline(run_service, artifacts, gateway).run(new_run.id)
    assert run_service.get_run(new_run.id).failure_reason.startswith("analysis_unavailable")  # type: ignore[union-attr]


# ------------------------------------------------------------------ failures
@pytest.mark.parametrize(
    ("error", "code"),
    [
        (GitHubNotFoundError("GitHub API 404: Not Found", status_code=404), "github_not_found"),
        (GitHubRateLimitError("GitHub API 429: limit", status_code=429), "github_rate_limited"),
    ],
)
def test_github_errors_recorded_as_failure_reason(
    run_service: RunService, artifacts: ArtifactStore, new_run: Run, error: Exception, code: str
) -> None:
    _pipeline(run_service, artifacts, FakeGateway(error=error)).run(new_run.id)
    run = run_service.get_run(new_run.id)
    assert run.status is S.FAILED
    assert run.failure_reason is not None
    assert run.failure_reason.startswith(code)
    assert run.finished_at is not None


def test_missing_configuration_fails_run(
    run_service: RunService, artifacts: ArtifactStore, new_run: Run
) -> None:
    def factory() -> FakeGateway:
        raise GitHubConfigurationError("GITHUB_TOKEN is not configured")

    _pipeline(run_service, artifacts, factory).run(new_run.id)
    run = run_service.get_run(new_run.id)
    assert run.status is S.FAILED
    assert run.failure_reason == "github_not_configured: GITHUB_TOKEN is not configured"


@pytest.mark.parametrize(
    ("archive", "code"),
    [
        (b"definitely not a zip", "log_archive_invalid"),
        (make_zip({"../escape.txt": "x"}), "log_archive_unsafe"),
    ],
)
def test_bad_archives_fail_run(
    run_service: RunService, artifacts: ArtifactStore, new_run: Run, archive: bytes, code: str
) -> None:
    _pipeline(run_service, artifacts, FakeGateway(archive=archive)).run(new_run.id)
    run = run_service.get_run(new_run.id)
    assert run.status is S.FAILED
    assert run.failure_reason is not None
    assert run.failure_reason.startswith(code)
    assert not artifacts.exists(new_run.id, LOGS_ARTIFACT)


def test_archive_limits_applied(
    run_service: RunService, artifacts: ArtifactStore, new_run: Run
) -> None:
    pipeline = _pipeline(
        run_service, artifacts, FakeGateway(), archive_limits=ArchiveLimits(max_archive_bytes=10)
    )
    pipeline.run(new_run.id)
    assert run_service.get_run(new_run.id).failure_reason.startswith("log_archive_limit_exceeded")  # type: ignore[union-attr]


def test_unexpected_error_is_generic_and_logged(
    run_service: RunService, artifacts: ArtifactStore, new_run: Run
) -> None:
    _pipeline(run_service, artifacts, FakeGateway(error=RuntimeError(f"secret {TOKEN}"))).run(
        new_run.id
    )
    run = run_service.get_run(new_run.id)
    assert run.status is S.FAILED
    assert run.failure_reason == "internal_error: unexpected pipeline error"


def test_cancellation_during_processing_is_respected(
    run_service: RunService, artifacts: ArtifactStore, new_run: Run
) -> None:
    def cancel_on_jobs(name: str) -> None:
        if name == "list_run_jobs":
            run_service.cancel(new_run.id)

    gateway = FakeGateway(on_call=cancel_on_jobs)
    _pipeline(run_service, artifacts, gateway).run(new_run.id)
    run = run_service.get_run(new_run.id)
    assert run.status is S.CANCELLED  # pipeline did not override the user's decision
    assert run.failure_reason == "cancelled by user"


def test_cancelled_before_start_is_skipped(
    run_service: RunService, artifacts: ArtifactStore, new_run: Run
) -> None:
    run_service.cancel(new_run.id)
    gateway = FakeGateway()
    _pipeline(run_service, artifacts, gateway).run(new_run.id)
    assert gateway.calls == []
    assert run_service.get_run(new_run.id).status is S.CANCELLED


def test_unknown_run_is_ignored(run_service: RunService, artifacts: ArtifactStore) -> None:
    gateway = FakeGateway()
    _pipeline(run_service, artifacts, gateway).run("does-not-exist")
    assert gateway.calls == []


async def test_job_handler_runs_pipeline_in_queue(
    run_service: RunService, artifacts: ArtifactStore, new_run: Run
) -> None:
    queue = InProcessJobQueue(make_job_handler(_pipeline(run_service, artifacts, FakeGateway())))
    await queue.start()
    try:
        queue.enqueue(RepairJob(new_run.id))
        await asyncio.wait_for(queue.join(), timeout=5)
    finally:
        await queue.stop()
    assert run_service.get_run(new_run.id).status is S.FAILED
    assert artifacts.exists(new_run.id, LOGS_ARTIFACT)


# ------------------------------------------------------------------ end to end (mocked GitHub)
@pytest.fixture
def e2e_settings(settings: Settings, tmp_path: Path) -> Settings:
    return settings.model_copy(
        update={
            "github_webhook_secret": SecretStr(WEBHOOK_SECRET),
            "github_repository": REPO,
            "github_token": SecretStr(TOKEN),
            "artifacts_dir": str(tmp_path / "artifacts"),
        }
    )


@pytest.fixture
def github_mock() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as router:
        yield router


def test_webhook_to_log_artifact_end_to_end(
    e2e_settings: Settings, github_mock: respx.MockRouter
) -> None:
    run_url = f"{API}/repos/{REPO}/actions/runs/42"
    blob = "https://blob.example.net/logs.zip"
    github_mock.get(run_url).respond(200, json=workflow_run_json())
    github_mock.get(f"{run_url}/jobs").respond(200, json=jobs_json())
    github_mock.get(f"{run_url}/logs").respond(302, headers={"Location": blob})
    github_mock.get(blob).respond(200, content=github_log_zip())

    def gateway() -> GitHubClient:
        return GitHubClient(repository=REPO, token=TOKEN, base_url=API, sleep=lambda _s: None)

    app = create_app(e2e_settings, ci_gateway_factory=gateway)
    with TestClient(app) as client:
        raw = to_body(webhook_payload())
        response = client.post("/webhooks/github", content=raw, headers=signed_headers(raw))
        assert response.status_code == 202
        run_id = response.json()["run_id"]
        client.portal.call(app.state.job_queue.join)  # type: ignore[union-attr]
        run = app.state.run_service.get_run(run_id)

    assert run.status is S.UNSUPPORTED
    # Log has no pytest context -> classifier cannot categorise -> UNSUPPORTED (no LLM call).
    assert run.failure_reason.startswith("unsupported_error_category")
    store = ArtifactStore(e2e_settings.artifacts_dir)
    logs = WorkflowLogs.model_validate(store.read_json(run_id, LOGS_ARTIFACT))
    assert logs.failed_jobs[0].name == "test"
    assert github_mock.calls.call_count == 4


def test_end_to_end_github_404_is_traceable(
    e2e_settings: Settings, github_mock: respx.MockRouter
) -> None:
    github_mock.get(f"{API}/repos/{REPO}/actions/runs/42").respond(
        404, json={"message": "Not Found"}
    )

    def gateway() -> GitHubClient:
        return GitHubClient(repository=REPO, token=TOKEN, base_url=API, sleep=lambda _s: None)

    app = create_app(e2e_settings, ci_gateway_factory=gateway)
    with TestClient(app) as client:
        raw = to_body(webhook_payload())
        run_id = client.post("/webhooks/github", content=raw, headers=signed_headers(raw)).json()[
            "run_id"
        ]
        client.portal.call(app.state.job_queue.join)  # type: ignore[union-attr]
        run = app.state.run_service.get_run(run_id)
        transitions = app.state.run_service.list_transitions(run_id)
    assert run.status is S.FAILED
    assert run.failure_reason == "github_not_found: GitHub API 404: Not Found"
    assert [t.to_status for t in transitions] == [S.RECEIVED, S.VALIDATING, S.FAILED]
