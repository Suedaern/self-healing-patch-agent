from __future__ import annotations

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.core.exceptions import ConflictError
from app.domain.enums import RunStatus as S
from app.domain.models import NewRun, Run
from app.experiments.fake_github import FakeGitHub
from app.infrastructure.database.engine import Database
from app.infrastructure.database.migrator import upgrade_database
from app.main import create_app
from app.services.run_service import RunService
from app.workers.queue import RepairJob
from tests.integration.test_webhook_api import RecordingQueue

KEY = {"X-API-Key": "test-admin-key-123"}
TO_VERIFIED = [
    S.VALIDATING,
    S.FETCHING_CONTEXT,
    S.ANALYZING,
    S.PATCH_GENERATED,
    S.PATCH_APPLIED,
    S.TESTING,
    S.VERIFIED,
]


@pytest.fixture
def queue() -> RecordingQueue:
    return RecordingQueue()


@pytest.fixture
def app(settings: Settings, queue: RecordingQueue) -> FastAPI:
    return create_app(settings, job_queue=queue, test_runner=None)


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


def _make(runs: RunService, new: NewRun, path: list[S]) -> Run:
    run = runs.register_run(new)
    for status in path:
        run = runs.transition(run.id, status, reason="test" if status is S.FAILED else None)
    return run


@pytest.fixture
def make(app: FastAPI, make_new_run: Callable[..., NewRun]) -> Callable[..., Run]:
    def _factory(path: list[S], **overrides: object) -> Run:
        return _make(app.state.run_service, make_new_run(**overrides), path)

    return _factory


# ------------------------------------------------------------------ authorization
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/runs/x"),
        ("post", "/runs/x/retry"),
        ("post", "/runs/x/cancel"),
        ("post", "/runs/x/pull-request"),
    ],
)
def test_requires_api_key(client: TestClient, method: str, path: str) -> None:
    assert getattr(client, method)(path).status_code == 401
    assert getattr(client, method)(path, headers={"X-API-Key": "wrong"}).status_code == 401


def test_disabled_without_admin_key(settings: Settings, queue: RecordingQueue) -> None:
    app = create_app(
        settings.model_copy(update={"admin_api_key": None}), job_queue=queue, test_runner=None
    )
    with TestClient(app) as c:
        assert c.post("/runs/x/retry", headers=KEY).status_code == 503


def test_invalid_run_id_rejected(client: TestClient) -> None:
    assert client.get("/runs/bad%20id", headers=KEY).status_code == 422


def test_get_run(client: TestClient, make: Callable[..., Run]) -> None:
    run = make([S.FAILED])
    body = client.get(f"/runs/{run.id}", headers=KEY).json()
    assert body["status"] == "FAILED"
    assert body["retry_number"] == 0
    assert body["pull_request"] is None
    assert client.get("/runs/doesnotexist", headers=KEY).status_code == 404


# ------------------------------------------------------------------ retry
def test_retry_creates_linked_run_and_queues_it(
    client: TestClient, make: Callable[..., Run], queue: RecordingQueue, app: FastAPI
) -> None:
    source = make([S.FAILED])
    response = client.post(f"/runs/{source.id}/retry", headers=KEY)
    assert response.status_code == 201
    body = response.json()
    new = body["run"]
    assert body["changed"] is True
    assert new["status"] == "RECEIVED"
    assert new["retry_of"] == source.id
    assert new["retry_root"] == source.id
    assert new["retry_number"] == 1
    assert new["head_sha"] == source.head_sha
    assert new["workflow_run_id"] == source.workflow_run_id
    assert queue.jobs == [RepairJob(new["id"])]
    # the previous run is unchanged
    assert app.state.run_service.get_run(source.id) == source


def test_repeated_retry_returns_the_same_run(
    client: TestClient, make: Callable[..., Run], queue: RecordingQueue
) -> None:
    source = make([S.VALIDATING, S.UNSUPPORTED])
    first = client.post(f"/runs/{source.id}/retry", headers=KEY).json()["run"]["id"]
    again = client.post(f"/runs/{source.id}/retry", headers=KEY)
    assert again.status_code == 200
    assert again.json()["run"]["id"] == first
    assert again.json()["changed"] is False
    assert len(queue.jobs) == 1


def test_concurrent_retries_create_one_run(
    app: FastAPI, client: TestClient, make: Callable[..., Run], queue: RecordingQueue
) -> None:
    source = make([S.FAILED])
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _: app.state.run_actions.retry(source.id), range(6)))
    assert len({r.run.id for r in results}) == 1
    assert sum(r.created for r in results) == 1
    assert len(queue.jobs) == 1


def test_retry_chain_and_limit(
    settings: Settings, queue: RecordingQueue, make_new_run: Callable[..., NewRun]
) -> None:
    app = create_app(
        settings.model_copy(update={"max_run_retries": 2}), job_queue=queue, test_runner=None
    )
    with TestClient(app) as c:
        runs: RunService = app.state.run_service
        first = _make(runs, make_new_run(), [S.FAILED])
        second = c.post(f"/runs/{first.id}/retry", headers=KEY).json()["run"]
        runs.transition(second["id"], S.FAILED, reason="again")
        third = c.post(f"/runs/{second['id']}/retry", headers=KEY).json()["run"]
        assert (third["retry_number"], third["retry_root"], third["retry_of"]) == (
            2,
            first.id,
            second["id"],
        )
        runs.transition(third["id"], S.FAILED, reason="again")
        limited = c.post(f"/runs/{third['id']}/retry", headers=KEY)
        assert limited.status_code == 409  # details are logged, not returned


@pytest.mark.parametrize("path", [[], TO_VERIFIED, [*TO_VERIFIED, S.PR_CREATED], [S.CANCELLED]])
def test_only_failed_or_unsupported_runs_are_retryable(
    client: TestClient, make: Callable[..., Run], path: list[S], queue: RecordingQueue
) -> None:
    run = make(path)
    assert client.post(f"/runs/{run.id}/retry", headers=KEY).status_code == 409
    assert queue.jobs == []


def test_retry_validates_repository_workflow_and_commit(
    settings: Settings, queue: RecordingQueue, make_new_run: Callable[..., NewRun]
) -> None:
    app = create_app(
        settings.model_copy(
            update={"github_repository": "other/repo", "github_allowed_workflows": ["CI"]}
        ),
        job_queue=queue,
        test_runner=None,
    )
    with TestClient(app) as c:
        runs = app.state.run_service
        wrong_repo = _make(runs, make_new_run(), [S.FAILED])
        assert c.post(f"/runs/{wrong_repo.id}/retry", headers=KEY).status_code == 409
        short_sha = _make(
            runs, make_new_run(repository="other/repo", head_sha="abc1234"), [S.FAILED]
        )
        assert c.post(f"/runs/{short_sha.id}/retry", headers=KEY).status_code == 409
        wrong_flow = _make(
            runs, make_new_run(repository="other/repo", workflow_name="Deploy"), [S.FAILED]
        )
        assert c.post(f"/runs/{wrong_flow.id}/retry", headers=KEY).status_code == 409
    assert queue.jobs == []


def test_retry_when_queue_full(
    client: TestClient, make: Callable[..., Run], queue: RecordingQueue, app: FastAPI
) -> None:
    source = make([S.FAILED])
    queue.full = True
    assert client.post(f"/runs/{source.id}/retry", headers=KEY).status_code == 503
    child = app.state.run_actions._existing_retry(source.id)
    assert child is not None
    assert child.status is S.FAILED
    assert child.failure_reason.startswith("queue_full")


# ------------------------------------------------------------------ cancel
@pytest.mark.parametrize("path", [[], [S.VALIDATING, S.FETCHING_CONTEXT, S.ANALYZING], TO_VERIFIED])
def test_cancel_is_idempotent(client: TestClient, make: Callable[..., Run], path: list[S]) -> None:
    run = make(path)
    first = client.post(f"/runs/{run.id}/cancel", headers=KEY)
    assert first.status_code == 200
    assert first.json()["run"]["status"] == "CANCELLED"
    assert first.json()["changed"] is True
    again = client.post(f"/runs/{run.id}/cancel", headers=KEY)
    assert again.status_code == 200
    assert again.json()["changed"] is False


@pytest.mark.parametrize(
    "path", [[S.FAILED], [S.VALIDATING, S.UNSUPPORTED], [*TO_VERIFIED, S.PR_CREATED]]
)
def test_finished_runs_cannot_be_cancelled(
    client: TestClient, make: Callable[..., Run], path: list[S]
) -> None:
    run = make(path)
    response = client.post(f"/runs/{run.id}/cancel", headers=KEY)
    assert response.status_code == 409


def test_cancel_race_with_finishing_stage(
    app: FastAPI, client: TestClient, make: Callable[..., Run], monkeypatch: pytest.MonkeyPatch
) -> None:
    run = make([S.VALIDATING])
    runs: RunService = app.state.run_service
    original = runs.cancel

    def racing_cancel(run_id: str, *, reason: str = "") -> Run:
        runs.transition(run_id, S.FAILED, reason="stage finished first")
        return original(run_id, reason=reason)

    monkeypatch.setattr(runs, "cancel", racing_cancel)
    with pytest.raises(ConflictError):
        app.state.run_actions.cancel(run.id)
    assert runs.get_run(run.id).status is S.FAILED


def test_cancelled_run_does_not_progress(
    app: FastAPI, client: TestClient, make: Callable[..., Run]
) -> None:
    run = make([])
    app.state.run_actions.cancel(run.id)
    app.state.pipeline.run(run.id)  # a queued job picked up after the cancel
    runs: RunService = app.state.run_service
    assert runs.get_run(run.id).status is S.CANCELLED
    assert [t.to_status for t in runs.list_transitions(run.id)] == [S.RECEIVED, S.CANCELLED]


# ------------------------------------------------------------------ pull request endpoint
def test_pull_request_endpoint_disabled_by_default(
    client: TestClient, make: Callable[..., Run]
) -> None:
    run = make(TO_VERIFIED)
    assert client.post(f"/runs/{run.id}/pull-request", headers=KEY).status_code == 503


@pytest.fixture
def pr_settings(settings: Settings) -> Settings:
    return settings.model_copy(
        update={
            "pr_enabled": True,
            "github_repository": "octo/demo",
            "github_token": SecretStr("ghp_" + "X" * 36),
        }
    )


def test_pull_request_endpoint_and_startup_reconciliation(
    pr_settings: Settings, queue: RecordingQueue, make_new_run: Callable[..., NewRun]
) -> None:
    database = Database(pr_settings.database_url)
    upgrade_database(database.engine)
    runs = RunService(database)
    verified = _make(runs, make_new_run(), TO_VERIFIED)
    failed = _make(runs, make_new_run(), [S.FAILED])
    database.dispose()

    github = FakeGitHub(repository="octo/demo")
    app = create_app(
        pr_settings,
        job_queue=queue,
        test_runner=None,
        pull_request_gateway_factory=lambda: github,
        branch_publisher=github,
    )
    with TestClient(app) as c:
        # FAZ 8C-1A: a VERIFIED run without stored verification evidence (here: forced through
        # bare transitions) is failed by startup recovery, so it is neither re-queued for the
        # PR stage nor publishable. Proven VERIFIED runs are kept (test_verification_safety).
        assert queue.jobs == []
        run = app.state.run_service.get_run(verified.id)
        assert run.status is S.FAILED
        assert run.failure_reason is not None
        assert run.failure_reason.startswith("verification_evidence_missing: outcome_missing")
        assert c.post(f"/runs/{verified.id}/pull-request", headers=KEY).status_code == 409
        assert c.post(f"/runs/{failed.id}/pull-request", headers=KEY).status_code == 409
        assert queue.jobs == []


def test_recovery_fails_stuck_and_unproven_verified_runs(
    settings: Settings, make_new_run: Callable[..., NewRun]
) -> None:
    """FAZ 8C-1A: before, any VERIFIED run was kept; now only one whose evidence still proves
    the repair (kept-run case: test_verification_safety::test_12_*)."""
    database = Database(settings.database_url)
    upgrade_database(database.engine)
    runs = RunService(database)
    verified = _make(runs, make_new_run(), TO_VERIFIED)  # no outcome, no test records
    stuck = _make(runs, make_new_run(), [S.VALIDATING])
    assert runs.recover_interrupted_runs() == 2
    unproven = runs.get_run(verified.id)
    assert unproven.status is S.FAILED
    assert unproven.failure_reason is not None
    assert unproven.failure_reason.startswith("verification_evidence_missing")
    assert runs.get_run(stuck.id).status is S.FAILED
    assert runs.recover_interrupted_runs() == 0
    database.dispose()
