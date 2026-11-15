"""Isolated per-run git workspace.

``GitWorkspace.create`` clones the source into ``<root>/<run_id>`` (never the service's own
checkout), verifies that the requested commit exists and resolves to exactly that SHA, and
checks out a new ``self-healing/<run_id>`` branch at it. Existing branches are never reused or
overwritten. The default branch ref is recorded and verified to stay unchanged. There is no
push, merge, force or delete operation in this module.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import stat
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar

from app.core.file_policy import UnsafePathError, normalize_repo_path
from app.domain.branches import repair_branch_name
from app.infrastructure.git.runner import GitError, GitRunner

logger = logging.getLogger(__name__)

_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_RUN_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
REGULAR_MODES = frozenset({"100644", "100755"})


class WorkspaceError(GitError):
    code = "workspace_error"


class CommitNotFoundError(WorkspaceError):
    code = "commit_not_found"


class CommitMismatchError(WorkspaceError):
    code = "commit_mismatch"


class BranchExistsError(WorkspaceError):
    code = "branch_exists"


class WorkspaceDirtyError(WorkspaceError):
    code = "workspace_dirty"


class WorkspacePathError(WorkspaceError):
    code = "workspace_unsafe_path"


class NotTrackedError(WorkspaceError):
    code = "file_not_tracked"


class SpecialFileError(WorkspaceError):
    """Symlink (120000), submodule (160000) or other non-regular entry."""

    code = "special_file"


class RefChangedError(WorkspaceError):
    code = "ref_changed"


@dataclass(frozen=True, slots=True)
class TrackedEntry:
    path: str
    mode: str
    object_id: str

    @property
    def is_regular(self) -> bool:
        return self.mode in REGULAR_MODES


@dataclass(frozen=True, slots=True)
class RawChange:
    """One entry of ``git diff --raw``: modes, status letter and path."""

    old_mode: str
    new_mode: str
    status: str
    path: str


@dataclass(frozen=True, slots=True)
class NumStat:
    path: str
    added: int | None  # None = binary
    removed: int | None


def _remove_readonly(func: Callable[..., object], path: str, _exc: BaseException) -> None:
    os.chmod(path, stat.S_IWRITE)  # git objects are read-only on Windows
    func(path)


def remove_tree(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path, onexc=_remove_readonly)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(slots=True)
class GitWorkspace:
    path: Path
    runner: GitRunner
    base_sha: str
    branch: str
    default_branch: str | None
    default_branch_sha: str | None
    prepare_ms: int
    env: Mapping[str, str] | None = None
    _entries: dict[str, TrackedEntry] = field(default_factory=dict)

    # ------------------------------------------------------------------ creation
    @classmethod
    def create(
        cls,
        *,
        root: str | Path,
        run_id: str,
        source: str,
        commit_sha: str,
        runner: GitRunner,
        auth_env: Mapping[str, str] | None = None,
        clock: Callable[[], float] = time.perf_counter,
    ) -> GitWorkspace:
        started = clock()
        if not _SHA_RE.fullmatch(commit_sha):
            raise CommitMismatchError("target commit must be a full 40-character lowercase SHA")
        if not _RUN_ID_RE.fullmatch(run_id):
            raise WorkspacePathError(f"invalid run id: {run_id!r}")
        root_path = Path(root).resolve()
        root_path.mkdir(parents=True, exist_ok=True)
        directory = (root_path / run_id).resolve()
        if directory.parent != root_path:
            raise WorkspacePathError("workspace escapes the workspace root")
        remove_tree(directory)  # stale workspace of this run (e.g. after a crash)

        branch = repair_branch_name(run_id)
        runner.run(
            [
                "clone",
                "--no-checkout",
                "--no-recurse-submodules",
                "--quiet",
                "--template",
                str(runner.template_dir),
                "--",
                source,
                str(directory),
            ],
            cwd=root_path,
            env_extra=auth_env,
        )
        ws = cls(
            path=directory,
            runner=runner,
            base_sha=commit_sha,
            branch=branch,
            default_branch=None,
            default_branch_sha=None,
            prepare_ms=0,
            env=auth_env,
        )
        try:
            ws._resolve_commit(commit_sha)
            ws.default_branch, ws.default_branch_sha = ws._default_branch()
            ws._refuse_existing_branch()
            ws._git(["checkout", "--quiet", "--no-recurse-submodules", "-b", branch, commit_sha])
            if ws.head_sha() != commit_sha:
                raise CommitMismatchError("HEAD does not match the requested commit after checkout")
            ws._load_entries()
            ws.ensure_clean()
        except BaseException:
            remove_tree(directory)
            raise
        ws.prepare_ms = max(0, round((clock() - started) * 1000))
        logger.info(
            "workspace prepared",
            extra={"run_id": run_id, "branch": branch, "base_sha": commit_sha, "ms": ws.prepare_ms},
        )
        return ws

    # ------------------------------------------------------------------ git helpers
    def _git(self, args: list[str], *, check: bool = True) -> str:
        return self.runner.run(args, cwd=self.path, check=check, env_extra=self.env).text

    def _rev(self, ref: str) -> str | None:
        result = self.runner.run(
            ["rev-parse", "--verify", "--quiet", ref],
            cwd=self.path,
            check=False,
            env_extra=self.env,
        )
        if result.returncode != 0:
            return None
        return result.text.strip() or None

    def _resolve_commit(self, sha: str) -> None:
        resolved = self._rev(f"{sha}^{{commit}}")
        if resolved is None:
            # Commit may live outside fetched branches (e.g. PR head); GitHub allows SHA fetch.
            fetched = self.runner.run(
                ["fetch", "--quiet", "--no-tags", "--no-recurse-submodules", "origin", "--", sha],
                cwd=self.path,
                check=False,
                env_extra=self.env,
            )
            resolved = self._rev(f"{sha}^{{commit}}") if fetched.returncode == 0 else None
        if resolved is None:
            raise CommitNotFoundError(f"commit {sha} not found in the source repository")
        if resolved != sha:
            raise CommitMismatchError(f"{sha} resolved to a different commit ({resolved})")

    def _default_branch(self) -> tuple[str | None, str | None]:
        head = self.runner.run(
            ["symbolic-ref", "--quiet", "--short", "HEAD"],
            cwd=self.path,
            check=False,
            env_extra=self.env,
        ).text.strip()
        if not head:
            return None, None
        return head, self._rev(f"refs/heads/{head}")

    def _refuse_existing_branch(self) -> None:
        for ref in (f"refs/heads/{self.branch}", f"refs/remotes/origin/{self.branch}"):
            if self._rev(ref) is not None:
                raise BranchExistsError(
                    f"branch {self.branch} already exists; refusing to reuse it"
                )

    def _load_entries(self) -> None:
        output = self.runner.run(
            ["ls-files", "--stage", "-z"], cwd=self.path, env_extra=self.env
        ).stdout.decode("utf-8", errors="surrogateescape")
        self._entries = {}
        for record in output.split("\0"):
            if not record:
                continue
            meta, _, path = record.partition("\t")
            mode, object_id, _stage = meta.split(" ")
            self._entries[path] = TrackedEntry(path=path, mode=mode, object_id=object_id)

    # ------------------------------------------------------------------ inspection
    def head_sha(self) -> str:
        return self._git(["rev-parse", "HEAD"]).strip()

    def current_branch(self) -> str:
        return self._git(["symbolic-ref", "--short", "HEAD"]).strip()

    def entry(self, path: str) -> TrackedEntry:
        normalized = self._normalize(path)
        entry = self._entries.get(normalized)
        if entry is None:
            raise NotTrackedError(f"{normalized} is not tracked at {self.base_sha[:12]}")
        return entry

    def special_entries(self) -> list[TrackedEntry]:
        return [e for e in self._entries.values() if not e.is_regular]

    def _normalize(self, path: str) -> str:
        try:
            return normalize_repo_path(path)
        except UnsafePathError as exc:
            raise WorkspacePathError(f"unsafe path {path!r}: {exc}") from exc

    def file_path(self, path: str) -> Path:
        """Filesystem path of a tracked *regular* file, with symlink/junction escape checks."""
        normalized = self._normalize(path)
        entry = self.entry(normalized)
        if not entry.is_regular:
            raise SpecialFileError(f"{normalized} has git mode {entry.mode} (not a regular file)")
        current = self.path
        for part in normalized.split("/"):
            current = current / part
            if current.is_symlink() or (
                hasattr(os.path, "isjunction") and os.path.isjunction(current)
            ):
                raise WorkspacePathError(f"symlink or junction on path: {normalized}")
        resolved = current.resolve()
        if not resolved.is_relative_to(self.path) or resolved == self.path:
            raise WorkspacePathError(f"path escapes the workspace: {normalized}")
        if not resolved.is_file():
            raise NotTrackedError(f"{normalized} is not a regular file in the working tree")
        return resolved

    def read_bytes(self, path: str) -> bytes:
        return self.file_path(path).read_bytes()

    def file_sha256(self, path: str) -> str:
        return sha256_bytes(self.read_bytes(path))

    def status(self) -> list[tuple[str, str]]:
        output = self._git(
            ["status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames"]
        )
        entries = []
        for record in output.split("\0"):
            if record:
                entries.append((record[:2], record[3:]))
        return entries

    def ensure_clean(self) -> None:
        dirty = self.status()
        if dirty:
            raise WorkspaceDirtyError(
                "unexpected changes in workspace: " + ", ".join(p for _, p in dirty[:5])
            )

    def diff_raw(self) -> list[RawChange]:
        output = self._git(
            ["diff", "--raw", "-z", "--no-renames", "--no-ext-diff", "--no-textconv", "HEAD"]
        )
        parts = output.split("\0")
        changes: list[RawChange] = []
        index = 0
        while index + 1 < len(parts):
            meta, path = parts[index], parts[index + 1]
            index += 2
            if not meta.startswith(":"):
                continue
            old_mode, new_mode, _old, _new, status_letter = meta[1:].split(" ")
            changes.append(RawChange(old_mode, new_mode, status_letter, path))
        return changes

    def numstat(self) -> list[NumStat]:
        output = self._git(
            ["diff", "--numstat", "-z", "--no-renames", "--no-ext-diff", "--no-textconv", "HEAD"]
        )
        stats: list[NumStat] = []
        for record in output.split("\0"):
            if not record:
                continue
            added, removed, path = record.split("\t", 2)
            stats.append(
                NumStat(
                    path=path,
                    added=None if added == "-" else int(added),
                    removed=None if removed == "-" else int(removed),
                )
            )
        return stats

    # ------------------------------------------------------------------ mutation
    def apply_diff(self, diff: str) -> None:
        """``git apply --check`` then ``git apply``. git apply is all-or-nothing: if any hunk
        fails, no file is modified."""
        fd, patch_file = tempfile.mkstemp(prefix="patch-", suffix=".diff", dir=self.runner.sandbox)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(diff.encode("utf-8"))
            # No --recount / -C: hunk headers and context must match exactly.
            self._git(["apply", "--check", "--whitespace=nowarn", "--", patch_file])
            self._git(["apply", "--whitespace=nowarn", "--", patch_file])
        finally:
            Path(patch_file).unlink(missing_ok=True)

    def commit(self, paths: list[str], message: str, *, author_name: str, author_email: str) -> str:
        if self.current_branch() != self.branch:
            raise RefChangedError(f"workspace is not on {self.branch}")
        normalized = [self._normalize(p) for p in paths]
        self._git(["add", "--", *normalized])
        self.runner.run(
            [
                "-c",
                f"user.name={author_name}",
                "-c",
                f"user.email={author_email}",
                "commit",
                "--quiet",
                "--no-verify",
                "--no-gpg-sign",
                "-m",
                message,
            ],
            cwd=self.path,
            env_extra=self.env,
        )
        self.verify_refs()
        return self.head_sha()

    def rollback(self) -> None:
        """Discard uncommitted changes (tracked and untracked) on the repair branch."""
        self._git(["reset", "--hard", "--quiet", "HEAD"])
        self._git(["clean", "-fdxq"])

    def reset_to_base(self) -> str | None:
        """Clean start for the next attempt: the repair branch is moved back to the verified
        base commit and the working tree is cleaned. The previous attempt's commit is kept
        under ``refs/self-healing/attempts/`` (local only) for traceability.

        Returns the discarded commit SHA, if the branch had moved."""
        if self.current_branch() != self.branch:
            raise RefChangedError(f"workspace is not on {self.branch}")
        head = self.head_sha()
        previous: str | None = None
        if head != self.base_sha:
            previous = head
            self._git(["update-ref", f"refs/self-healing/attempts/{head[:12]}", head])
        self._git(["reset", "--hard", "--quiet", self.base_sha])
        self._git(["clean", "-fdxq"])
        if self.head_sha() != self.base_sha:
            raise RefChangedError("reset to base failed")
        if self.tree_sha("HEAD") != self.tree_sha(self.base_sha):
            raise RefChangedError("tree differs from base after reset")
        self.ensure_clean()
        self.verify_refs()
        return previous

    def tree_sha(self, ref: str) -> str:
        return self._git(["rev-parse", f"{ref}^{{tree}}"]).strip()

    def archive(self, ref: str = "HEAD") -> bytes:
        """``git archive`` of a commit: exactly the committed tree, without ``.git`` and
        without untracked files. Used as the test source (never the live working tree)."""
        if ref != "HEAD" and not _SHA_RE.fullmatch(ref):
            raise WorkspacePathError(f"archive ref must be HEAD or a full SHA: {ref!r}")
        return self.runner.run(
            ["archive", "--format=tar", ref], cwd=self.path, env_extra=self.env
        ).stdout

    def verify_refs(self) -> None:
        """The default branch must still point where it did at clone time."""
        if self.default_branch is None:
            return
        current = self._rev(f"refs/heads/{self.default_branch}")
        if current != self.default_branch_sha:
            raise RefChangedError(f"default branch {self.default_branch} was modified")

    def cleanup(self) -> None:
        remove_tree(self.path)


# ------------------------------------------------------------------ manager
@dataclass(frozen=True, slots=True)
class CloneSource:
    url: str
    auth_env: Mapping[str, str] | None = None


class WorkspaceManager:
    """Creates and caches one workspace per run (shared by the analysis and patch stages)."""

    code: ClassVar[str] = "workspace_manager"

    def __init__(
        self,
        *,
        root: str | Path,
        runner_factory: Callable[[], GitRunner],
        source_for: Callable[[str], CloneSource],
    ) -> None:
        self.root = Path(root).resolve()
        self._runner_factory = runner_factory
        self._source_for = source_for
        self._workspaces: dict[str, GitWorkspace] = {}
        self._lock = threading.Lock()

    def prepare(self, run_id: str, commit_sha: str, repository: str) -> GitWorkspace:
        with self._lock:
            existing = self._workspaces.get(run_id)
            if existing is not None and existing.path.exists():
                return existing
        source = self._source_for(repository)
        workspace = GitWorkspace.create(
            root=self.root,
            run_id=run_id,
            source=source.url,
            commit_sha=commit_sha,
            runner=self._runner_factory(),
            auth_env=source.auth_env,
        )
        with self._lock:
            self._workspaces[run_id] = workspace
        return workspace

    def get(self, run_id: str) -> GitWorkspace | None:
        with self._lock:
            return self._workspaces.get(run_id)

    def existing_path(self, run_id: str) -> Path:
        """Directory of the run's workspace WITHOUT re-cloning (a re-clone would lose the
        verified local commit). Used by the PR stage, also after a restart; the publisher
        then verifies branch, HEAD and cleanliness itself."""
        if not _RUN_ID_RE.fullmatch(run_id):
            raise WorkspacePathError(f"invalid run id: {run_id!r}")
        with self._lock:
            cached = self._workspaces.get(run_id)
        path = cached.path if cached is not None else (self.root / run_id).resolve()
        if path.parent != self.root or not (path / ".git").is_dir():
            raise WorkspaceError(f"workspace of run {run_id} is not available")
        return path

    def discard(self, run_id: str) -> None:
        with self._lock:
            workspace = self._workspaces.pop(run_id, None)
        if workspace is not None:
            workspace.cleanup()


def github_clone_source(
    repository: str, token: str | None, *, clone_url: str = "", web_url: str = "https://github.com"
) -> CloneSource:
    """Token is passed as an HTTP header scoped to the GitHub host via environment config,
    never in the URL, argv or ``.git/config``."""
    import base64

    url = clone_url or f"{web_url.rstrip('/')}/{repository}.git"
    if not token or not url.startswith(web_url.rstrip("/") + "/"):
        return CloneSource(url=url)
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return CloneSource(
        url=url,
        auth_env={
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": f"http.{web_url.rstrip('/')}/.extraHeader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}",
        },
    )
