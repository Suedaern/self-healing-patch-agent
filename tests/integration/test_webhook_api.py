from __future__ import annotations

import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.core.exceptions import QueueFullError
from app.domain.enums import DeliveryOutcome, RunStatus
from app.domain.models import WebhookDelivery
from app.infrastructure.database.repositories import WebhookDeliveryRepository
from app.main import create_app
from app.services.run_service import RunService
from app.workers.queue import RepairJob
from tests.helpers import (
    REPO,
    SHA,
    TOKEN,
    WEBHOOK_SECRET,
    signed_headers,
    to_body,
    webhook_payload,
)

URL = "/webhooks/github"


class RecordingQueue:
    """JobQueue test double: records jobs instead of running the pipeline."""

    def __init__(self) -> None:
        self.jobs: list[RepairJob] = []
        self.full = False
        self._running = False

    @property
    def is_running(self) -> bool:
        return self._running

    def pending(self) -> int:
        return len(self.jobs)

    async def start(self) -> None:
        self._running = True

    async def stop(self) -> None:
        self._running = False

    def enqueue(self, job: RepairJob) -> None:
        if self.full:
            raise QueueFullError("job queue full (maxsize=0)")
        self.jobs.append(job)


@pytest.fixture
def webhook_settings(settings: Settings) -> Settings:
    return settings.model_copy(
        update={
            "github_webhook_secret": SecretStr(WEBHOOK_SECRET),
            "github_repository": REPO,
            "github_token": SecretStr(TOKEN),
            "webhook_max_body_bytes": 64 * 1024,
        }
    )


@pytest.fixture
def queue() -> RecordingQueue:
    return RecordingQueue()


@pytest.fixture
def app(webhook_settings: Settings, queue: RecordingQueue) -> FastAPI:
    return create_app(webhook_settings, job_queue=queue)


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


def _post(
    client: TestClient,
    payload: dict[str, Any] | None = None,
    *,
    body: bytes | None = None,
    **header_kwargs: Any,
) -> Any:
    raw = body if body is not None else to_body(payload or webhook_payload())
    return client.post(URL, content=raw, headers=signed_headers(raw, **header_kwargs))


def _service(app: FastAPI) -> RunService:
    service: RunService = app.state.run_service
    return service


def _delivery(app: FastAPI, delivery_id: str) -> WebhookDelivery | None:
    with app.state.database.session() as session:
        return WebhookDeliveryRepository(session).get(delivery_id)


# ------------------------------------------------------------------ accepted
def test_failed_workflow_run_is_accepted_and_queued(
    app: FastAPI, client: TestClient, queue: RecordingQueue
) -> None:
    response = _post(client, delivery="d-accepted")
    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "accepted"
    assert body["delivery_id"] == "d-accepted"
    run = _service(app).get_run(body["run_id"])
    assert run.status is RunStatus.RECEIVED
    assert (run.repository, run.workflow_run_id, run.head_sha) == (REPO, 42, SHA)
    assert run.delivery_id == "d-accepted"
    assert run.max_attempts == 3
    assert queue.jobs == [RepairJob(run_id=run.id)]
    delivery = _delivery(app, "d-accepted")
    assert delivery is not None
    assert delivery.outcome is DeliveryOutcome.ACCEPTED
    assert delivery.run_id == run.id


def test_repository_match_is_case_insensitive(client: TestClient) -> None:
    assert _post(client, webhook_payload(repository="Octo/Demo")).status_code == 202


def test_content_type_with_charset_accepted(client: TestClient) -> None:
    raw = to_body(webhook_payload())
    headers = signed_headers(raw) | {"Content-Type": "application/json; charset=utf-8"}
    assert client.post(URL, content=raw, headers=headers).status_code == 202


# ------------------------------------------------------------------ signature / headers
def test_missing_signature_rejected(
    app: FastAPI, client: TestClient, queue: RecordingQueue
) -> None:
    raw = to_body(webhook_payload())
    headers = signed_headers(raw)
    del headers["X-Hub-Signature-256"]
    response = client.post(URL, content=raw, headers=headers)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_signature"
    assert queue.jobs == []
    assert _service(app).list_runs()[1] == 0


@pytest.mark.parametrize(
    "signature",
    ["sha256=" + "0" * 64, "sha1=abc", "garbage", "sha256=", ""],
)
def test_invalid_signature_rejected(
    client: TestClient, queue: RecordingQueue, signature: str
) -> None:
    raw = to_body(webhook_payload())
    headers = signed_headers(raw) | {"X-Hub-Signature-256": signature}
    assert client.post(URL, content=raw, headers=headers).status_code == 401
    assert queue.jobs == []


def test_signature_with_wrong_secret_rejected(client: TestClient) -> None:
    raw = to_body(webhook_payload())
    assert (
        client.post(URL, content=raw, headers=signed_headers(raw, secret="nope")).status_code == 401
    )


def test_tampered_body_rejected(client: TestClient) -> None:
    raw = to_body(webhook_payload())
    headers = signed_headers(raw)
    tampered = raw.replace(b'"failure"', b'"success"')
    assert client.post(URL, content=tampered, headers=headers).status_code == 401


def test_invalid_signature_is_not_recorded(app: FastAPI, client: TestClient) -> None:
    raw = to_body(webhook_payload())
    headers = signed_headers(raw, delivery="d-forged") | {
        "X-Hub-Signature-256": "sha256=" + "1" * 64
    }
    client.post(URL, content=raw, headers=headers)
    assert _delivery(app, "d-forged") is None  # attacker cannot poison dedupe table


@pytest.mark.parametrize("header", ["X-GitHub-Event", "X-GitHub-Delivery"])
def test_missing_event_or_delivery_header(client: TestClient, header: str) -> None:
    raw = to_body(webhook_payload())
    headers = signed_headers(raw)
    del headers[header]
    response = client.post(URL, content=raw, headers=headers)
    assert response.status_code == 400
    assert (
        header in response.json()["error"]["message"]
        or response.json()["error"]["code"] == "bad_request"
    )


@pytest.mark.parametrize("delivery", ["bad id", "../x", "x" * 101, "a;b"])
def test_malformed_delivery_header(client: TestClient, delivery: str) -> None:
    assert _post(client, delivery=delivery).status_code == 400


def test_unconfigured_secret_fails_closed(webhook_settings: Settings) -> None:
    app = create_app(
        webhook_settings.model_copy(update={"github_webhook_secret": None}),
        job_queue=RecordingQueue(),
    )
    with TestClient(app) as c:
        response = _post(c)
    assert response.status_code == 503


@pytest.mark.parametrize("content_type", ["application/x-www-form-urlencoded", "text/plain", ""])
def test_unsupported_content_type(client: TestClient, content_type: str) -> None:
    raw = to_body(webhook_payload())
    headers = signed_headers(raw) | {"Content-Type": content_type}
    assert client.post(URL, content=raw, headers=headers).status_code == 415


def test_body_too_large(client: TestClient) -> None:
    payload = webhook_payload()
    payload["padding"] = "x" * (70 * 1024)
    response = _post(client, payload)
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"


def test_chunked_body_too_large_without_content_length(client: TestClient) -> None:
    raw = b"x" * (70 * 1024)

    def gen() -> Iterator[bytes]:
        for i in range(0, len(raw), 4096):
            yield raw[i : i + 4096]

    headers = signed_headers(raw)
    response = client.post(URL, content=gen(), headers=headers)
    assert response.status_code == 413


# ------------------------------------------------------------------ ignored events
def test_ping(client: TestClient, queue: RecordingQueue) -> None:
    response = _post(client, body=b'{"zen": "Keep it logically awesome."}', event="ping")
    assert response.status_code == 200
    assert response.json()["status"] == "pong"
    assert queue.jobs == []


@pytest.mark.parametrize(
    ("event", "payload", "reason"),
    [
        ("push", webhook_payload(), "unsupported_event"),
        ("workflow_job", webhook_payload(), "unsupported_event"),
        ("workflow_run", webhook_payload(action="requested"), "action_not_completed"),
        ("workflow_run", webhook_payload(action="in_progress"), "action_not_completed"),
        ("workflow_run", webhook_payload(conclusion="success"), "conclusion_not_failure"),
        ("workflow_run", webhook_payload(conclusion="cancelled"), "conclusion_not_failure"),
        ("workflow_run", webhook_payload(conclusion=None), "conclusion_not_failure"),
        ("workflow_run", webhook_payload(repository="evil/repo"), "repository_not_allowed"),
        (
            "workflow_run",
            webhook_payload(head_branch="self-healing/fix-41"),
            "self_healing_branch",
        ),
    ],
)
def test_irrelevant_events_ignored(
    app: FastAPI,
    client: TestClient,
    queue: RecordingQueue,
    event: str,
    payload: dict[str, Any],
    reason: str,
) -> None:
    delivery_id = f"d-{event}-{reason}".replace("_", "-")
    response = _post(client, payload, event=event, delivery=delivery_id)
    assert response.status_code == 200
    assert response.json() == {"status": "ignored", "delivery_id": delivery_id, "reason": reason}
    assert queue.jobs == []
    assert _service(app).list_runs()[1] == 0
    delivery = _delivery(app, delivery_id)
    assert delivery is not None
    assert delivery.outcome is DeliveryOutcome.IGNORED


def test_workflow_allowlist(webhook_settings: Settings) -> None:
    queue = RecordingQueue()
    app = create_app(
        webhook_settings.model_copy(update={"github_allowed_workflows": ["Tests"]}), job_queue=queue
    )
    with TestClient(app) as c:
        ignored = _post(c, webhook_payload(name="CI"), delivery="d1")
        accepted = _post(c, webhook_payload(name="Tests", id=43), delivery="d2")
    assert ignored.json()["reason"] == "workflow_not_allowed"
    assert accepted.status_code == 202


def test_unconfigured_repository_ignores_everything(webhook_settings: Settings) -> None:
    app = create_app(
        webhook_settings.model_copy(update={"github_repository": ""}), job_queue=RecordingQueue()
    )
    with TestClient(app) as c:
        response = _post(c)
    assert response.json()["reason"] == "repository_not_configured"


# ------------------------------------------------------------------ invalid payloads
@pytest.mark.parametrize(
    "raw",
    [
        b"not json",
        b"\xff\xfe",
        b"[]",
        json.dumps({"action": "completed"}).encode(),
        json.dumps({"action": "completed", "workflow_run": {"id": "x"}, "repository": {}}).encode(),
    ],
)
def test_invalid_payload_rejected_and_recorded(
    app: FastAPI, client: TestClient, queue: RecordingQueue, raw: bytes
) -> None:
    response = _post(client, body=raw, delivery="d-invalid")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_payload"
    assert queue.jobs == []
    delivery = _delivery(app, "d-invalid")
    assert delivery is not None
    assert delivery.outcome is DeliveryOutcome.INVALID


# ------------------------------------------------------------------ idempotency
def test_duplicate_delivery_processed_once(
    app: FastAPI, client: TestClient, queue: RecordingQueue
) -> None:
    first = _post(client, delivery="d-dup")
    second = _post(client, delivery="d-dup")
    assert first.status_code == 202
    assert second.status_code == 200
    assert second.json()["status"] == "duplicate"
    assert second.json()["reason"] == "duplicate_delivery"
    assert len(queue.jobs) == 1
    assert _service(app).list_runs()[1] == 1


def test_duplicate_of_ignored_delivery_is_still_duplicate(client: TestClient) -> None:
    _post(client, webhook_payload(conclusion="success"), delivery="d-ign")
    assert (
        _post(client, webhook_payload(conclusion="success"), delivery="d-ign").json()["status"]
        == "duplicate"
    )


def test_same_workflow_run_with_new_delivery_is_duplicate(
    app: FastAPI, client: TestClient, queue: RecordingQueue
) -> None:
    first = _post(client, delivery="d-a")
    second = _post(client, delivery="d-b")
    assert second.status_code == 200
    assert second.json()["status"] == "duplicate"
    assert second.json()["reason"] == "workflow_run_already_registered"
    assert second.json()["run_id"] == first.json()["run_id"]
    assert len(queue.jobs) == 1


def test_rerun_attempt_is_a_new_run(client: TestClient, queue: RecordingQueue) -> None:
    _post(client, delivery="d-1")
    response = _post(client, webhook_payload(run_attempt=2), delivery="d-2")
    assert response.status_code == 202
    assert len(queue.jobs) == 2


def test_concurrent_identical_deliveries_create_one_run(
    app: FastAPI, client: TestClient, queue: RecordingQueue
) -> None:
    with ThreadPoolExecutor(max_workers=6) as pool:
        responses = list(pool.map(lambda _: _post(client, delivery="d-race"), range(6)))
    statuses = sorted(r.json()["status"] for r in responses)
    assert statuses.count("accepted") == 1
    assert all(s in ("accepted", "duplicate") for s in statuses)
    assert _service(app).list_runs()[1] == 1
    assert len(queue.jobs) == 1


def test_insert_race_is_reported_as_duplicate(
    app: FastAPI, client: TestClient, queue: RecordingQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both requests pass the existence check; the database constraint decides."""
    first = _post(client, delivery="d-race-2")
    monkeypatch.setattr(WebhookDeliveryRepository, "get", lambda self, delivery_id: None)
    second = _post(client, delivery="d-race-2")
    assert first.status_code == 202
    assert second.status_code == 200
    assert second.json()["status"] == "duplicate"
    assert len(queue.jobs) == 1
    assert _service(app).list_runs()[1] == 1


def test_workflow_run_unique_index_blocks_second_original_run(
    app: FastAPI, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Even if the duplicate-run lookup misses, the partial unique index rejects it."""
    _post(client, delivery="d-x1")
    monkeypatch.setattr(
        "app.services.webhook_service.RunRepository.find_by_workflow_run",
        lambda self, *args: [],
    )
    response = _post(client, delivery="d-x2")
    assert response.json()["status"] == "duplicate"
    assert _service(app).list_runs()[1] == 1


# ------------------------------------------------------------------ queue failure
def test_queue_full_marks_run_failed_and_returns_503(
    app: FastAPI, client: TestClient, queue: RecordingQueue
) -> None:
    queue.full = True
    response = _post(client, delivery="d-full")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "queue_full"
    [run], _ = _service(app).list_runs()
    assert run.status is RunStatus.FAILED
    assert run.failure_reason is not None
    assert run.failure_reason.startswith("queue_full")
    delivery = _delivery(app, "d-full")
    assert delivery is not None
    assert delivery.outcome is DeliveryOutcome.FAILED
    assert delivery.run_id == run.id


def test_webhook_documented_in_openapi(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    operation = schema["paths"][URL]["post"]
    assert {"202", "200", "400", "401", "413", "415", "503"} <= set(operation["responses"])
