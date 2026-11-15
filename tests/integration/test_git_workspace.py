from __future__ import annotations

import base64
import os
import subprocess
from pathlib import Path

import pytest

from app.infrastructure.git.runner import GitCommandError, GitRunner, GitTimeoutError
from app.infrastructure.git.workspace import (
    BranchExistsError,
    CommitMismatchError,
    CommitNotFoundError,
    GitWorkspace,
    NotTrackedError,
    RefChangedError,
    SpecialFileError,
    WorkspaceDirtyError,
    WorkspaceManager,
    WorkspacePathError,
    github_clone_source,
)
from tests.gitutil import add_index_entry, git, make_git_repo, requires_git

pytestmark = requires_git

FILES = {"src/calc.py": "def add(a, b):\n    return a + c\n", "README.md": "demo\n"}
FIX = (
    "--- a/src/calc.py\n+++ b/src/calc.py\n@@ -1,2 +1,2 @@\n"
    " def add(a, b):\n-    return a + c\n+    return a + b\n"
)


@pytest.fixture
def runner(tmp_path: Path) -> GitRunner:
    return GitRunner(sandbox_dir=tmp_path / "sandbox", timeout_seconds=60)


@pytest.fixture
def source(tmp_path: Path) -> tuple[Path, str]:
    return make_git_repo(tmp_path / "source", FILES)


def _create(
    tmp_path: Path, runner: GitRunner, source: tuple[Path, str], run_id: str = "run1"
) -> GitWorkspace:
    return GitWorkspace.create(
        root=tmp_path / "ws",
        run_id=run_id,
        source=str(source[0]),
        commit_sha=source[1],
        runner=runner,
    )


# ------------------------------------------------------------------ creation
def test_workspace_created_on_isolated_branch(
    tmp_path: Path, runner: GitRunner, source: tuple[Path, str]
) -> None:
    ws = _create(tmp_path, runner, source)
    assert ws.path == (tmp_path / "ws" / "run1").resolve()
    assert ws.current_branch() == "self-healing/run1"
    assert ws.head_sha() == source[1]
    assert ws.default_branch == "main"
    assert ws.default_branch_sha == source[1]
    assert ws.prepare_ms >= 0
    assert ws.status() == []
    assert ws.entry("src/calc.py").is_regular
    assert not (ws.path / ".git" / "hooks").exists()  # empty template: no sample hooks


def test_source_repository_is_never_modified(
    tmp_path: Path, runner: GitRunner, source: tuple[Path, str]
) -> None:
    ws = _create(tmp_path, runner, source)
    ws.apply_diff(FIX)
    ws.commit(["src/calc.py"], "fix", author_name="bot", author_email="bot@localhost")
    assert git(source[0], "rev-parse", "HEAD") == source[1]
    assert git(source[0], "branch", "--list") == "* main"
    assert git(source[0], "status", "--porcelain") == ""


def test_unknown_commit(tmp_path: Path, runner: GitRunner, source: tuple[Path, str]) -> None:
    with pytest.raises(CommitNotFoundError):
        GitWorkspace.create(
            root=tmp_path / "ws",
            run_id="r",
            source=str(source[0]),
            commit_sha="f" * 40,
            runner=runner,
        )
    assert not (tmp_path / "ws" / "r").exists()  # partial workspace removed


@pytest.mark.parametrize("sha", ["abc123", "A" * 40, "g" * 40, "", "HEAD"])
def test_commit_sha_must_be_full_lowercase_hex(
    tmp_path: Path, runner: GitRunner, source: tuple[Path, str], sha: str
) -> None:
    with pytest.raises(CommitMismatchError):
        GitWorkspace.create(
            root=tmp_path / "ws", run_id="r", source=str(source[0]), commit_sha=sha, runner=runner
        )


def test_tree_sha_is_not_a_commit(
    tmp_path: Path, runner: GitRunner, source: tuple[Path, str]
) -> None:
    tree = git(source[0], "rev-parse", "HEAD^{tree}")
    with pytest.raises((CommitNotFoundError, CommitMismatchError)):
        GitWorkspace.create(
            root=tmp_path / "ws", run_id="r", source=str(source[0]), commit_sha=tree, runner=runner
        )


def test_existing_repair_branch_is_not_reused(
    tmp_path: Path, runner: GitRunner, source: tuple[Path, str]
) -> None:
    git(source[0], "branch", "self-healing/run1")
    with pytest.raises(BranchExistsError):
        _create(tmp_path, runner, source)


@pytest.mark.parametrize("run_id", ["../escape", "a/b", "", "x" * 65])
def test_run_id_validated(
    tmp_path: Path, runner: GitRunner, source: tuple[Path, str], run_id: str
) -> None:
    with pytest.raises(WorkspacePathError):
        _create(tmp_path, runner, source, run_id=run_id)


def test_stale_workspace_dir_is_replaced(
    tmp_path: Path, runner: GitRunner, source: tuple[Path, str]
) -> None:
    stale = tmp_path / "ws" / "run1"
    stale.mkdir(parents=True)
    (stale / "garbage.txt").write_text("old")
    ws = _create(tmp_path, runner, source)
    assert not (ws.path / "garbage.txt").exists()


def test_older_commit_can_be_targeted(
    tmp_path: Path, runner: GitRunner, source: tuple[Path, str]
) -> None:
    (source[0] / "README.md").write_text("changed\n")
    git(source[0], "commit", "-qam", "second")
    ws = _create(tmp_path, runner, source)  # first commit
    assert ws.read_bytes("README.md") == b"demo\n"
    assert ws.default_branch_sha != source[1]


# ------------------------------------------------------------------ file access
def test_untracked_and_unsafe_paths(
    tmp_path: Path, runner: GitRunner, source: tuple[Path, str]
) -> None:
    ws = _create(tmp_path, runner, source)
    with pytest.raises(NotTrackedError):
        ws.read_bytes("src/missing.py")
    for bad in ("../source/src/calc.py", "/etc/passwd", "src\\calc.py"):
        with pytest.raises(WorkspacePathError):
            ws.read_bytes(bad)


def test_symlink_and_submodule_entries_are_special(
    tmp_path: Path, runner: GitRunner, source: tuple[Path, str]
) -> None:
    add_index_entry(source[0], "120000", "link.py", b"../../outside.py")
    sha = add_index_entry(source[0], "160000", "vendor/lib")
    ws = GitWorkspace.create(
        root=tmp_path / "ws", run_id="r", source=str(source[0]), commit_sha=sha, runner=runner
    )
    assert {e.path: e.mode for e in ws.special_entries()} == {
        "link.py": "120000",
        "vendor/lib": "160000",
    }
    with pytest.raises(SpecialFileError):
        ws.file_path("link.py")
    with pytest.raises(SpecialFileError):
        ws.file_path("vendor/lib")
    # core.symlinks=false: the link is materialised as a plain file, never as a real symlink.
    assert not (ws.path / "link.py").is_symlink()


@pytest.mark.skipif(os.name != "nt", reason="Windows junction")
def test_junction_escape_detected(
    tmp_path: Path, runner: GitRunner, source: tuple[Path, str]
) -> None:
    ws = _create(tmp_path, runner, source)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "calc.py").write_text("SECRET = 1\n")
    import shutil

    shutil.rmtree(ws.path / "src")
    result = subprocess.run(  # noqa: S603 - fixed args, test only
        ["cmd", "/c", "mklink", "/J", str(ws.path / "src"), str(outside)],  # noqa: S607
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        pytest.skip("cannot create junction")
    with pytest.raises(WorkspacePathError, match="junction"):
        ws.read_bytes("src/calc.py")


def test_symlink_escape_detected(
    tmp_path: Path, runner: GitRunner, source: tuple[Path, str]
) -> None:
    ws = _create(tmp_path, runner, source)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "calc.py").write_text("SECRET = 1\n")
    import shutil

    shutil.rmtree(ws.path / "src")
    try:
        (ws.path / "src").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks not permitted on this system")
    with pytest.raises(WorkspacePathError):
        ws.read_bytes("src/calc.py")


# ------------------------------------------------------------------ mutation
def test_apply_commit_and_refs(tmp_path: Path, runner: GitRunner, source: tuple[Path, str]) -> None:
    ws = _create(tmp_path, runner, source)
    ws.apply_diff(FIX)
    assert [(c.status, c.path, c.old_mode, c.new_mode) for c in ws.diff_raw()] == [
        ("M", "src/calc.py", "100644", "100644")
    ]
    assert [(n.path, n.added, n.removed) for n in ws.numstat()] == [("src/calc.py", 1, 1)]
    commit = ws.commit(["src/calc.py"], "fix: x", author_name="bot", author_email="bot@localhost")
    assert commit == ws.head_sha() != source[1]
    assert ws.status() == []
    assert git(ws.path, "rev-parse", "refs/heads/main") == source[1]  # default branch untouched
    assert git(ws.path, "log", "-1", "--format=%an <%ae>") == "bot <bot@localhost>"
    ws.verify_refs()


def test_git_apply_is_atomic(tmp_path: Path, runner: GitRunner, source: tuple[Path, str]) -> None:
    ws = _create(tmp_path, runner, source)
    bad_second_file = FIX + "--- a/README.md\n+++ b/README.md\n@@ -1 +1 @@\n-nope\n+x\n"
    with pytest.raises(GitCommandError):
        ws.apply_diff(bad_second_file)
    assert ws.status() == []  # first file was NOT modified
    assert ws.read_bytes("src/calc.py") == FILES["src/calc.py"].encode()


def test_apply_has_no_fuzz(tmp_path: Path, runner: GitRunner, source: tuple[Path, str]) -> None:
    ws = _create(tmp_path, runner, source)
    shifted = FIX.replace("@@ -1,2 +1,2 @@", "@@ -1,2 +1,2 @@").replace(
        " def add(a, b):", " def add(x, y):"
    )
    with pytest.raises(GitCommandError):
        ws.apply_diff(shifted)


def test_dirty_detection_and_rollback(
    tmp_path: Path, runner: GitRunner, source: tuple[Path, str]
) -> None:
    ws = _create(tmp_path, runner, source)
    (ws.path / "README.md").write_text("tampered\n")
    (ws.path / "new_file.py").write_text("x = 1\n")
    with pytest.raises(WorkspaceDirtyError):
        ws.ensure_clean()
    ws.rollback()
    ws.ensure_clean()
    assert ws.read_bytes("README.md") == b"demo\n"
    assert not (ws.path / "new_file.py").exists()


def test_commit_refuses_wrong_branch(
    tmp_path: Path, runner: GitRunner, source: tuple[Path, str]
) -> None:
    ws = _create(tmp_path, runner, source)
    git(ws.path, "checkout", "-q", "main")
    ws.apply_diff(FIX)
    with pytest.raises(RefChangedError):
        ws.commit(["src/calc.py"], "x", author_name="b", author_email="b@x")


def test_default_branch_modification_detected(
    tmp_path: Path, runner: GitRunner, source: tuple[Path, str]
) -> None:
    ws = _create(tmp_path, runner, source)
    ws.verify_refs()
    ws.apply_diff(FIX)
    ws.commit(["src/calc.py"], "x", author_name="b", author_email="b@x")
    git(ws.path, "update-ref", "refs/heads/main", ws.head_sha())  # simulate tampering
    with pytest.raises(RefChangedError):
        ws.verify_refs()


# ------------------------------------------------------------------ hardening
def test_hooks_never_run(tmp_path: Path, runner: GitRunner, source: tuple[Path, str]) -> None:
    ws = _create(tmp_path, runner, source)
    hooks = ws.path / ".git" / "hooks"
    hooks.mkdir(parents=True, exist_ok=True)
    marker = tmp_path / "hook-ran"
    for name in ("pre-commit", "commit-msg", "post-commit", "post-checkout"):
        script = hooks / name
        script.write_text(f"#!/bin/sh\necho ran > '{marker.as_posix()}'\n")
        script.chmod(0o755)
    ws.apply_diff(FIX)
    ws.commit(["src/calc.py"], "x", author_name="b", author_email="b@x")
    assert not marker.exists()


def test_user_global_config_is_ignored(
    tmp_path: Path, runner: GitRunner, source: tuple[Path, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A malicious global config (alias/filter/hooksPath) must not affect the runner."""
    marker = tmp_path / "filter-ran"
    evil = tmp_path / "evil.gitconfig"
    evil.write_text(
        '[filter "evil"]\n'
        f"\tsmudge = sh -c 'echo x > {marker.as_posix()}; cat'\n"
        "\trequired = true\n"
        f"[core]\n\thooksPath = {tmp_path.as_posix()}/evil-hooks\n"
    )
    (source[0] / ".gitattributes").write_text("*.py filter=evil\n")
    git(source[0], "add", ".gitattributes")
    git(source[0], "commit", "-qm", "attrs")
    sha = git(source[0], "rev-parse", "HEAD")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(evil))
    monkeypatch.setenv("HOME", str(tmp_path))
    ws = GitWorkspace.create(
        root=tmp_path / "ws", run_id="r", source=str(source[0]), commit_sha=sha, runner=runner
    )
    assert ws.read_bytes("src/calc.py") == FILES["src/calc.py"].encode()
    assert not marker.exists()


def test_timeout_is_reported(
    tmp_path: Path, runner: GitRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    def slow(*args: object, **kwargs: object) -> None:
        raise subprocess.TimeoutExpired(cmd="git", timeout=1)

    monkeypatch.setattr(subprocess, "run", slow)
    with pytest.raises(GitTimeoutError, match="timed out"):
        runner.run(["status"], cwd=tmp_path)


def test_command_failure_has_redacted_stderr(tmp_path: Path, runner: GitRunner) -> None:
    token = "ghp_" + "Z" * 36
    with pytest.raises(GitCommandError) as excinfo:
        runner.run(
            [
                "clone",
                "--",
                f"https://x-access-token:{token}@invalid.invalid/repo.git",
                str(tmp_path / "c"),
            ],
            cwd=tmp_path,
            timeout=30,
        )
    assert token not in str(excinfo.value)
    assert token not in excinfo.value.stderr
    assert excinfo.value.returncode != 0


def test_git_code_never_uses_a_shell() -> None:
    import ast
    import inspect

    from app.infrastructure.git import runner, workspace

    for module in (runner, workspace):
        tree = ast.parse(inspect.getsource(module))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for keyword in node.keywords:
                    if keyword.arg == "shell":
                        assert isinstance(keyword.value, ast.Constant)
                        assert keyword.value.value is False
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                assert name not in ("system", "popen", "check_output_shell")


# ------------------------------------------------------------------ clone source / manager
def test_github_clone_source_keeps_token_out_of_url() -> None:
    token = "ghp_" + "Q" * 36
    source = github_clone_source("octo/demo", token)
    assert source.url == "https://github.com/octo/demo.git"
    assert token not in source.url
    assert source.auth_env is not None
    assert source.auth_env["GIT_CONFIG_KEY_0"] == "http.https://github.com/.extraHeader"
    header = source.auth_env["GIT_CONFIG_VALUE_0"].removeprefix("Authorization: Basic ")
    assert base64.b64decode(header).decode() == f"x-access-token:{token}"


def test_clone_source_token_not_sent_to_other_hosts() -> None:
    assert (
        github_clone_source("octo/demo", "t" * 40, clone_url="https://evil.example/x.git").auth_env
        is None
    )
    assert github_clone_source("octo/demo", None).auth_env is None
    assert github_clone_source("octo/demo", "t", clone_url="C:/repos/demo").url == "C:/repos/demo"


def test_manager_caches_and_discards(tmp_path: Path, source: tuple[Path, str]) -> None:
    from app.infrastructure.git.workspace import CloneSource

    manager = WorkspaceManager(
        root=tmp_path / "ws",
        runner_factory=lambda: GitRunner(sandbox_dir=tmp_path / "sb"),
        source_for=lambda _repo: CloneSource(url=str(source[0])),
    )
    first = manager.prepare("run1", source[1], "octo/demo")
    assert manager.prepare("run1", source[1], "octo/demo") is first
    assert manager.get("run1") is first
    manager.discard("run1")
    assert not first.path.exists()
    assert manager.get("run1") is None


# ------------------------------------------------------------------ attempts: reset + archive
def _archive_files(data: bytes) -> dict[str, str]:
    import io
    import tarfile

    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        return {
            m.name: tar.extractfile(m).read().decode()  # type: ignore[union-attr]
            for m in tar.getmembers()
            if m.isfile()
        }


def test_reset_to_base_discards_previous_attempt(
    tmp_path: Path, runner: GitRunner, source: tuple[Path, str]
) -> None:
    ws = _create(tmp_path, runner, source)
    assert ws.reset_to_base() is None  # nothing to discard yet
    ws.apply_diff(FIX)
    attempt_commit = ws.commit(
        ["src/calc.py"], "attempt 1", author_name="bot", author_email="bot@localhost"
    )
    (ws.path / "untracked.txt").write_bytes(b"leftover")
    (ws.path / "__pycache__").mkdir()
    (ws.path / "__pycache__" / "x.pyc").write_bytes(b"\0")

    discarded = ws.reset_to_base()
    assert discarded == attempt_commit
    assert ws.head_sha() == source[1]
    assert ws.current_branch() == "self-healing/run1"
    assert ws.status() == []
    assert not (ws.path / "untracked.txt").exists()
    assert not (ws.path / "__pycache__").exists()
    assert (ws.path / "src/calc.py").read_bytes() == FILES["src/calc.py"].encode()
    assert ws.tree_sha("HEAD") == ws.tree_sha(source[1])
    # kept locally for traceability, never on a branch
    kept = git(ws.path, "rev-parse", f"refs/self-healing/attempts/{attempt_commit[:12]}")
    assert kept == attempt_commit
    assert git(source[0], "rev-parse", "HEAD") == source[1]


def test_reset_to_base_refuses_when_branch_switched(
    tmp_path: Path, runner: GitRunner, source: tuple[Path, str]
) -> None:
    ws = _create(tmp_path, runner, source)
    git(ws.path, "checkout", "--quiet", "main")
    with pytest.raises(RefChangedError):
        ws.reset_to_base()


def test_archive_contains_committed_tree_only(
    tmp_path: Path, runner: GitRunner, source: tuple[Path, str]
) -> None:
    ws = _create(tmp_path, runner, source)
    ws.apply_diff(FIX)
    commit = ws.commit(["src/calc.py"], "fix", author_name="bot", author_email="bot@localhost")
    (ws.path / "untracked.py").write_bytes(b"secret = 1\n")
    (ws.path / "README.md").write_bytes(b"uncommitted edit\n")

    head = _archive_files(ws.archive())
    assert set(head) == {"src/calc.py", "README.md"}
    assert "return a + b" in head["src/calc.py"]
    assert head["README.md"] == "demo\n"  # committed content, not the working tree
    assert _archive_files(ws.archive(commit)) == head
    base = _archive_files(ws.archive(source[1]))
    assert "return a + c" in base["src/calc.py"]


@pytest.mark.parametrize("ref", ["main", "HEAD~1", "--output=/tmp/x", "abc123"])
def test_archive_rejects_symbolic_or_option_refs(
    tmp_path: Path, runner: GitRunner, source: tuple[Path, str], ref: str
) -> None:
    ws = _create(tmp_path, runner, source)
    with pytest.raises(WorkspacePathError):
        ws.archive(ref)
