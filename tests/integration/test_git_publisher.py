"""Real ``git push`` of verified commits into a local bare repository (stands in for GitHub)."""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from app.infrastructure.git import publisher as publisher_module
from app.infrastructure.git.publisher import (
    GitBranchPublisher,
    GitPushError,
    PushAuthError,
    PushRefusedError,
    PushRejectedError,
    PushTransientError,
    _classify,
)
from app.infrastructure.git.runner import GitCommandError, GitRunner
from app.infrastructure.git.workspace import GitWorkspace, github_clone_source
from tests.gitutil import git, make_git_repo, requires_git

pytestmark = requires_git

FIX = (
    "--- a/calc.py\n+++ b/calc.py\n@@ -1,2 +1,2 @@\n"
    " def add(a, b):\n-    return a + c\n+    return a + b\n"
)
TOKEN = "ghp_" + "P" * 36


@pytest.fixture
def setup(tmp_path: Path) -> tuple[GitWorkspace, Path, str, GitRunner]:
    source, base = make_git_repo(
        tmp_path / "src", {"calc.py": "def add(a, b):\n    return a + c\n"}
    )
    runner = GitRunner(sandbox_dir=tmp_path / "sb", timeout_seconds=60)
    bare = tmp_path / "remote.git"
    runner.run(["clone", "--bare", "--quiet", "--", str(source), str(bare)], cwd=tmp_path)
    ws = GitWorkspace.create(
        root=tmp_path / "ws", run_id="run1", source=str(source), commit_sha=base, runner=runner
    )
    ws.apply_diff(FIX)
    sha = ws.commit(["calc.py"], "fix", author_name="bot", author_email="bot@localhost")
    return ws, bare, sha, runner


def _publisher(runner: GitRunner, url: Path | str, **kw: object) -> GitBranchPublisher:
    return GitBranchPublisher(runner_factory=lambda: runner, url=str(url), **kw)  # type: ignore[arg-type]


def test_pushes_exact_commit_to_repair_branch(
    setup: tuple[GitWorkspace, Path, str, GitRunner],
) -> None:
    ws, bare, sha, runner = setup
    main_before = git(bare, "rev-parse", "refs/heads/main")
    _publisher(runner, bare).push(str(ws.path), sha, "self-healing/run1")
    assert git(bare, "rev-parse", "refs/heads/self-healing/run1") == sha
    assert git(bare, "rev-parse", "refs/heads/main") == main_before  # default branch untouched
    assert git(bare, "for-each-ref", "--format=%(refname)", "refs/tags") == ""


def test_repeated_push_of_same_commit_is_a_no_op(
    setup: tuple[GitWorkspace, Path, str, GitRunner],
) -> None:
    ws, bare, sha, runner = setup
    publisher = _publisher(runner, bare)
    publisher.push(str(ws.path), sha, "self-healing/run1")
    publisher.push(str(ws.path), sha, "self-healing/run1")
    assert git(bare, "rev-parse", "refs/heads/self-healing/run1") == sha


def test_existing_remote_branch_is_never_overwritten(
    setup: tuple[GitWorkspace, Path, str, GitRunner],
) -> None:
    ws, bare, sha, runner = setup
    main = git(bare, "rev-parse", "refs/heads/main")
    other = git(ws.path, "commit-tree", f"{sha}^{{tree}}", "-p", main, "-m", "someone else")
    git(ws.path, "push", "--quiet", str(bare), f"{other}:refs/heads/self-healing/run1")
    with pytest.raises(PushRejectedError):
        _publisher(runner, bare).push(str(ws.path), sha, "self-healing/run1")
    assert git(bare, "rev-parse", "refs/heads/self-healing/run1") == other


@pytest.mark.parametrize(
    "branch",
    [
        "main",
        "master",
        "feature/x",
        "self-healing/../main",
        "+self-healing/run1",
        "self-healing/run1:refs/heads/main",
    ],
)
def test_only_repair_branches_can_be_pushed(
    branch: str, setup: tuple[GitWorkspace, Path, str, GitRunner]
) -> None:
    ws, bare, sha, runner = setup
    with pytest.raises(PushRefusedError):
        _publisher(runner, bare).push(str(ws.path), sha, branch)


def test_configured_default_branch_name_refused(
    setup: tuple[GitWorkspace, Path, str, GitRunner],
) -> None:
    ws, bare, sha, runner = setup
    publisher = _publisher(runner, bare, default_branch_guard=lambda: "self-healing/run1")
    with pytest.raises(PushRefusedError):
        publisher.push(str(ws.path), sha, "self-healing/run1")


def test_dirty_workspace_or_moved_head_refused(
    setup: tuple[GitWorkspace, Path, str, GitRunner],
) -> None:
    ws, bare, sha, runner = setup
    publisher = _publisher(runner, bare)
    with pytest.raises(PushRefusedError, match="HEAD differs"):
        publisher.push(str(ws.path), ws.base_sha, "self-healing/run1")
    with pytest.raises(PushRefusedError, match="40-character"):
        publisher.push(str(ws.path), "abc", "self-healing/run1")
    (ws.path / "calc.py").write_bytes(b"tampered\n")
    with pytest.raises(PushRefusedError, match="uncommitted"):
        publisher.push(str(ws.path), sha, "self-healing/run1")
    with pytest.raises(PushRefusedError, match="unusable"):
        publisher.push(str(ws.path.parent / "missing"), sha, "self-healing/run1")
    assert "self-healing/run1" not in git(bare, "branch", "--list")


def test_wrong_branch_checked_out_refused(
    setup: tuple[GitWorkspace, Path, str, GitRunner],
) -> None:
    ws, bare, sha, runner = setup
    with pytest.raises(PushRefusedError, match="expected"):
        _publisher(runner, bare).push(str(ws.path), sha, "self-healing/other")


def test_token_never_written_to_git_config(
    setup: tuple[GitWorkspace, Path, str, GitRunner],
) -> None:
    ws, bare, sha, runner = setup
    auth = github_clone_source("octo/demo", TOKEN, clone_url="https://github.com/octo/demo.git")
    assert auth.auth_env is not None
    # The header is only sent to github.com; pushing to the local bare remote must still work.
    _publisher(runner, bare, auth_env=lambda: auth.auth_env).push(
        str(ws.path), sha, "self-healing/run1"
    )
    for config in (ws.path / ".git" / "config", bare / "config"):
        assert TOKEN not in config.read_text()
        assert "extraheader" not in config.read_text().lower()


def test_unreachable_remote_is_transient(
    setup: tuple[GitWorkspace, Path, str, GitRunner], tmp_path: Path
) -> None:
    ws, _bare, sha, runner = setup
    with pytest.raises(GitPushError):
        _publisher(runner, tmp_path / "nowhere.git").push(str(ws.path), sha, "self-healing/run1")


@pytest.mark.parametrize(
    ("stderr", "error"),
    [
        (" ! [rejected] self-healing/x -> self-healing/x (fetch first)", PushRejectedError),
        ("remote: error: GH006: Protected branch update failed", PushRejectedError),
        ("remote: Permission to octo/demo.git denied to bot.\nfatal: ... 403", PushAuthError),
        ("fatal: Authentication failed for 'https://github.com/octo/demo.git/'", PushAuthError),
        (
            "fatal: unable to access 'https://github.com/': Could not resolve host",
            PushTransientError,
        ),
        ("fatal: the remote end hung up unexpectedly", PushTransientError),
        ("fatal: something odd", GitPushError),
    ],
)
def test_push_error_classification(stderr: str, error: type[GitPushError]) -> None:
    result = _classify(GitCommandError("push failed", returncode=1, stderr=stderr))
    assert type(result) is error


def test_publisher_never_forces() -> None:
    source = inspect.getsource(publisher_module)
    code = "\n".join(
        line for line in source.splitlines() if not line.strip().startswith(("#", '"'))
    )
    for forbidden in ('"--force"', '"-f"', '"--delete"', '"--mirror"', '"--tags"', 'f"+'):
        assert forbidden not in code, forbidden
