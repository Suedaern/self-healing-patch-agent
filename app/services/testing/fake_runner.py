"""Deterministic test runner without Docker (local experiments and the default test suite).

It never executes repository code: an *oracle* inspects the archived files and returns the
result a real run would produce. Rules are evaluated in order; the first whose content
conditions all match wins.
"""

from __future__ import annotations

import io
import tarfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from app.domain.testing import (
    CancelCheck,
    InfraHealth,
    PhaseResult,
    TestCaseResult,
    TestEnvironment,
    TestRunResult,
    TestRunStatus,
)


def read_archive(archive: bytes) -> dict[str, str]:
    files: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:*") as tar:
        for member in tar.getmembers():
            if member.isfile():
                handle = tar.extractfile(member)
                if handle is not None:
                    files[member.name.removeprefix("./")] = handle.read().decode("utf-8", "replace")
    return files


@dataclass(frozen=True, slots=True)
class OracleRule:
    """``contains``: path -> substring that must occur (``"!text"`` = must NOT occur)."""

    status: TestRunStatus
    contains: Mapping[str, str] = field(default_factory=dict)
    outcomes: Mapping[str, str] = field(default_factory=dict)  # nodeid -> outcome
    messages: Mapping[str, str] = field(default_factory=dict)  # nodeid -> "Type: message"
    exit_code: int | None = None

    def matches(self, files: Mapping[str, str]) -> bool:
        for path, needle in self.contains.items():
            text = files.get(path, "")
            if needle.startswith("!"):
                if needle[1:] in text:
                    return False
            elif needle not in text:
                return False
        return True


def rule_result(rule: OracleRule, ref: str, duration_ms: int = 50) -> TestRunResult:
    cases = []
    for nodeid, outcome in rule.outcomes.items():
        message = rule.messages.get(nodeid)
        exc_type = message.split(":", 1)[0] if message and ":" in message else None
        cases.append(
            TestCaseResult(
                nodeid=nodeid,
                outcome=outcome,
                message=message,
                exception_type=exc_type,
                traceback=f"E   {message}" if message else None,
            )
        )
    counts = {
        o: sum(1 for c in cases if c.outcome == o) for o in ("passed", "failed", "error", "skipped")
    }
    install_status = "failed" if rule.status is TestRunStatus.INSTALL_FAILED else "ok"
    phase_status = {
        TestRunStatus.TIMEOUT: "timeout",
        TestRunStatus.INFRA_ERROR: "infra_error",
    }.get(rule.status, "ok" if rule.status is TestRunStatus.PASSED else "failed")
    default_exit = {
        TestRunStatus.PASSED: 0,
        TestRunStatus.FAILED: 1,
        TestRunStatus.COLLECTION_ERROR: 2,
        TestRunStatus.NO_TESTS: 5,
    }.get(rule.status)
    return TestRunResult(
        status=rule.status,
        source_ref=ref,
        exit_code=rule.exit_code if rule.exit_code is not None else default_exit,
        timed_out=rule.status is TestRunStatus.TIMEOUT,
        collected=len(cases),
        total=len(cases),
        passed=counts["passed"],
        failed=counts["failed"],
        errors=counts["error"],
        skipped=counts["skipped"],
        duration_ms=duration_ms,
        tests=cases,
        install=PhaseResult(status=install_status, exit_code=0 if install_status == "ok" else 1),
        test_phase=None
        if rule.status is TestRunStatus.INSTALL_FAILED
        else PhaseResult(status=phase_status, exit_code=default_exit, duration_ms=duration_ms),
        environment=TestEnvironment(runner="fake", python_version="3.13", pytest_version="fake"),
        infra_error_code="fake_infra" if rule.status is TestRunStatus.INFRA_ERROR else None,
    )


class FakeTestRunner:
    def __init__(
        self,
        rules: list[OracleRule] | Callable[[dict[str, str]], OracleRule],
        *,
        health: InfraHealth | None = None,
    ) -> None:
        self._rules = rules
        self.calls: list[tuple[str, str]] = []  # (label, ref)
        self.archives: list[dict[str, str]] = []
        # Simulated infrastructure preflight (healthy unless a test says otherwise).
        self.health = health or InfraHealth(ok=True)
        self.health_checks = 0

    @property
    def name(self) -> str:
        return "fake"

    def health_check(self) -> InfraHealth:
        self.health_checks += 1
        return self.health

    def run(
        self,
        archive: bytes,
        *,
        ref: str,
        label: str,
        cancel_check: CancelCheck | None = None,
    ) -> TestRunResult:
        files = read_archive(archive)
        self.calls.append((label, ref))
        self.archives.append(files)
        if cancel_check is not None and cancel_check():
            return TestRunResult(status=TestRunStatus.CANCELLED, source_ref=ref)
        rule = (
            self._rules(files)
            if callable(self._rules)
            else next((r for r in self._rules if r.matches(files)), None)
        )
        if rule is None:
            raise AssertionError(f"no oracle rule matched for {label}")
        return rule_result(rule, ref)
