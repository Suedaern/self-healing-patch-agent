"""Full workflow without network: signed webhook -> GitHub API (mocked HTTP, real GitHubClient)
-> logs -> analysis -> patch -> isolated workspace -> baseline + patched tests -> VERIFIED ->
real ``git push`` to a local bare repository -> draft pull request -> PR_CREATED.

The bare repository plays GitHub's git remote; the REST endpoints read its refs, so the branch
the PR points to is exactly what was pushed. No real GitHub is contacted.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.domain.enums import PullRequestState, RepairOutcomeKind, RunStatus
from app.domain.testing import ProjectTestRunner, TestRunStatus
from app.infrastructure.database.repositories import (
    PullRequestOperationRepository,
    RepairOutcomeRepository,
)
from app.infrastructure.docker.test_runner import DockerRunnerConfig, DockerTestRunner
from app.infrastructure.git.publisher import GitBranchPublisher
from app.infrastructure.git.runner import GitRunner
from app.infrastructure.github.client import GitHubClient
from app.llm.base import LLMRequest
from app.llm.mock_provider import MockLLMProvider
from app.main import create_app
from app.services.pull_requests.content import validate_content
from app.services.testing.fake_runner import FakeTestRunner, OracleRule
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
from tests.integration.test_experiments import IMAGE, _docker_ready

pytestmark = requires_git
FIXTURES = Path(__file__).parent.parent / "fixtures" / "logs"
KEY = {"X-API-Key": "test-admin-key-123"}


def _patch(new: str) -> str:
    return json.dumps(
        {
            "patch_format": "block_replacement",
            "target_files": ["src/calc.py"],
            "changes": [{"path": "src/calc.py", "old_block": "return a + c", "new_block": new}],
            "rationale": "add() must use its parameter b.",
            "related_error_category": "NAME_ERROR",
        }
    )


GOOD, WRONG = _patch("return a + b"), _patch("return a * b")
ORACLE = [
    OracleRule(
        TestRunStatus.FAILED,
        contains={"src/calc.py": "return a + c"},
        outcomes={
            "tests/test_calc.py::test_add": "failed",
            "tests/test_calc.py::test_sub": "passed",
        },
        messages={"tests/test_calc.py::test_add": "NameError: name 'c' is not defined"},
    ),
    OracleRule(
        TestRunStatus.PASSED,
        contains={"src/calc.py": "    return a + b\n\n\ndef sub"},
        outcomes={
            "tests/test_calc.py::test_add": "passed",
            "tests/test_calc.py::test_sub": "passed",
        },
    ),
    OracleRule(
        TestRunStatus.FAILED,
        outcomes={
            "tests/test_calc.py::test_add": "failed",
            "tests/test_calc.py::test_sub": "passed",
        },
        messages={"tests/test_calc.py::test_add": "AssertionError: assert 2 == 3"},
    ),
]


@pytest.fixture
def source_repo(tmp_path: Path) -> tuple[Path, str]:
    return make_git_repo(
        tmp_path / "upstream",
        {
            "src/__init__.py": "",
            # One bug only (add); the shared fixture's sub() is also wrong, which real
            # Docker runs (correctly) refuse to verify.
            "src/calc.py": CALC_SOURCE.replace(
                "def sub(a, b):\n    return a + b", "def sub(a, b):\n    return a - b"
            ),
            "tests/test_calc.py": CALC_TEST,
            "requirements.txt": "pytest\n",
        },
    )


@pytest.fixture
def remote(tmp_path: Path, source_repo: tuple[Path, str]) -> Path:
    bare = tmp_path / "github-remote.git"
    git(tmp_path, "clone", "--bare", "--quiet", str(source_repo[0]), str(bare))
    return bare


class GitHubState:
    """Mocked GitHub REST API backed by the bare repository's refs."""

    def __init__(self, bare: Path, head_sha: str) -> None:
        self.bare = bare
        self.head_sha = head_sha
        self.pulls: list[dict[str, Any]] = []
        self.created: list[dict[str, Any]] = []
        self.create_status = 201

    def ref(self, name: str) -> str | None:
        try:
            return git(self.bare, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}")
        except Exception:
            return None

    def branch(self, request: httpx.Request) -> httpx.Response:
        name = request.url.path.split("/branches/", 1)[1].replace("%2F", "/")
        sha = self.ref(name)
        if sha is None:
            return httpx.Response(404, json={"message": "Branch not found"})
        return httpx.Response(200, json={"name": name, "commit": {"sha": sha}})

    def list_pulls(self, request: httpx.Request) -> httpx.Response:
        head = request.url.params["head"].split(":", 1)[1]
        return httpx.Response(200, json=[p for p in self.pulls if p["head"]["ref"] == head])

    def create_pull(self, request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        self.created.append(payload)
        if self.create_status != 201:
            return httpx.Response(self.create_status, json={"message": "Resource not accessible"})
        number = len(self.pulls) + 1
        pull = {
            "number": number,
            "html_url": f"https://github.com/{REPO}/pull/{number}",
            "state": "open",
            "draft": payload["draft"],
            "merged_at": None,
            "head": {
                "ref": payload["head"],
                "sha": self.ref(payload["head"]),
                "repo": {"full_name": REPO},
            },
            "base": {"ref": payload["base"]},
        }
        self.pulls.append(pull)
        return httpx.Response(201, json=pull)


@pytest.fixture
def github(source_repo: tuple[Path, str], remote: Path) -> Iterator[GitHubState]:
    state = GitHubState(remote, source_repo[1])
    run_url = f"{API}/repos/{REPO}/actions/runs/42"
    blob = "https://blob.example.net/logs.zip"
    archive = make_zip({"0_test.txt": (FIXTURES / "name_error_pytest.log").read_text()})
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as router:
        router.get(run_url).respond(200, json=workflow_run_json(head_sha=source_repo[1]))
        router.get(f"{run_url}/jobs").respond(200, json=jobs_json())
        router.get(f"{run_url}/logs").respond(302, headers={"Location": blob})
        router.get(blob).respond(200, content=archive)
        router.get(f"{API}/repos/{REPO}").respond(
            200, json={"full_name": REPO, "default_branch": "main", "permissions": {"push": True}}
        )
        router.get(url__startswith=f"{API}/repos/{REPO}/branches/").mock(side_effect=state.branch)
        router.get(url__startswith=f"{API}/repos/{REPO}/compare/").respond(
            200, json={"status": "identical", "ahead_by": 0, "behind_by": 0}
        )
        router.get(f"{API}/repos/{REPO}/pulls").mock(side_effect=state.list_pulls)
        router.post(f"{API}/repos/{REPO}/pulls").mock(side_effect=state.create_pull)
        yield state


def _client() -> GitHubClient:
    return GitHubClient(repository=REPO, token=TOKEN, base_url=API, sleep=lambda _s: None)


def _app(
    settings: Settings,
    source: Path,
    remote: Path,
    tmp_path: Path,
    patches: list[str],
    runner: ProjectTestRunner,
) -> Any:
    replies = iter(patches)

    def respond(request: LLMRequest) -> str:
        if "patch-generation component" in request.messages[0].content:
            return next(replies)
        return analysis_json()

    configured = settings.model_copy(
        update={
            "github_webhook_secret": SecretStr(WEBHOOK_SECRET),
            "github_repository": REPO,
            "github_token": SecretStr(TOKEN),
            "llm_model": "mock-model",
            "git_clone_url": str(source),
            "pr_enabled": True,
            "experiment_id": "e2e6",
        }
    )
    git_runner = GitRunner(sandbox_dir=tmp_path / "push-sandbox", timeout_seconds=60)
    return create_app(
        configured,
        ci_gateway_factory=_client,
        llm_provider_factory=lambda: MockLLMProvider(respond),
        test_runner=runner,
        pull_request_gateway_factory=_client,
        branch_publisher=GitBranchPublisher(runner_factory=lambda: git_runner, url=str(remote)),
    )


def _webhook(app: Any, head_sha: str) -> tuple[str, Any]:
    with TestClient(app) as client:
        raw = to_body(webhook_payload(head_sha=head_sha))
        response = client.post("/webhooks/github", content=raw, headers=signed_headers(raw))
        assert response.status_code == 202
        run_id = response.json()["run_id"]
        client.portal.call(app.state.job_queue.join)  # type: ignore[union-attr]
        detail = client.get(f"/runs/{run_id}", headers=KEY).json()
    return run_id, detail


def test_webhook_to_draft_pull_request(
    settings: Settings,
    source_repo: tuple[Path, str],
    remote: Path,
    github: GitHubState,
    tmp_path: Path,
) -> None:
    app = _app(settings, source_repo[0], remote, tmp_path, [WRONG, GOOD], FakeTestRunner(ORACLE))
    run_id, detail = _webhook(app, source_repo[1])
    runs = app.state.run_service
    transitions = [t.to_status for t in runs.list_transitions(run_id)]
    assert transitions[:4] == [
        RunStatus.RECEIVED,
        RunStatus.VALIDATING,
        RunStatus.FETCHING_CONTEXT,
        RunStatus.ANALYZING,
    ]
    assert transitions[-3:] == [RunStatus.TESTING, RunStatus.VERIFIED, RunStatus.PR_CREATED]
    assert RunStatus.REPAIRING in transitions  # first patch failed its tests

    with app.state.database.session() as session:
        outcome = RepairOutcomeRepository(session).get_for_run(run_id)
        op = PullRequestOperationRepository(session).get_for_run(run_id)
    assert outcome is not None
    assert outcome.outcome is RepairOutcomeKind.VERIFIED
    assert outcome.attempts_used == 2
    assert op is not None
    assert op.state is PullRequestState.PR_CREATED
    branch = f"self-healing/{run_id}"
    assert github.ref(branch) == outcome.verified_commit_sha  # pushed == tested
    assert github.ref("main") == source_repo[1]  # default branch untouched

    [payload] = github.created
    assert payload["head"] == branch
    assert payload["base"] == "main"
    assert payload["draft"] is True
    assert payload["maintainer_can_modify"] is False
    validate_content(payload["title"], payload["body"])
    assert TOKEN not in json.dumps(payload)
    assert "Repair attempts used: 2 of 3" in payload["body"]

    assert detail["status"] == "PR_CREATED"
    assert detail["pr_url"] == f"https://github.com/{REPO}/pull/1"
    assert detail["pull_request"]["state"] == "PR_CREATED"
    assert detail["pull_request"]["draft"] is True


def test_webhook_pr_forbidden_is_a_traceable_failure(
    settings: Settings,
    source_repo: tuple[Path, str],
    remote: Path,
    github: GitHubState,
    tmp_path: Path,
) -> None:
    github.create_status = 403
    app = _app(settings, source_repo[0], remote, tmp_path, [GOOD], FakeTestRunner(ORACLE))
    run_id, detail = _webhook(app, source_repo[1])
    assert detail["status"] == "FAILED"
    assert detail["failure_reason"].startswith("pr_failed: github_forbidden")
    assert detail["pull_request"]["state"] == "FAILED"
    assert github.ref(f"self-healing/{run_id}") is not None  # pushed branch kept for humans
    with app.state.database.session() as session:
        outcome = RepairOutcomeRepository(session).get_for_run(run_id)
    assert outcome is not None
    assert outcome.outcome is RepairOutcomeKind.VERIFIED


def test_webhook_failed_repair_never_touches_github(
    settings: Settings,
    source_repo: tuple[Path, str],
    remote: Path,
    github: GitHubState,
    tmp_path: Path,
) -> None:
    app = _app(
        settings,
        source_repo[0],
        remote,
        tmp_path,
        [WRONG, _patch("return b"), _patch("return a - b")],
        FakeTestRunner(ORACLE),
    )
    run_id, detail = _webhook(app, source_repo[1])
    assert detail["status"] == "FAILED"
    assert detail["failure_reason"].startswith("repair_failed: max_attempts_exceeded")
    assert detail["pull_request"] is None
    assert github.created == []
    assert github.ref(f"self-healing/{run_id}") is None


@pytest.mark.docker
def test_webhook_to_pull_request_with_real_docker(
    settings: Settings,
    source_repo: tuple[Path, str],
    remote: Path,
    github: GitHubState,
    tmp_path: Path,
) -> None:
    if not _docker_ready():
        pytest.skip(f"docker daemon or image {IMAGE} missing")
    runner = DockerTestRunner(DockerRunnerConfig(image=IMAGE, test_timeout_seconds=120))
    app = _app(settings, source_repo[0], remote, tmp_path, [WRONG, GOOD], runner)
    run_id, detail = _webhook(app, source_repo[1])
    assert detail["status"] == "PR_CREATED", detail["failure_reason"]
    with app.state.database.session() as session:
        outcome = RepairOutcomeRepository(session).get_for_run(run_id)
    assert outcome is not None
    assert github.ref(f"self-healing/{run_id}") == outcome.verified_commit_sha
    assert github.created[0]["draft"] is True
    assert "runner `docker`" in github.created[0]["body"]
