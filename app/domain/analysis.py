"""Domain models of the analysis stage: classifier findings and repository context."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import ErrorType


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class StackFrame(_Frozen):
    raw_path: str
    repo_path: str | None = Field(
        default=None, description="Repository-relative path, None for stdlib/third-party frames"
    )
    line: int | None = None
    function: str | None = None


class ErrorFinding(_Frozen):
    """One error extracted deterministically from the CI log."""

    category: ErrorType
    exception_type: str | None = None
    message: str
    raw_path: str | None = None
    file: str | None = Field(default=None, description="Repository-relative path, if resolvable")
    line: int | None = None
    symbol: str | None = Field(
        default=None, description="Missing module / name / attribute, when extractable"
    )
    frames: list[StackFrame] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list, description="Verbatim (redacted) log lines")
    job: str | None = None
    log_line: int | None = Field(default=None, description="1-based line in the cleaned job log")
    occurrences: int = 1


class Classification(_Frozen):
    category: ErrorType
    primary: ErrorFinding | None
    findings: list[ErrorFinding]
    ambiguous: bool = False
    reason: str = Field(description="Why this category was chosen (for audit and experiments)")
    log_excerpt: str = Field(default="", description="Bounded, redacted excerpt for the prompt")


class ContextSnippet(_Frozen):
    path: str
    start_line: int
    end_line: int
    content: str
    reason: str
    truncated: bool = False
    redacted: bool = Field(default=False, description="Secret-like values were masked")


class OmittedFile(_Frozen):
    path: str
    reason: str


class DroppedRange(_Frozen):
    """Lines of a selected candidate that were left out (context builder v3; never silent)."""

    path: str
    start_line: int
    end_line: int
    reason: str


class RepositoryContext(_Frozen):
    snippets: list[ContextSnippet]
    omitted: list[OmittedFile]
    total_chars: int
    estimated_tokens: int = Field(description="Estimate (chars/4), NOT a tokenizer count")
    budget_tokens: int
    # Context builder v3 only (``None``/empty for v1 and v2, whose output is unchanged).
    builder_version: str | None = None
    budget_counter: str | None = Field(
        default=None, description="Counter used to pack the budget (estimate or tokenizer)"
    )
    budget_tokens_used: int | None = None
    measured_tokens: int | None = Field(
        default=None, description="Exact tokenizer count of the snippet contents, if available"
    )
    tokenizer: str | None = None
    dropped: list[DroppedRange] = Field(default_factory=list)
    unresolved: list[str] = Field(default_factory=list)

    @property
    def files(self) -> list[str]:
        return list(dict.fromkeys(s.path for s in self.snippets))
