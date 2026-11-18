"""Test execution domain: structured results, baseline comparison and the runner port."""

from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field


class TestRunStatus(StrEnum):
    __test__ = False  # not a pytest test class

    PASSED = "PASSED"  # exit 0, >=1 test, no failures/errors
    FAILED = "FAILED"  # tests ran, some failed or errored
    COLLECTION_ERROR = "COLLECTION_ERROR"  # import/syntax errors during collection
    NO_TESTS = "NO_TESTS"  # zero tests collected: never a successful repair
    TIMEOUT = "TIMEOUT"  # test phase killed after TEST_TIMEOUT_SECONDS
    INSTALL_FAILED = "INSTALL_FAILED"  # dependency phase failed (not a test failure)
    INFRA_ERROR = "INFRA_ERROR"  # docker/image/container problem: not the patch's fault
    CANCELLED = "CANCELLED"


class TestKind(StrEnum):
    __test__ = False

    BASELINE = "BASELINE"  # unpatched base commit
    PATCHED = "PATCHED"


class RepairVerdict(StrEnum):
    VERIFIED = "VERIFIED"  # baseline reproduced the failure, patch fixes it, no regressions
    PASSED_UNVERIFIED_BASELINE = "PASSED_UNVERIFIED_BASELINE"  # tests pass, baseline unknown
    TESTS_FAILED = "TESTS_FAILED"
    REGRESSION = "REGRESSION"  # previously passing tests now fail / were removed / skipped
    NO_TESTS = "NO_TESTS"
    TIMEOUT = "TIMEOUT"
    INSTALL_FAILED = "INSTALL_FAILED"
    INFRA_ERROR = "INFRA_ERROR"


SUCCESS_VERDICTS = frozenset({RepairVerdict.VERIFIED, RepairVerdict.PASSED_UNVERIFIED_BASELINE})
# Verdicts that blame the patch (consume an attempt and feed back to the LLM).
PATCH_FAILURE_VERDICTS = frozenset(
    {
        RepairVerdict.TESTS_FAILED,
        RepairVerdict.REGRESSION,
        RepairVerdict.NO_TESTS,
        RepairVerdict.TIMEOUT,
        RepairVerdict.INSTALL_FAILED,
    }
)


class TestCaseResult(BaseModel):
    __test__ = False
    model_config = ConfigDict(frozen=True)

    nodeid: str
    outcome: str  # passed / failed / error / skipped / xfailed / xpassed
    duration_s: float = 0.0
    message: str | None = None  # short crash message (assertion / exception line)
    traceback: str | None = None  # truncated long representation
    exception_type: str | None = None


class PhaseResult(BaseModel):
    """One container phase (install or test)."""

    model_config = ConfigDict(frozen=True)

    status: str  # ok / failed / skipped / timeout / infra_error / cancelled
    exit_code: int | None = None
    duration_ms: int = 0
    output_tail: str = ""
    detail: str | None = None


class TestEnvironment(BaseModel):
    __test__ = False
    model_config = ConfigDict(frozen=True)

    runner: str
    image: str | None = None
    image_id: str | None = None
    image_digest: str | None = None
    python_version: str | None = None
    pytest_version: str | None = None
    install_network: str | None = None
    dependencies: list[str] = Field(default_factory=list)  # "name==version"
    dependencies_sha256: str | None = None
    limits: dict[str, Any] = Field(default_factory=dict)


class TestRunResult(BaseModel):
    __test__ = False
    model_config = ConfigDict(frozen=True)

    status: TestRunStatus
    source_ref: str  # commit / tree that was tested
    exit_code: int | None = None
    timed_out: bool = False
    collected: int = 0
    total: int = 0
    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0
    xfailed: int = 0
    xpassed: int = 0
    duration_ms: int = 0
    tests: list[TestCaseResult] = Field(default_factory=list)
    install: PhaseResult | None = None
    test_phase: PhaseResult | None = None
    environment: TestEnvironment | None = None
    infra_error_code: str | None = None
    infra_error_detail: str | None = None
    peak_memory_bytes: int | None = None
    max_cpu_percent: float | None = None
    # cgroup v2 counters of the test container (read in-container at session end).
    cgroup_memory_peak_bytes: int | None = None
    cgroup_cpu_usage_usec: int | None = None

    @property
    def failing(self) -> list[TestCaseResult]:
        return [t for t in self.tests if t.outcome in ("failed", "error")]

    def outcomes(self) -> dict[str, str]:
        return {t.nodeid: t.outcome for t in self.tests}


class TestComparison(BaseModel):
    __test__ = False
    model_config = ConfigDict(frozen=True)

    baseline_available: bool
    baseline_reproduced: bool | None = None
    target_tests: list[str] = Field(default_factory=list)  # failing in baseline
    fixed_targets: list[str] = Field(default_factory=list)
    still_failing_targets: list[str] = Field(default_factory=list)
    new_failures: list[str] = Field(default_factory=list)  # passed before, fail now
    removed_tests: list[str] = Field(default_factory=list)  # existed before, gone now
    newly_skipped: list[str] = Field(default_factory=list)  # passed before, skipped now
    test_count_before: int | None = None
    test_count_after: int = 0


CancelCheck = Callable[[], bool]


class InfraHealth(BaseModel):
    """Result of a test-infrastructure preflight check (FAZ 8C-1A): no tests are run."""

    model_config = ConfigDict(frozen=True)

    ok: bool
    code: str | None = None  # e.g. docker_unavailable, image_not_available
    detail: str = ""
    image_id: str | None = None


def check_runner_health(runner: object) -> InfraHealth:
    """Preflight of ``runner`` if it offers ``health_check()``; runners without one (pure
    in-memory fakes) have no infrastructure to check and are reported healthy."""
    probe = getattr(runner, "health_check", None)
    if probe is None:
        return InfraHealth(ok=True, detail="runner has no infrastructure preflight")
    try:
        result = probe()
    except Exception as exc:  # a crashing probe is an unhealthy infrastructure (fail closed)
        return InfraHealth(ok=False, code="health_check_failed", detail=f"{type(exc).__name__}")
    if not isinstance(result, InfraHealth):
        return InfraHealth(ok=False, code="health_check_invalid", detail=type(result).__name__)
    return result


class ProjectTestRunner(Protocol):
    """Port for executing a repository's test suite (Docker in production, fakes in tests)."""

    @property
    def name(self) -> str: ...

    def run(
        self,
        archive: bytes,
        *,
        ref: str,
        label: str,
        cancel_check: CancelCheck | None = None,
    ) -> TestRunResult:
        """Run the project's tests on ``archive`` (tar of the tree at git ``ref``)."""
        ...
