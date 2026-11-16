"""Minimal pytest plugin that writes a structured JSON report (stdlib only).

Copied into the test container and loaded with ``-p shpa_report``; the report path comes from
``SHPA_REPORT_PATH``. It only uses public pytest hooks, so no third-party plugin is needed.

Note: the tests under evaluation run in the same process and could tamper with this report.
The runner therefore cross-checks it with pytest's exit code (see ``result_parser``).
"""

from __future__ import annotations

import json
import os
import platform
import time
from typing import Any

_MAX_TEXT = 4000
_state: dict[str, Any] = {
    "tests": {},
    "collection_errors": [],
    "collected": 0,
    "started": time.time(),
}


def _text(value: object) -> str:
    text = str(value)
    return text if len(text) <= _MAX_TEXT else text[:_MAX_TEXT] + "\n... [truncated]"


def _crash(report: Any) -> tuple[str | None, str | None]:
    longrepr = getattr(report, "longrepr", None)
    crash = getattr(longrepr, "reprcrash", None)
    message = getattr(crash, "message", None)
    exc_type = None
    if isinstance(message, str) and ":" in message.split("\n", 1)[0]:
        head = message.split(":", 1)[0].strip()
        if head.replace(".", "").replace("_", "").isalnum() and " " not in head:
            exc_type = head
    elif isinstance(message, str) and message.startswith("assert "):
        exc_type = "AssertionError"  # pytest rewrites bare asserts without the type prefix
    elif isinstance(longrepr, tuple) and len(longrepr) == 3:  # skip reason tuple
        message = str(longrepr[2])
    return (message[:_MAX_TEXT] if isinstance(message, str) else None), exc_type


def pytest_collection_modifyitems(session: Any, config: Any, items: list[Any]) -> None:
    _state["collected"] = len(items)


def _last_error_line(text: str) -> tuple[str | None, str | None]:
    """Collection errors carry no reprcrash: take the last ``E   SomeError: ...`` line."""
    for line in reversed(text.splitlines()):
        stripped = line.lstrip("E").strip()
        head = stripped.split(":", 1)[0]
        if head.endswith(("Error", "Exception")) and " " not in head:
            return stripped[:_MAX_TEXT], head.rsplit(".", 1)[-1]
    return None, None


def pytest_collectreport(report: Any) -> None:
    if report.failed:
        message, exc_type = _crash(report)
        if message is None:
            message, exc_type = _last_error_line(str(report.longrepr))
        _state["collection_errors"].append(
            {
                "nodeid": report.nodeid,
                "message": message,
                "exception_type": exc_type,
                "traceback": _text(report.longrepr),
            }
        )


def pytest_runtest_logreport(report: Any) -> None:
    tests: dict[str, Any] = _state["tests"]
    entry = tests.setdefault(
        report.nodeid, {"nodeid": report.nodeid, "outcome": "passed", "duration_s": 0.0}
    )
    entry["duration_s"] = round(entry["duration_s"] + float(report.duration), 6)
    keywords = getattr(report, "keywords", {}) or {}
    if report.when == "call":
        if hasattr(report, "wasxfail"):
            entry["outcome"] = "xfailed" if report.skipped else "xpassed"
        elif report.failed:
            entry["outcome"] = "failed"
        elif report.skipped:
            entry["outcome"] = "skipped"
    elif report.failed:  # setup / teardown errors
        entry["outcome"] = "error"
    elif report.skipped and report.when == "setup":
        entry["outcome"] = (
            "xfailed" if "xfail" in keywords and hasattr(report, "wasxfail") else "skipped"
        )
    if report.failed or (report.skipped and entry["outcome"] == "skipped"):
        message, exc_type = _crash(report)
        entry.setdefault("message", message)
        entry.setdefault("exception_type", exc_type)
        if report.failed:
            entry["traceback"] = _text(report.longrepr)


def _cgroup_counters(root: str = "/sys/fs/cgroup") -> dict[str, int | None]:
    """cgroup v2 counters of this container: peak memory and CPU time so far.

    Read at the end of the session, so they cover the whole test phase even though the
    container lives only for a second or two (``docker stats`` sampling cannot see that).
    Missing files (cgroup v1, other platforms) give ``None``; values are never estimated.
    Diagnostic only: the code under test runs in this process and could alter them.
    """
    peak: int | None = None
    cpu: int | None = None
    try:
        with open(os.path.join(root, "memory.peak"), encoding="ascii") as handle:
            peak = int(handle.read().strip())
    except (OSError, ValueError):
        peak = None
    try:
        with open(os.path.join(root, "cpu.stat"), encoding="ascii") as handle:
            for line in handle:
                key, _, value = line.partition(" ")
                if key == "usage_usec":
                    cpu = int(value.strip())
                    break
    except (OSError, ValueError):
        cpu = None
    return {"memory_peak_bytes": peak, "cpu_usage_usec": cpu}


def pytest_sessionfinish(session: Any, exitstatus: int) -> None:
    path = os.environ.get("SHPA_REPORT_PATH")
    if not path:
        return
    try:
        import pytest

        pytest_version = pytest.__version__
    except Exception:  # pragma: no cover - pytest is importable when this runs
        pytest_version = None
    tests = list(_state["tests"].values())
    summary: dict[str, int] = {}
    for test in tests:
        summary[test["outcome"]] = summary.get(test["outcome"], 0) + 1
    report = {
        "format": "shpa-pytest-report/1",
        "exitstatus": int(exitstatus),
        "duration_s": round(time.time() - _state["started"], 3),
        "python_version": platform.python_version(),
        "pytest_version": pytest_version,
        "collected": _state["collected"],
        "summary": summary,
        "tests": tests,
        "collection_errors": _state["collection_errors"],
        "cgroup": _cgroup_counters(),
    }
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(report, handle)
