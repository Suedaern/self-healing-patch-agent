"""Domain enumerations shared across layers."""

from __future__ import annotations

from enum import StrEnum


class RunStatus(StrEnum):
    """Lifecycle states of a repair run. Transitions are defined in ``state_machine``."""

    RECEIVED = "RECEIVED"
    VALIDATING = "VALIDATING"
    FETCHING_CONTEXT = "FETCHING_CONTEXT"
    ANALYZING = "ANALYZING"
    PATCH_GENERATED = "PATCH_GENERATED"
    PATCH_APPLIED = "PATCH_APPLIED"
    TESTING = "TESTING"
    REPAIRING = "REPAIRING"
    PR_CREATED = "PR_CREATED"
    FAILED = "FAILED"
    UNSUPPORTED = "UNSUPPORTED"
    CANCELLED = "CANCELLED"


class AttemptOutcome(StrEnum):
    """Result of a single patch attempt within a run."""

    PENDING = "PENDING"
    NOT_FIXABLE = "NOT_FIXABLE"  # agent declared the failure not reliably fixable
    INVALID_RESPONSE = "INVALID_RESPONSE"  # LLM output failed schema validation
    PATCH_REJECTED = "PATCH_REJECTED"  # patch failed security / scope validation
    APPLY_FAILED = "APPLY_FAILED"  # git apply failed
    DUPLICATE_PATCH = "DUPLICATE_PATCH"  # identical patch already tried in this run
    TESTS_FAILED = "TESTS_FAILED"
    TESTS_PASSED = "TESTS_PASSED"
    ERROR = "ERROR"  # infrastructure error (LLM timeout, docker failure, ...)
    INCOMPLETE = "INCOMPLETE"  # pipeline ended (cancelled / later stage unavailable) before testing


class ErrorType(StrEnum):
    """CI failure categories supported by the log analyzer."""

    SYNTAX_ERROR = "SYNTAX_ERROR"
    IMPORT_ERROR = "IMPORT_ERROR"
    MODULE_NOT_FOUND = "MODULE_NOT_FOUND"
    ATTRIBUTE_ERROR = "ATTRIBUTE_ERROR"
    NAME_ERROR = "NAME_ERROR"
    PYTEST_ASSERTION_FAILURE = "PYTEST_ASSERTION_FAILURE"
    DEPENDENCY_CONFLICT = "DEPENDENCY_CONFLICT"
    UNKNOWN = "UNKNOWN"


class DeliveryOutcome(StrEnum):
    """What happened to an authenticated webhook delivery (audit trail)."""

    ACCEPTED = "ACCEPTED"  # run created and queued
    IGNORED = "IGNORED"  # valid but not relevant (event/action/conclusion/branch filters)
    DUPLICATE = "DUPLICATE"  # same workflow run already registered under another delivery
    INVALID = "INVALID"  # signature ok but payload malformed
    FAILED = "FAILED"  # accepted but could not be queued


class AnalysisOutcome(StrEnum):
    """Result of one analysis step (recorded per analysis for experiments)."""

    SUCCESS = "SUCCESS"  # schema-valid analysis that claims the error is fixable
    UNSUPPORTED_BY_CLASSIFIER = "UNSUPPORTED_BY_CLASSIFIER"  # deterministic gate, no LLM call
    UNSUPPORTED_BY_MODEL = "UNSUPPORTED_BY_MODEL"  # valid analysis with is_supported=false
    INVALID_OUTPUT = "INVALID_OUTPUT"  # model output could not be turned into a valid analysis
    PROVIDER_ERROR = "PROVIDER_ERROR"  # timeout, connection, auth, model missing, ...
    CANCELLED = "CANCELLED"


class PatchFormat(StrEnum):
    """How the LLM expresses code changes.

    ``search_replace``: the model returns (file, old block, new block) edits and the system
    renders a canonical unified diff with ``difflib``. ``unified_diff``: the model writes the
    unified diff itself. Both paths go through the same patch validation.
    """

    SEARCH_REPLACE = "search_replace"
    UNIFIED_DIFF = "unified_diff"


class LLMProviderType(StrEnum):
    OLLAMA = "ollama"
    OPENAI_COMPATIBLE = "openai_compatible"
