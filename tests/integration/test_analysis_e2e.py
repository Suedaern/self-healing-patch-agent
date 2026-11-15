"""End to end without network: signed webhook -> mocked GitHub (runs, jobs, logs, contents)
-> deterministic classifier + context builder -> mock LLM -> records and artifacts."""

from __future__ import annotations

import base64
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import unquote

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.domain.enums import AnalysisOutcome, AttemptOutcome, ErrorType, RunStatus
from app.infrastructure.database.repositories import AnalysisRecordRepository
from app.infrastructure.github.client import GitHubClient
from app.infrastructure.storage.artifacts import ArtifactStore
from app.llm.mock_provider import MockLLMProvider
from app.main import create_app
from app.services.analysis_service import PROMPT_ARTIFACT
from tests.helpers import (
    API,
    CALC_SOURCE,
    CALC_TEST,
    REPO,
    SHA,
    TOKEN,
    WEBHOOK_SECRET,
    analysis_json,
    jobs_json,
    make_zip,
    signed_headers,
    to_body,
    webhook_payload,
    workflow_run_json,
)

FIXTURES = Path(__file__).parent.parent / "fixtures" / "logs"
REPO_FILES = {
    "src/calc.py": CALC_SOURCE,
    "tests/test_calc.py": CALC_TEST,
    "requirements.txt": "pytest\n",
}


@pytest.fixture
def e2e_settings(settings: Settings, tmp_path: Path) -> Settings:
    return settings.model_copy(
        update={
            "github_webhook_secret": SecretStr(WEBHOOK_SECRET),
            "github_repository": REPO,
            "github_token": SecretStr(TOKEN),
            "artifacts_dir": str(tmp_path / "artifacts"),
            "llm_model": "mock-model",
            "experiment_id": "e2e",
        }
    )


@pytest.fixture
def github() -> Iterator[respx.MockRouter]:
    run_url = f"{API}/repos/{REPO}/actions/runs/42"
    blob = "https://blob.example.net/logs.zip"
    archive = make_zip({"0_test.txt": (FIXTURES / "name_error_pytest.log").read_text()})

    def contents(request: httpx.Request) -> httpx.Response:
        assert request.url.params["ref"] == SHA  # sources read at the exact failing commit
        path = unquote(request.url.path.split("/contents/", 1)[1])
        if path not in REPO_FILES:
            return httpx.Response(404, json={"message": "Not Found"})
        data = REPO_FILES[path].encode()
        return httpx.Response(
            200,
            json={
                "type": "file",
                "encoding": "base64",
                "size": len(data),
                "sha": "f" * 40,
                "content": base64.b64encode(data).decode(),
            },
        )

    with respx.mock(assert_all_mocked=True, assert_all_called=False) as router:
        router.get(run_url).respond(200, json=workflow_run_json())
        router.get(f"{run_url}/jobs").respond(200, json=jobs_json())
        router.get(f"{run_url}/logs").respond(302, headers={"Location": blob})
        router.get(blob).respond(200, content=archive)
        router.get(url__regex=rf"^{API}/repos/{REPO}/contents/.+").mock(side_effect=contents)
        yield router


def _client_factory() -> GitHubClient:
    return GitHubClient(repository=REPO, token=TOKEN, base_url=API, sleep=lambda _s: None)


def test_webhook_to_structured_analysis(e2e_settings: Settings, github: respx.MockRouter) -> None:
    provider = MockLLMProvider([analysis_json()], input_tokens=700, output_tokens=90)
    app = create_app(
        e2e_settings, ci_gateway_factory=_client_factory, llm_provider_factory=lambda: provider
    )
    # Sources are read by github_source_factory(settings); respx intercepts api.github.com.
    with TestClient(app) as client:
        raw = to_body(webhook_payload())
        response = client.post("/webhooks/github", content=raw, headers=signed_headers(raw))
        assert response.status_code == 202
        run_id = response.json()["run_id"]
        client.portal.call(app.state.job_queue.join)  # type: ignore[union-attr]
        service = app.state.run_service
        run = service.get_run(run_id)
        transitions = [t.to_status for t in service.list_transitions(run_id)]
        attempts = service.list_attempts(run_id)
        with app.state.database.session() as session:
            [record] = AnalysisRecordRepository(session).list_records(run_id=run_id)

    assert transitions == [
        RunStatus.RECEIVED,
        RunStatus.VALIDATING,
        RunStatus.FETCHING_CONTEXT,
        RunStatus.ANALYZING,
        RunStatus.FAILED,
    ]
    assert run.failure_reason.startswith("patch_stage_unavailable")
    assert run.error_type is ErrorType.NAME_ERROR
    assert [a.outcome for a in attempts] == [AttemptOutcome.INCOMPLETE]
    assert record.outcome is AnalysisOutcome.SUCCESS
    assert record.experiment_id == "e2e"
    assert (record.input_tokens, record.output_tokens) == (700, 90)
    assert record.context_files == 2  # src/calc.py (error) + tests/test_calc.py (stack frame)

    prompt = ArtifactStore(e2e_settings.artifacts_dir).read_json(run_id, PROMPT_ARTIFACT)
    assert "return a + c" in prompt["user"]
    assert "NameError: name 'c' is not defined" in prompt["user"]
    contents_calls = [c for c in github.calls if "/contents/" in str(c.request.url)]
    requested = {unquote(str(c.request.url.path).split("/contents/")[1]) for c in contents_calls}
    assert ".env" not in requested
    assert requested <= set(REPO_FILES) | {"pyproject.toml", "setup.cfg", "setup.py"}
