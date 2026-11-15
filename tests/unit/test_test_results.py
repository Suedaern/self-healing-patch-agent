from __future__ import annotations

from typing import Any

import pytest

from app.domain.testing import (
    PhaseResult,
    RepairVerdict,
    TestCaseResult,
    TestRunResult,
    TestRunStatus,
)
from app.services.testing.results import (
    baseline_reproduced,
    compare,
    decide,
    failure_categories,
    parse_test_run,
)

S = TestRunStatus
V = RepairVerdict
OK_INSTALL = PhaseResult(status="ok", exit_code=0)


def _report(tests: list[dict[str, Any]], exitstatus: int = 0, **extra: Any) -> dict[str, Any]:
    return {
        "exitstatus": exitstatus,
        "collected": len(tests),
        "tests": tests,
        "collection_errors": [],
        **extra,
    }


def _parse(
    exit_code: int | None,
    report: dict[str, Any] | None,
    *,
    status: str = "ok",
    tail: str = "",
    install: PhaseResult | None = OK_INSTALL,
) -> TestRunResult:
    phase = PhaseResult(status=status, exit_code=exit_code, duration_ms=1234, output_tail=tail)
    return parse_test_run(source_ref="abc", install=install, test_phase=phase, report=report)


PASS = {"nodeid": "t.py::a", "outcome": "passed"}
FAIL = {
    "nodeid": "t.py::b",
    "outcome": "failed",
    "message": "AssertionError: assert 1 == 2",
    "exception_type": "AssertionError",
}


# ------------------------------------------------------------------ parsing
def test_passed_run() -> None:
    result = _parse(0, _report([PASS, {**PASS, "nodeid": "t.py::c"}]))
    assert result.status is S.PASSED
    assert (result.total, result.passed, result.failed) == (2, 2, 0)
    assert result.duration_ms == 1234


def test_failed_run_keeps_failure_details() -> None:
    result = _parse(1, _report([PASS, FAIL], exitstatus=1))
    assert result.status is S.FAILED
    [failing] = result.failing
    assert failing.nodeid == "t.py::b"
    assert failing.exception_type == "AssertionError"


def test_exit_code_is_authoritative_over_a_tampered_report() -> None:
    """Untrusted test code could rewrite the report to claim success."""
    result = _parse(1, _report([PASS], exitstatus=0))
    assert result.status is S.FAILED


def test_inconsistent_success_with_failures_is_failed() -> None:
    assert _parse(0, _report([FAIL])).status is S.FAILED


@pytest.mark.parametrize(
    ("exit_code", "report"),
    [
        (5, _report([], exitstatus=5)),
        (5, None),
        (0, _report([])),
        (0, _report([{"nodeid": "t.py::s", "outcome": "skipped"}])),  # nothing executed
    ],
)
def test_zero_tests_is_never_success(exit_code: int, report: dict[str, Any] | None) -> None:
    result = _parse(exit_code, report)
    assert result.status is S.NO_TESTS
    assert decide(result, compare(None, result)) is V.NO_TESTS


def test_collection_error() -> None:
    report = _report(
        [],
        exitstatus=2,
        collection_errors=[
            {
                "nodeid": "test_calc.py",
                "message": "SyntaxError: expected ':'",
                "exception_type": "SyntaxError",
            }
        ],
    )
    result = _parse(2, report)
    assert result.status is S.COLLECTION_ERROR
    assert result.failing[0].exception_type == "SyntaxError"


def test_interrupted_without_collection_errors_is_failed() -> None:
    assert _parse(2, _report([PASS], exitstatus=2)).status is S.FAILED


@pytest.mark.parametrize(
    ("exit_code", "tail", "status", "code"),
    [
        (1, "/usr/local/bin/python: No module named pytest", S.INFRA_ERROR, "pytest_not_available"),
        (0, "", S.INFRA_ERROR, "report_missing"),
        (4, "", S.INFRA_ERROR, "pytest_usage_error"),
        (137, "Killed", S.FAILED, None),  # crash/OOM before report: blamed on the code
        (1, "ImportError in conftest", S.FAILED, None),
    ],
)
def test_missing_report(exit_code: int, tail: str, status: TestRunStatus, code: str | None) -> None:
    result = _parse(exit_code, None, tail=tail)
    assert result.status is status
    assert result.infra_error_code == code


def test_usage_error_with_report_is_infra() -> None:
    assert _parse(4, _report([], exitstatus=4)).status is S.INFRA_ERROR


def test_phase_statuses() -> None:
    assert _parse(None, None, status="timeout").status is S.TIMEOUT
    assert _parse(None, None, status="timeout").timed_out
    assert _parse(None, None, status="cancelled").status is S.CANCELLED
    infra = _parse(None, None, status="infra_error")
    assert (infra.status, infra.infra_error_code) == (S.INFRA_ERROR, "container_failed")


@pytest.mark.parametrize(
    ("install", "status"),
    [
        (PhaseResult(status="failed", exit_code=1), S.INSTALL_FAILED),
        (PhaseResult(status="timeout"), S.INSTALL_FAILED),
        (PhaseResult(status="infra_error", detail="x"), S.INFRA_ERROR),
        (PhaseResult(status="cancelled"), S.CANCELLED),
    ],
)
def test_install_phase_outcomes_are_not_test_failures(
    install: PhaseResult, status: TestRunStatus
) -> None:
    result = parse_test_run(source_ref="a", install=install, test_phase=None, report=None)
    assert result.status is status


def test_missing_test_phase_is_infra() -> None:
    result = parse_test_run(source_ref="a", install=OK_INSTALL, test_phase=None, report=None)
    assert result.infra_error_code == "test_phase_missing"


def test_malformed_report_entries_ignored() -> None:
    report = _report([PASS, "garbage", {"outcome": "passed"}], collection_errors=["x"])  # type: ignore[list-item]
    assert _parse(0, report).total == 1


# ------------------------------------------------------------------ baseline comparison
def _run(status: TestRunStatus, outcomes: dict[str, str]) -> TestRunResult:
    tests = [TestCaseResult(nodeid=n, outcome=o) for n, o in outcomes.items()]
    return TestRunResult(
        status=status,
        source_ref="x",
        tests=tests,
        total=len(tests),
        passed=sum(1 for o in outcomes.values() if o == "passed"),
        failed=sum(1 for o in outcomes.values() if o == "failed"),
    )


BASE = _run(S.FAILED, {"a": "passed", "b": "failed", "c": "passed"})


def test_verified_when_target_fixed_without_regression() -> None:
    patched = _run(S.PASSED, {"a": "passed", "b": "passed", "c": "passed"})
    comparison = compare(BASE, patched)
    assert comparison.baseline_reproduced
    assert comparison.target_tests == ["b"]
    assert comparison.fixed_targets == ["b"]
    assert decide(patched, comparison) is V.VERIFIED


def test_regression_when_previously_passing_test_fails() -> None:
    patched = _run(S.FAILED, {"a": "failed", "b": "passed", "c": "passed"})
    comparison = compare(BASE, patched)
    assert comparison.new_failures == ["a"]
    assert decide(patched, comparison) is V.REGRESSION


def test_still_failing_target_is_test_failure() -> None:
    patched = _run(S.FAILED, {"a": "passed", "b": "failed", "c": "passed"})
    comparison = compare(BASE, patched)
    assert comparison.still_failing_targets == ["b"]
    assert decide(patched, comparison) is V.TESTS_FAILED


def test_removed_tests_are_a_regression_even_if_green() -> None:
    patched = _run(S.PASSED, {"a": "passed", "b": "passed"})
    comparison = compare(BASE, patched)
    assert comparison.removed_tests == ["c"]
    assert comparison.test_count_before == 3
    assert comparison.test_count_after == 2
    assert decide(patched, comparison) is V.REGRESSION


def test_newly_skipped_tests_are_a_regression() -> None:
    patched = _run(S.PASSED, {"a": "skipped", "b": "passed", "c": "passed"})
    comparison = compare(BASE, patched)
    assert comparison.newly_skipped == ["a"]
    assert decide(patched, comparison) is V.REGRESSION


def test_collection_error_baseline_fixed() -> None:
    base = _run(S.COLLECTION_ERROR, {"test_calc.py": "error"})
    patched = _run(S.PASSED, {"test_calc.py::t1": "passed"})
    comparison = compare(base, patched)
    assert comparison.removed_tests == []  # collection-error pseudo node is not a removed test
    assert decide(patched, comparison) is V.VERIFIED


def test_install_failure_baseline_counts_as_reproduced() -> None:
    base = TestRunResult(status=S.INSTALL_FAILED, source_ref="x")
    assert baseline_reproduced(base) is True
    patched = _run(S.PASSED, {"a": "passed"})
    assert decide(patched, compare(base, patched)) is V.VERIFIED


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (S.PASSED, False),
        (S.NO_TESTS, False),
        (S.FAILED, True),
        (S.INFRA_ERROR, None),
        (S.TIMEOUT, None),
        (S.CANCELLED, None),
    ],
)
def test_baseline_reproduced(status: TestRunStatus, expected: bool | None) -> None:
    assert baseline_reproduced(TestRunResult(status=status, source_ref="x")) is expected
    assert baseline_reproduced(None) is None


def test_unavailable_baseline_gives_unverified_pass() -> None:
    patched = _run(S.PASSED, {"a": "passed"})
    for baseline in (None, TestRunResult(status=S.INFRA_ERROR, source_ref="x")):
        comparison = compare(baseline, patched)
        assert not comparison.baseline_available
        assert decide(patched, comparison) is V.PASSED_UNVERIFIED_BASELINE


@pytest.mark.parametrize(
    ("status", "verdict"),
    [
        (S.TIMEOUT, V.TIMEOUT),
        (S.INSTALL_FAILED, V.INSTALL_FAILED),
        (S.INFRA_ERROR, V.INFRA_ERROR),
        (S.CANCELLED, V.INFRA_ERROR),
    ],
)
def test_non_test_verdicts(status: TestRunStatus, verdict: RepairVerdict) -> None:
    result = TestRunResult(status=status, source_ref="x")
    assert decide(result, compare(BASE, result)) is verdict


def test_failure_categories() -> None:
    result = TestRunResult(
        status=S.FAILED,
        source_ref="x",
        tests=[
            TestCaseResult(nodeid="a", outcome="failed", exception_type="NameError"),
            TestCaseResult(nodeid="b", outcome="failed"),
            TestCaseResult(nodeid="c", outcome="error"),
            TestCaseResult(nodeid="d", outcome="passed"),
        ],
    )
    assert failure_categories(result) == {"AssertionError": 1, "NameError": 1, "error": 1}
    assert failure_categories(TestRunResult(status=S.TIMEOUT, source_ref="x")) == {"timeout": 1}
    assert failure_categories(TestRunResult(status=S.INSTALL_FAILED, source_ref="x")) == {
        "install_failed": 1
    }
