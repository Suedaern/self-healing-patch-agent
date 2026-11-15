"""Central patch security policy. Every patch passes here in three stages:

1. ``check_declared``: declared target files vs. changed paths, path policy, editable set;
2. ``check_edits``: content-level checks on the computed before/after files and limits;
3. ``check_post_apply``: the *real* ``git diff`` of the workspace after applying, so the
   decision never rests only on what the model claimed.
"""

from __future__ import annotations

import fnmatch
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from app.core.file_policy import UnsafePathError, is_sensitive_path, normalize_repo_path
from app.infrastructure.git.workspace import (
    GitWorkspace,
    NotTrackedError,
    SpecialFileError,
    WorkspacePathError,
    sha256_bytes,
)
from app.services.patching.models import (
    FileEdit,
    PatchOutput,
    PatchRejected,
    PatchRejectionCode,
    PatchStats,
    UnifiedDiffOutput,
)

R = PatchRejectionCode

_PROTECTED_PREFIXES = (".github/workflows/", ".github/actions/")
_GIT_METADATA_NAMES = frozenset({".gitattributes", ".gitmodules", ".git"})
_TEST_NAME_PATTERNS = ("test_*.py", "*_test.py", "conftest.py")
_TEST_DIRS = frozenset({"tests", "test", "testing"})


def is_test_path(path: str) -> bool:
    parts = path.split("/")
    if any(part in _TEST_DIRS for part in parts[:-1]):
        return True
    return any(fnmatch.fnmatchcase(parts[-1], p) for p in _TEST_NAME_PATTERNS)


@dataclass(frozen=True, slots=True)
class PatchPolicy:
    max_files: int = 3
    max_changed_lines: int = 200
    max_patch_bytes: int = 50_000
    allow_test_modification: bool = False


class PatchValidator:
    def __init__(self, policy: PatchPolicy) -> None:
        self.policy = policy

    # ------------------------------------------------------------------ path policy
    def check_path(self, raw: str) -> str:
        """Normalize ``raw`` and enforce the path rules. Returns the normalized path."""
        try:
            path = normalize_repo_path(raw.strip())
        except UnsafePathError as exc:
            raise PatchRejected(R.PATH_UNSAFE, f"{raw[:200]!r}: {exc}") from exc
        parts = path.split("/")
        if any(p.lower() in _GIT_METADATA_NAMES for p in parts):
            raise PatchRejected(R.GIT_METADATA, f"{path}: git metadata cannot be modified")
        if path.lower().startswith(_PROTECTED_PREFIXES):
            raise PatchRejected(R.WORKFLOW_FILE, f"{path}: CI workflow files cannot be modified")
        if is_sensitive_path(path):
            raise PatchRejected(R.SENSITIVE_FILE, f"{path}: sensitive files cannot be modified")
        if is_test_path(path) and not self.policy.allow_test_modification:
            raise PatchRejected(R.TEST_FILE_FORBIDDEN, f"{path}: test files cannot be modified")
        return path

    def editable(self, candidates: Iterable[str]) -> list[str]:
        """Subset of ``candidates`` that the policy would allow to change (order kept)."""
        result: list[str] = []
        for candidate in candidates:
            try:
                path = self.check_path(candidate)
            except PatchRejected:
                continue
            if path not in result:
                result.append(path)
        return result

    def check_workspace_file(self, workspace: GitWorkspace, path: str) -> None:
        try:
            workspace.file_path(path)
        except SpecialFileError as exc:
            raise PatchRejected(R.SPECIAL_FILE, exc.message) from exc
        except NotTrackedError as exc:
            raise PatchRejected(R.FILE_NOT_FOUND, exc.message) from exc
        except WorkspacePathError as exc:
            raise PatchRejected(R.PATH_UNSAFE, exc.message) from exc

    # ------------------------------------------------------------------ stage 1
    def check_declared(self, output: PatchOutput, editable: Iterable[str]) -> list[str]:
        """Validate declared paths. Returns the normalized set of changed paths."""
        allowed = set(editable)
        declared = [self.check_path(p) for p in output.target_files]
        changed: list[str] = []
        for change in output.changes:
            path = self.check_path(change.path)
            if path not in allowed:
                raise PatchRejected(
                    R.FILE_NOT_IN_CONTEXT, f"{path} is not one of the editable context files"
                )
            if isinstance(output, UnifiedDiffOutput) and path in changed:
                raise PatchRejected(R.DIFF_HEADER_MISMATCH, f"{path} appears in more than one diff")
            if path not in changed:
                changed.append(path)
        if set(declared) != set(changed):
            raise PatchRejected(
                R.TARGET_MISMATCH,
                f"target_files {sorted(set(declared))} do not match "
                f"changed files {sorted(changed)}",
            )
        if len(changed) > self.policy.max_files:
            raise PatchRejected(
                R.LIMIT_EXCEEDED, f"{len(changed)} files changed (limit {self.policy.max_files})"
            )
        return changed

    # ------------------------------------------------------------------ stage 2
    def check_edits(self, edits: list[FileEdit], stats: PatchStats) -> None:
        if not edits:
            raise PatchRejected(R.NO_OP_CHANGE, "patch changes nothing")
        for edit in edits:
            if edit.original == edit.new:
                raise PatchRejected(R.NO_OP_CHANGE, f"{edit.path}: content unchanged")
            if "\x00" in edit.original or "\x00" in edit.new:
                raise PatchRejected(R.BINARY_FILE, f"{edit.path}: binary content")
            if edit.new == "":
                raise PatchRejected(
                    R.UNSUPPORTED_OPERATION, f"{edit.path}: emptying a file is not supported"
                )
        if stats.files_changed > self.policy.max_files:
            raise PatchRejected(
                R.LIMIT_EXCEEDED, f"{stats.files_changed} files (limit {self.policy.max_files})"
            )
        if stats.changed_lines > self.policy.max_changed_lines:
            raise PatchRejected(
                R.LIMIT_EXCEEDED,
                f"{stats.changed_lines} changed lines (limit {self.policy.max_changed_lines})",
            )
        if stats.patch_bytes > self.policy.max_patch_bytes:
            raise PatchRejected(
                R.LIMIT_EXCEEDED,
                f"patch is {stats.patch_bytes} bytes (limit {self.policy.max_patch_bytes})",
            )

    # ------------------------------------------------------------------ stage 3
    def check_post_apply(
        self, workspace: GitWorkspace, expected_sha256: Mapping[str, str], stats: PatchStats
    ) -> None:
        """Compare the real workspace state with what was validated."""
        untracked = [p for xy, p in workspace.status() if xy == "??"]
        if untracked:
            raise PatchRejected(
                R.POST_APPLY_VIOLATION, f"untracked files appeared: {untracked[:3]}"
            )
        raw = workspace.diff_raw()
        actual = {c.path for c in raw}
        if actual != set(expected_sha256):
            raise PatchRejected(
                R.POST_APPLY_VIOLATION,
                f"changed files {sorted(actual)} differ from validated {sorted(expected_sha256)}",
            )
        for change in raw:
            self.check_path(change.path)
            if change.status != "M":
                raise PatchRejected(
                    R.POST_APPLY_VIOLATION, f"{change.path}: unexpected change type {change.status}"
                )
            if change.old_mode != change.new_mode:
                raise PatchRejected(
                    R.UNSUPPORTED_OPERATION,
                    f"{change.path}: mode change {change.old_mode} -> {change.new_mode}",
                )
        added = removed = 0
        for stat in workspace.numstat():
            if stat.added is None or stat.removed is None:
                raise PatchRejected(R.BINARY_FILE, f"{stat.path}: git reports a binary change")
            added += stat.added
            removed += stat.removed
        if (added, removed) != (stats.lines_added, stats.lines_removed):
            raise PatchRejected(
                R.POST_APPLY_VIOLATION,
                f"git diff shows +{added}/-{removed}, "
                f"validated +{stats.lines_added}/-{stats.lines_removed}",
            )
        for path, expected in expected_sha256.items():
            actual_sha = sha256_bytes(workspace.read_bytes(path))
            if actual_sha != expected:
                raise PatchRejected(
                    R.POST_APPLY_VIOLATION, f"{path}: content differs from the validated result"
                )
