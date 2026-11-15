"""End to end without network: signed webhook -> mocked GitHub API (run, jobs, logs) ->
isolated clone of a local git repository -> classifier + context -> mock LLM analysis ->
mock LLM patch -> validated, applied and committed on ``self-healing/<run-id>``."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
import respx
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.domain.enums import AnalysisOutcome, AttemptOutcome, ErrorType, PatchOutcome, RunStatus
from app.infrastructure.database.repositories import (
    AnalysisRecordRepository,
    PatchRecordRepository,
)
from app.infrastructure.github.client import GitHubClient
from app.infrastructure.storage.artifacts import ArtifactStore
from app.llm.base import LLMRequest
from app.llm.mock_provider import MockLLMProvider
from app.main import create_app
from app.services.analysis_service import PROMPT_ARTIFACT
from app.services.metrics_summary import summarize_patches
from app.services.patch_service import PATCH_DIFF_ARTIFACT
from tests.gitutil import git, make_git_repo, requires_git
from tests.helpers import (
    API,
    CALC_SOURCE,
    CALC_TEST,
    REPO,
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

pytestmark = requires_git
FIXTURES = Path(__file__).parent.parent / "fixtures" / "logs"


@pytest.fixture
def source_repo(tmp_path: Path) -> tuple[Path, str]:
    return make_git_repo(
        tmp_path / "upstream",
        {
            "src/__init__.py": "",
            "src/calc.py": CALC_SOURCE,
            "tests/test_calc.py": CALC_TEST,
            "requirements.txt": "pytest\n",
            ".env": f"GITHUB_TOKEN={TOKEN}\n",
        },
    )


@pytest.fixture
def e2e_settings(settings: Settings, source_repo: tuple[Path, str]) -> Settings:
    return settings.model_copy(
        update={
            "github_webhook_secret": SecretStr(WEBHOOK_SECRET),
            "github_repository": REPO,
            "github_token": SecretStr(TOKEN),
            "llm_model": "mock-model",
            "experiment_id": "e2e",
            "git_clone_url": str(source_repo[0]),  # offline clone source
        }
    )


@pytest.fixture
def github(source_repo: tuple[Path, str]) -> Iterator[respx.MockRouter]:
    run_url = f"{API}/repos/{REPO}/actions/runs/42"
    blob = "https://blob.example.net/logs.zip"
    archive = make_zip({"0_test.txt": (FIXTURES / "name_error_pytest.log").read_text()})
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as router:
        router.get(run_url).respond(200, json=workflow_run_json(head_sha=source_repo[1]))
        router.get(f"{run_url}/jobs").respond(200, json=jobs_json())
        router.get(f"{run_url}/logs").respond(302, headers={"Location": blob})
        router.get(blob).respond(200, content=archive)
        yield router


def _gateway() -> GitHubClient:
    return GitHubClient(repository=REPO, token=TOKEN, base_url=API, sleep=lambda _s: None)


PATCH = json.dumps(
    {
        "patch_format": "block_replacement",
        "target_files": ["src/calc.py"],
        "changes": [
            {"path": "src/calc.py", "old_block": "return a + c", "new_block": "return a + b"}
        ],
        "rationale": "add() must use its parameter b.",
        "related_error_category": "NAME_ERROR",
    }
)


def test_webhook_to_patch_on_isolated_branch(
    e2e_settings: Settings, github: respx.MockRouter, source_repo: tuple[Path, str]
) -> None:
    def respond(request: LLMRequest) -> str:
        system = request.messages[0].content
        return PATCH if "patch-generation component" in system else analysis_json()

    provider = MockLLMProvider(respond, input_tokens=700, output_tokens=90)
    app = create_app(
        e2e_settings, ci_gateway_factory=_gateway, llm_provider_factory=lambda: provider
    )
    with TestClient(app) as client:
        raw = to_body(webhook_payload(head_sha=source_repo[1]))
        response = client.post("/webhooks/github", content=raw, headers=signed_headers(raw))
        assert response.status_code == 202
        run_id = response.json()["run_id"]
        client.portal.call(app.state.job_queue.join)  # type: ignore[union-attr]
        service = app.state.run_service
        run = service.get_run(run_id)
        transitions = [t.to_status for t in service.list_transitions(run_id)]
        attempts = service.list_attempts(run_id)
        with app.state.database.session() as session:
            [analysis] = AnalysisRecordRepository(session).list_records(run_id=run_id)
            [patch] = PatchRecordRepository(session).list_records(run_id=run_id)
        workspace = app.state.workspace_manager.get(run_id)

    assert transitions == [
        RunStatus.RECEIVED,
        RunStatus.VALIDATING,
        RunStatus.FETCHING_CONTEXT,
        RunStatus.ANALYZING,
        RunStatus.PATCH_GENERATED,
        RunStatus.PATCH_APPLIED,
        RunStatus.FAILED,
    ]
    assert run.failure_reason.startswith("test_stage_unavailable")
    assert run.error_type is ErrorType.NAME_ERROR
    assert run.branch_name == f"self-healing/{run_id}"
    assert [a.outcome for a in attempts] == [AttemptOutcome.READY_FOR_TESTING]

    assert analysis.outcome is AnalysisOutcome.SUCCESS
    assert analysis.context_files == 2  # src/calc.py + tests/test_calc.py, read from the clone
    assert patch.outcome is PatchOutcome.APPLIED
    assert patch.analysis_record_id == analysis.id
    assert patch.base_commit_sha == source_repo[1]

    # The fix lives only on the isolated branch of the isolated clone.
    assert workspace.current_branch() == f"self-healing/{run_id}"
    assert b"return a + b" in workspace.read_bytes("src/calc.py")
    assert git(workspace.path, "rev-parse", "refs/heads/main") == source_repo[1]
    assert git(source_repo[0], "rev-parse", "HEAD") == source_repo[1]
    assert git(source_repo[0], "branch", "--list") == "* main"
    assert b"return a + c" in (source_repo[0] / "src" / "calc.py").read_bytes()

    store = ArtifactStore(e2e_settings.artifacts_dir)
    assert TOKEN not in json.dumps(store.read_json(run_id, PROMPT_ARTIFACT))
    assert "+    return a + b" in store.path_for(run_id, PATCH_DIFF_ARTIFACT).read_text()

    [summary] = summarize_patches([patch])
    assert summary["patch_generation_rate"] == 1.0
    assert summary["patch_application_rate"] == 1.0
    assert summary["repair_success_rate"] is None  # phase 5


def test_missing_clone_source_fails_run_cleanly(
    e2e_settings: Settings, github: respx.MockRouter, source_repo: tuple[Path, str], tmp_path: Path
) -> None:
    settings = e2e_settings.model_copy(update={"git_clone_url": str(tmp_path / "does-not-exist")})
    app = create_app(
        settings, ci_gateway_factory=_gateway, llm_provider_factory=lambda: MockLLMProvider([])
    )
    with TestClient(app) as client:
        raw = to_body(webhook_payload(head_sha=source_repo[1]))
        run_id = client.post("/webhooks/github", content=raw, headers=signed_headers(raw)).json()[
            "run_id"
        ]
        client.portal.call(app.state.job_queue.join)  # type: ignore[union-attr]
        run = app.state.run_service.get_run(run_id)
    assert run.status is RunStatus.FAILED
    assert run.failure_reason.startswith("git_command_failed")
