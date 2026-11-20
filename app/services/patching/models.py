"""Patch schemas: what the model must return per format, and the validated system result."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    model_serializer,
    model_validator,
)

from app.domain.enums import ErrorType, PatchFormat

MAX_BLOCK_CHARS = 20_000
MAX_DIFF_CHARS = 100_000


class PatchRejectionCode(StrEnum):
    SCHEMA_INVALID = "schema_invalid"
    NO_EDITABLE_FILES = "no_editable_files"
    PATH_UNSAFE = "path_unsafe"
    SENSITIVE_FILE = "sensitive_file"
    WORKFLOW_FILE = "workflow_file"
    GIT_METADATA = "git_metadata"
    FILE_NOT_IN_CONTEXT = "file_not_in_context"
    TEST_FILE_FORBIDDEN = "test_file_forbidden"
    FILE_NOT_FOUND = "file_not_found"
    SPECIAL_FILE = "special_file"
    BINARY_FILE = "binary_file"
    UNSUPPORTED_OPERATION = "unsupported_operation"  # create / delete / rename / mode change
    BLOCK_NOT_FOUND = "block_not_found"
    BLOCK_AMBIGUOUS = "block_ambiguous"
    OVERLAPPING_CHANGES = "overlapping_changes"
    NO_OP_CHANGE = "no_op_change"
    DIFF_MALFORMED = "diff_malformed"
    DIFF_CONTEXT_MISMATCH = "diff_context_mismatch"
    DIFF_HEADER_MISMATCH = "diff_header_mismatch"
    TARGET_MISMATCH = "target_mismatch"
    LIMIT_EXCEEDED = "limit_exceeded"
    DUPLICATE_PATCH = "duplicate_patch"
    BASE_CHANGED = "base_changed"
    POST_APPLY_VIOLATION = "post_apply_violation"
    # apply policy safe-v2 (FAZ 8C-1C)
    BLOCK_OUTSIDE_SHOWN_CONTEXT = "block_outside_shown_context"
    SYNTAX_ERROR_AFTER_PATCH = "syntax_error_after_patch"
    # marker escape reversible-v2 (FAZ 8C-2D-1)
    MARKER_ESCAPE_INVALID = "marker_escape_invalid"


class PatchRejected(Exception):  # noqa: N818 - domain name
    def __init__(self, code: PatchRejectionCode, detail: str) -> None:
        super().__init__(f"{code.value}: {detail}")
        self.code = code
        self.detail = detail[:500]


# ------------------------------------------------------------------ model output schemas
class _Output(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    target_files: list[str] = Field(max_length=20)
    rationale: str = Field(min_length=1, max_length=4000)
    related_error_category: ErrorType
    declined: bool = Field(
        default=False, description="True if no safe, minimal patch can be produced"
    )
    decline_reason: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _changes_unless_declined(self) -> Self:
        changes = getattr(self, "changes", [])
        if not self.declined and (not changes or not self.target_files):
            raise ValueError("changes and target_files are required unless declined=true")
        return self


class BlockChange(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    path: str = Field(min_length=1, max_length=1024)
    old_block: str = Field(min_length=1, max_length=MAX_BLOCK_CHARS)
    new_block: str = Field(max_length=MAX_BLOCK_CHARS)


class DiffChange(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    path: str = Field(min_length=1, max_length=1024)
    diff: str = Field(min_length=1, max_length=MAX_DIFF_CHARS)


class BlockReplacementOutput(_Output):
    patch_format: Literal["block_replacement"]
    changes: list[BlockChange] = Field(default_factory=list, max_length=50)


class UnifiedDiffOutput(_Output):
    patch_format: Literal["unified_diff"]
    changes: list[DiffChange] = Field(default_factory=list, max_length=20)


PatchOutput = BlockReplacementOutput | UnifiedDiffOutput

OUTPUT_MODELS: dict[PatchFormat, type[BlockReplacementOutput] | type[UnifiedDiffOutput]] = {
    PatchFormat.BLOCK_REPLACEMENT: BlockReplacementOutput,
    PatchFormat.UNIFIED_DIFF: UnifiedDiffOutput,
}


# ------------------------------------------------------------------ system-side results
@dataclass(frozen=True, slots=True)
class FileEdit:
    """Complete before/after content of one file, computed from the verified base."""

    path: str
    original: str
    new: str
    # safe-v2 only: where each change was applied, e.g.
    # {"change": 1, "start_line": 10, "end_line": 12, "match": "exact"}
    matches: tuple[dict[str, object], ...] = ()


@dataclass(frozen=True, slots=True)
class PatchStats:
    files_changed: int
    lines_added: int
    lines_removed: int
    patch_bytes: int
    patch_sha256: str

    @property
    def changed_lines(self) -> int:
        return self.lines_added + self.lines_removed


class PatchProposal(BaseModel):
    """Validated, format-independent patch ready to be applied."""

    model_config = ConfigDict(frozen=True)

    patch_format: PatchFormat
    target_files: list[str]
    changes: list[dict[str, str]]
    rationale: str
    related_error_category: ErrorType
    analysis_record_id: str | None
    base_commit_sha: str
    canonical_diff: str
    files_changed: int
    lines_added: int
    lines_removed: int
    patch_bytes: int
    patch_sha256: str
    base_file_sha256: dict[str, str]
    new_file_sha256: dict[str, str]
    # apply policy safe-v2 only (None for exact-v1, whose proposals are unchanged)
    apply_policy: str | None = None
    applied_changes: list[dict[str, object]] | None = None
    # marker escape reversible-v2 only: what the reversal did per change (FAZ 8C-2D-1)
    marker_escape: list[dict[str, object]] | None = None

    @model_serializer(mode="wrap")
    def _omit_unset_policy_fields(self, handler: SerializerFunctionWrapHandler) -> Any:
        # exact-v1 / zwsp-v1 proposals serialise byte-for-byte as before FAZ 8C-1C
        data = handler(self)
        if isinstance(data, dict):
            for key in ("apply_policy", "applied_changes", "marker_escape"):
                if data.get(key) is None:
                    data.pop(key, None)
        return data
