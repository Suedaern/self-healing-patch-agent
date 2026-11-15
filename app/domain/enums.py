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
    VERIFIED = "VERIFIED"  # patch applied AND verified by tests (phase 5 end state)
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
    READY_FOR_TESTING = "READY_FOR_TESTING"  # patch applied on the isolated branch, not yet tested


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


class RepairOutcomeKind(StrEnum):
    """Final outcome of a run that entered the repair loop (one per run)."""

    VERIFIED = "VERIFIED"  # tests confirm the repair (baseline reproduced, no regression)
    PASSED_UNVERIFIED_BASELINE = "PASSED_UNVERIFIED_BASELINE"  # tests pass, baseline unknown
    FAILED_MAX_ATTEMPTS = "FAILED_MAX_ATTEMPTS"  # attempt budget exhausted
    MODEL_DECLINED = "MODEL_DECLINED"  # model declined to patch
    NOT_REPRODUCED = "NOT_REPRODUCED"  # baseline tests pass / no tests: failure not reproducible
    INFRA_ERROR = "INFRA_ERROR"  # docker / workspace / test infrastructure
    PROVIDER_ERROR = "PROVIDER_ERROR"  # LLM provider failure
    CANCELLED = "CANCELLED"


class PatchFormat(StrEnum):
    """How the LLM expresses code changes.

    ``block_replacement``: the model returns (file, old block, new block) changes; each old block
    must occur exactly once in the verified base file, and the system builds the new content and
    a canonical unified diff with ``difflib``. ``unified_diff``: the model writes a unified diff
    that is parsed strictly (no fuzz, no offsets). Both go through the same ``PatchValidator``.
    """

    BLOCK_REPLACEMENT = "block_replacement"
    UNIFIED_DIFF = "unified_diff"


class PatchOutcome(StrEnum):
    """Result of one patch step (recorded per patch for experiments)."""

    APPLIED = "APPLIED"  # validated, applied and committed on the isolated branch (NOT tested)
    SCHEMA_INVALID = "SCHEMA_INVALID"  # model output could not be parsed into the patch schema
    REJECTED = "REJECTED"  # rejected by PatchValidator before touching the workspace
    APPLY_FAILED = "APPLY_FAILED"  # git apply / base verification failed; workspace rolled back
    POST_APPLY_REJECTED = "POST_APPLY_REJECTED"  # real git diff violated the policy; rolled back
    PROVIDER_ERROR = "PROVIDER_ERROR"
    WORKSPACE_ERROR = "WORKSPACE_ERROR"  # clone / checkout / git failure
    CANCELLED = "CANCELLED"


class LLMProviderType(StrEnum):
    OLLAMA = "ollama"
    OPENAI_COMPATIBLE = "openai_compatible"


class PullRequestState(StrEnum):
    """Persistent state of the GitHub publication of one verified run (one row per run).

    GitHub and the local database share no transaction, so every step is recorded and the
    stage re-reads the remote state before any write (branch push, PR creation).
    """

    PENDING = "PENDING"  # nothing confirmed on GitHub yet
    BRANCH_PUSHED = "BRANCH_PUSHED"  # remote repair branch confirmed at the verified commit
    PR_CREATED = "PR_CREATED"  # pull request confirmed (created or adopted)
    NEEDS_RECONCILIATION = "NEEDS_RECONCILIATION"  # outcome unknown / transient error
    FAILED = "FAILED"  # permanent failure (auth, permissions, conflicts, refused by policy)
    CANCELLED = "CANCELLED"  # run cancelled before the PR was confirmed


class TrialStatus(StrEnum):
    """Execution state of one benchmark trial (model x condition x case x repetition)."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"  # started; still RUNNING after a crash -> re-executed on resume
    COMPLETED = "COMPLETED"  # the pipeline finished (whatever the repair outcome)
    ERROR = "ERROR"  # harness error (e.g. snapshot mismatch): counted, never dropped
    SKIPPED = "SKIPPED"  # not executed (e.g. model not installed): reported separately
