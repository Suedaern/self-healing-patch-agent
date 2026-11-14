from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app import __version__
from app.api.dependencies import get_run_service, require_admin_api_key
from app.core.config import Settings
from app.core.exceptions import NotFoundError
from app.domain.models import NewRun
from app.main import create_app
from app.services.run_service import RunService
from app.workers.queue import InProcessJobQueue


class _Body(BaseModel):
    count: int


def _add_test_routes(app: FastAPI) -> None:
    @app.get("/_test/admin", dependencies=[Depends(require_admin_api_key)])
    async def admin_only() -> dict[str, str]:
        return {"ok": "yes"}

    @app.get("/_test/missing")
    async def missing() -> None:
        raise NotFoundError("internal detail that must not leak")

    @app.get("/_test/crash")
    async def crash() -> None:
        raise RuntimeError("secret internal stack ghp_" + "x" * 36)

    @app.post("/_test/validate")
    async def validate(body: _Body) -> _Body:
        return body

    @app.get("/_test/runs")
    async def runs(service: Annotated[RunService, Depends(get_run_service)]) -> dict[str, int]:
        return {"total": service.list_runs()[1]}


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    application = create_app(settings)
    _add_test_routes(application)
    return application


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def test_health(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}


def test_ready_when_dependencies_up(client: TestClient) -> None:
    response = client.get("/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert {c["name"]: c["ok"] for c in body["components"]} == {"database": True, "job_queue": True}


def test_ready_reports_database_down_but_health_stays_up(app: FastAPI, client: TestClient) -> None:
    app.state.database.ping = lambda: False
    response = client.get("/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert {c["name"]: c["ok"] for c in body["components"]}["database"] is False
    assert client.get("/health").status_code == 200


def test_ready_reports_stopped_queue(settings: Settings) -> None:
    queue = InProcessJobQueue()
    app = create_app(settings, job_queue=queue)
    with TestClient(app) as c:
        c.portal.call(queue.stop)  # type: ignore[union-attr]
        response = c.get("/ready")
    assert response.status_code == 503
    components = {x["name"]: x for x in response.json()["components"]}
    assert components["job_queue"]["ok"] is False


def test_request_id_generated_and_propagated(client: TestClient) -> None:
    generated = client.get("/health").headers["X-Request-ID"]
    assert len(generated) == 32
    assert (
        client.get("/health", headers={"X-Request-ID": "abc-123"}).headers["X-Request-ID"]
        == "abc-123"
    )
    # Unsafe values (log injection) are replaced.
    unsafe = client.get("/health", headers={"X-Request-ID": "bad id\n"}).headers["X-Request-ID"]
    assert unsafe != "bad id\n"
    assert len(unsafe) == 32


def test_app_error_uses_envelope_without_internal_detail(client: TestClient) -> None:
    response = client.get("/_test/missing", headers={"X-Request-ID": "req-42"})
    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "code": "not_found",
            "message": "The requested resource was not found.",
            "request_id": "req-42",
        }
    }
    assert "internal detail" not in response.text


def test_unhandled_error_is_generic_500(client: TestClient) -> None:
    response = client.get("/_test/crash")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "secret" not in response.text
    assert "ghp_" not in response.text


def test_unknown_route_uses_envelope(client: TestClient) -> None:
    response = client.get("/does-not-exist")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_validation_error_does_not_echo_input(client: TestClient) -> None:
    response = client.post("/_test/validate", json={"count": "ghp_secretvalue"})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["details"][0]["loc"] == "body.count"
    assert "ghp_secretvalue" not in response.text


def test_admin_api_key_required(client: TestClient) -> None:
    assert client.get("/_test/admin").status_code == 401
    assert client.get("/_test/admin", headers={"X-API-Key": "wrong"}).status_code == 401
    ok = client.get("/_test/admin", headers={"X-API-Key": "test-admin-key-123"})
    assert ok.status_code == 200


def test_admin_api_fails_closed_without_configured_key(settings: Settings) -> None:
    app = create_app(settings.model_copy(update={"admin_api_key": None}))
    _add_test_routes(app)
    with TestClient(app) as c:
        response = c.get("/_test/admin", headers={"X-API-Key": "anything"})
    assert response.status_code == 503


def test_openapi_available(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    assert schema["info"]["title"] == "Self-Healing Patch Agent"
    assert {"/health", "/ready"} <= set(schema["paths"])
    assert client.get("/docs").status_code == 200


def test_startup_creates_schema_and_recovers_runs(settings: Settings) -> None:
    app = create_app(settings)
    with TestClient(app):
        service: RunService = app.state.run_service
        run = service.register_run(NewRun(repository="octo/demo", workflow_run_id=1))
    # Simulated restart: the RECEIVED run is failed as interrupted.
    restarted = create_app(settings)
    _add_test_routes(restarted)
    with TestClient(restarted) as c:
        assert c.get("/_test/runs").json() == {"total": 1}
        assert restarted.state.run_service.get_run(run.id).status.value == "FAILED"
