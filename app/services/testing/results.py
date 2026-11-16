"""Turn raw test-phase output into ``TestRunResult``; compare baseline vs patched; decide.

Pure functions (no I/O). Rules:

* pytest's **exit code is authoritative**; the JSON report (written inside the untrusted test
  process) only adds detail and can never upgrade a failing exit code to success;
* zero collected tests is ``NO_TESTS``, never a success;
* dependency-phase failures (``INSTALL_FAILED``) and infrastructure problems (``INFRA_ERROR``)
  are distinct from test failures;
* ``VERIFIED`` requires: baseline reproduced the failure, the patched run passes with >=1 test,
  and there is no regression (no previously passing test fails, disappears or becomes skipped).
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from app.domain.testing import (
    PhaseResult,
    RepairVerdict,
    TestCaseResult,
    TestComparison,
    TestEnvironment,
    TestRunResult,
    TestRunStatus,
)

_REPRODUCED = frozenset(
    {TestRunStatus.FAILED, TestRunStatus.COLLECTION_ERROR, TestRunStatus.INSTALL_FAILED}
)
_PYTEST_MISSING = ("No module named pytest", "No module named 'pytest'")


def _int(value: object) -> int:
    return value if isinstance(value, int) and value >= 0 else 0


def _cases(report: dict[str, Any]) -> list[TestCaseResult]:
    cases: list[TestCaseResult] = []
    for raw in report.get("tests") or []:
        if not isinstance(raw, dict) or not isinstance(raw.get("nodeid"), str):
            continue
        cases.append(
            TestCaseResult(
                nodeid=raw["nodeid"][:500],
                outcome=str(raw.get("outcome", "error"))[:20],
                duration_s=float(raw.get("duration_s") or 0.0),
                message=(raw.get("message") or None),
                traceback=(raw.get("traceback") or None),
                exception_type=(raw.get("exception_type") or None),
            )
        )
    for raw in report.get("collection_errors") or []:
        if not isinstance(raw, dict):
            continue
        cases.append(
            TestCaseResult(
                nodeid=str(raw.get("nodeid") or "<collection>")[:500] or "<collection>",
                outcome="error",
                message=raw.get("message") or None,
                traceback=raw.get("traceback") or None,
                exception_type=raw.get("exception_type") or None,
            )
        )
    return cases


def _cgroup(report: dict[str, Any]) -> dict[str, int | None]:
    """cgroup counters from the report; anything that is not a non-negative int is dropped."""
    raw = report.get("cgroup")
    raw = raw if isinstance(raw, dict) else {}

    def value(key: str) -> int | None:
        item = raw.get(key)
        return item if isinstance(item, int) and not isinstance(item, bool) and item >= 0 else None

    return {
        "cgroup_memory_peak_bytes": value("memory_peak_bytes"),
        "cgroup_cpu_usage_usec": value("cpu_usage_usec"),
    }


def parse_test_run(
    *,
    source_ref: str,
    install: PhaseResult | None,
    test_phase: PhaseResult | None,
    report: dict[str, Any] | None,
    environment: TestEnvironment | None = None,
    peak_memory_bytes: int | None = None,
    max_cpu_percent: float | None = None,
) -> TestRunResult:
    common: dict[str, Any] = {
        "source_ref": source_ref,
        "install": install,
        "test_phase": test_phase,
        "environment": environment,
        "peak_memory_bytes": peak_memory_bytes,
        "max_cpu_percent": max_cpu_percent,
    }
    cancelled_install = install is not None and install.status == "cancelled"
    cancelled_tests = test_phase is not None and test_phase.status == "cancelled"
    if cancelled_install or cancelled_tests:
        return TestRunResult(status=TestRunStatus.CANCELLED, **common)
    if install is not None and install.status == "infra_error":
        return TestRunResult(
            status=TestRunStatus.INFRA_ERROR,
            infra_error_code="install_infra_error",
            infra_error_detail=install.detail,
            **common,
        )
    if install is not None and install.status in ("failed", "timeout"):
        return TestRunResult(status=TestRunStatus.INSTALL_FAILED, **common)
    if test_phase is None:
        return TestRunResult(
            status=TestRunStatus.INFRA_ERROR, infra_error_code="test_phase_missing", **common
        )
    if test_phase.status == "infra_error":
        return TestRunResult(
            status=TestRunStatus.INFRA_ERROR,
            infra_error_code="container_failed",
            infra_error_detail=test_phase.detail,
            **common,
        )
    if test_phase.status == "timeout":
        return TestRunResult(
            status=TestRunStatus.TIMEOUT,
            timed_out=True,
            duration_ms=test_phase.duration_ms,
            **common,
        )

    exit_code = test_phase.exit_code
    common.update({"exit_code": exit_code, "duration_ms": test_phase.duration_ms})
    if report is None:
        if exit_code == 5:
            return TestRunResult(status=TestRunStatus.NO_TESTS, **common)
        if any(marker in test_phase.output_tail for marker in _PYTEST_MISSING):
            return TestRunResult(
                status=TestRunStatus.INFRA_ERROR,
                infra_error_code="pytest_not_available",
                infra_error_detail="pytest is not installed in the test image",
                **common,
            )
        if exit_code in (0, 4):  # success without a report / usage error: our command failed
            return TestRunResult(
                status=TestRunStatus.INFRA_ERROR,
                infra_error_code="report_missing" if exit_code == 0 else "pytest_usage_error",
                **common,
            )
        # Crash before the report was written (e.g. conftest import error, OOM kill).
        return TestRunResult(status=TestRunStatus.FAILED, **common)

    common.update(_cgroup(report))
    cases = _cases(report)
    counts = Counter(c.outcome for c in cases)
    stats: dict[str, Any] = {
        "collected": _int(report.get("collected")),
        "passed": counts.get("passed", 0),
        "failed": counts.get("failed", 0),
        "errors": counts.get("error", 0),
        "skipped": counts.get("skipped", 0),
        "xfailed": counts.get("xfailed", 0),
        "xpassed": counts.get("xpassed", 0),
        "tests": cases,
    }
    stats["total"] = sum(counts.values())
    has_collection_errors = bool(report.get("collection_errors"))

    if exit_code == 0:
        executed = stats["passed"] + stats["failed"] + stats["errors"] + stats["xpassed"]
        if stats["total"] == 0 or executed == 0:
            # Nothing actually executed (e.g. everything skipped): not evidence of a repair.
            status = TestRunStatus.NO_TESTS
        elif stats["failed"] or stats["errors"]:
            status = TestRunStatus.FAILED  # inconsistent report: be conservative
        else:
            status = TestRunStatus.PASSED
    elif exit_code == 5:
        status = TestRunStatus.NO_TESTS
    elif exit_code == 2 and has_collection_errors:
        status = TestRunStatus.COLLECTION_ERROR
    elif exit_code == 4:
        return TestRunResult(
            status=TestRunStatus.INFRA_ERROR,
            infra_error_code="pytest_usage_error",
            **common,
            **stats,
        )
    else:
        status = TestRunStatus.FAILED
    return TestRunResult(status=status, **common, **stats)


def baseline_reproduced(baseline: TestRunResult | None) -> bool | None:
    if baseline is None or baseline.status in (TestRunStatus.INFRA_ERROR, TestRunStatus.CANCELLED):
        return None
    if baseline.status is TestRunStatus.TIMEOUT:
        return None
    return baseline.status in _REPRODUCED


def compare(baseline: TestRunResult | None, patched: TestRunResult) -> TestComparison:
    reproduced = baseline_reproduced(baseline)
    after = patched.outcomes()
    if baseline is None or reproduced is None:
        return TestComparison(
            baseline_available=False, test_count_after=patched.total, baseline_reproduced=reproduced
        )
    before = baseline.outcomes()
    targets = sorted(n for n, o in before.items() if o in ("failed", "error"))
    fixed = [n for n in targets if after.get(n) == "passed"]
    still = [n for n in targets if after.get(n) in ("failed", "error")]
    previously_passing = [n for n, o in before.items() if o == "passed"]
    new_failures = sorted(n for n in previously_passing if after.get(n) in ("failed", "error"))
    removed = sorted(n for n in before if n not in after and before[n] != "error")
    newly_skipped = sorted(n for n in previously_passing if after.get(n) in ("skipped", "xfailed"))
    return TestComparison(
        baseline_available=True,
        baseline_reproduced=reproduced,
        target_tests=targets,
        fixed_targets=fixed,
        still_failing_targets=still,
        new_failures=new_failures,
        removed_tests=removed,
        newly_skipped=newly_skipped,
        test_count_before=baseline.total,
        test_count_after=patched.total,
    )


def decide(patched: TestRunResult, comparison: TestComparison) -> RepairVerdict:
    status = patched.status
    if status in (TestRunStatus.INFRA_ERROR, TestRunStatus.CANCELLED):
        return RepairVerdict.INFRA_ERROR
    if status is TestRunStatus.TIMEOUT:
        return RepairVerdict.TIMEOUT
    if status is TestRunStatus.INSTALL_FAILED:
        return RepairVerdict.INSTALL_FAILED
    if status is TestRunStatus.NO_TESTS:
        return RepairVerdict.NO_TESTS
    if status in (TestRunStatus.FAILED, TestRunStatus.COLLECTION_ERROR):
        return RepairVerdict.REGRESSION if comparison.new_failures else RepairVerdict.TESTS_FAILED
    # PASSED
    if comparison.removed_tests or comparison.newly_skipped or comparison.new_failures:
        return RepairVerdict.REGRESSION
    if comparison.baseline_available and comparison.baseline_reproduced:
        return RepairVerdict.VERIFIED
    return RepairVerdict.PASSED_UNVERIFIED_BASELINE


def failure_categories(result: TestRunResult) -> dict[str, int]:
    """Count failing tests by exception type (``AssertionError``, ``NameError``, ...)."""
    counts: Counter[str] = Counter()
    for case in result.failing:
        counts[
            case.exception_type or ("AssertionError" if case.outcome == "failed" else "error")
        ] += 1
    if result.status is TestRunStatus.TIMEOUT:
        counts["timeout"] += 1
    if result.status is TestRunStatus.INSTALL_FAILED:
        counts["install_failed"] += 1
    return dict(sorted(counts.items()))
