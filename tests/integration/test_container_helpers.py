"""The in-container helpers, exercised on the host (they normally run only inside Docker)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from app.domain.testing import PhaseResult, TestRunStatus
from app.infrastructure.docker import install_helper
from app.services.testing.results import parse_test_run

ROOT = Path(__file__).resolve().parents[2]


def _run_plugin(tmp_path: Path, files: dict[str, str]) -> tuple[int, dict[str, Any] | None]:
    for name, content in files.items():
        (tmp_path / name).write_bytes(content.encode())
    report = tmp_path / "report.json"
    env = {
        "PATH": os.environ.get("PATH", ""),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        "PYTHONPATH": str(ROOT),
        "PYTHONDONTWRITEBYTECODE": "1",
        "SHPA_REPORT_PATH": str(report),
    }
    proc = subprocess.run(  # noqa: S603 - fixed interpreter and arguments
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "app.infrastructure.docker.pytest_report_plugin",
            "-p",
            "no:cacheprovider",
            "-q",
            "-c",
            os.devnull,
            str(tmp_path),
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        timeout=120,
        check=False,
    )
    data = json.loads(report.read_bytes()) if report.exists() else None
    return proc.returncode, data


def test_plugin_reports_outcomes_and_failure_messages(tmp_path: Path) -> None:
    code, report = _run_plugin(
        tmp_path,
        {
            "test_sample.py": (
                "import pytest\n"
                "def test_ok():\n    assert 1\n"
                "def test_bad():\n    total = 1\n    assert total == 3\n"
                "def test_name():\n    return undefined_name\n"
                "@pytest.mark.skip(reason='x')\ndef test_skip():\n    pass\n"
            )
        },
    )
    assert code == 1
    assert report is not None
    outcomes = {t["nodeid"].split("::")[-1]: t for t in report["tests"]}
    assert outcomes["test_ok"]["outcome"] == "passed"
    assert outcomes["test_bad"]["outcome"] == "failed"
    assert outcomes["test_bad"]["exception_type"] == "AssertionError"
    assert outcomes["test_name"]["exception_type"] == "NameError"
    assert "undefined_name" in outcomes["test_name"]["message"]
    assert outcomes["test_skip"]["outcome"] == "skipped"
    assert report["exitstatus"] == 1
    assert report["pytest_version"]
    parsed = parse_test_run(
        source_ref="x",
        install=PhaseResult(status="ok", exit_code=0),
        test_phase=PhaseResult(status="failed", exit_code=code),
        report=report,
    )
    assert parsed.status is TestRunStatus.FAILED
    assert (parsed.passed, parsed.failed, parsed.skipped) == (1, 2, 1)


def test_plugin_reports_collection_errors(tmp_path: Path) -> None:
    code, report = _run_plugin(tmp_path, {"test_broken.py": "def test_x(:\n    pass\n"})
    assert code == 2
    assert report is not None
    [error] = report["collection_errors"]
    assert error["exception_type"] == "SyntaxError"
    parsed = parse_test_run(
        source_ref="x",
        install=PhaseResult(status="ok", exit_code=0),
        test_phase=PhaseResult(status="failed", exit_code=code),
        report=report,
    )
    assert parsed.status is TestRunStatus.COLLECTION_ERROR


def test_plugin_reports_no_tests(tmp_path: Path) -> None:
    code, report = _run_plugin(tmp_path, {"helper.py": "x = 1\n"})
    assert code == 5
    assert report is not None
    assert report["tests"] == []


def test_install_helper_check_mode_records_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    report = tmp_path / ".shpa_install.json"
    monkeypatch.setattr(install_helper, "REPORT", str(report))
    monkeypatch.setenv("SHPA_INSTALL_MODE", "check")
    monkeypatch.setenv("SHPA_REQUIREMENTS", "requirements.txt")  # absent in /work on the host
    assert install_helper.main() == 0
    data = json.loads(report.read_bytes())
    assert data["mode"] == "check"
    assert data["requirements"] == []
    assert data["returncode"] == 0
    assert any(p.startswith("pytest==") for p in data["packages"])
    capsys.readouterr()


def test_install_helper_uses_offline_flags(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, ...]] = []

    def fake_pip(*args: str) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        return subprocess.CompletedProcess(list(args), 1 if args[0] == "install" else 0, "", "err")

    monkeypatch.setattr(install_helper, "_pip", fake_pip)
    monkeypatch.setattr(install_helper, "REPORT", str(tmp_path / "r.json"))
    monkeypatch.setattr(os.path, "isfile", lambda _p: True)
    monkeypatch.setenv("SHPA_REQUIREMENTS", "requirements.txt")

    monkeypatch.setenv("SHPA_INSTALL_MODE", "check")
    assert install_helper.main() == 1
    assert "--no-index" in calls[0]
    assert "--dry-run" in calls[0]

    calls.clear()
    monkeypatch.setenv("SHPA_INSTALL_MODE", "install")
    monkeypatch.setenv("SHPA_INDEX_URL", "https://mirror.local/simple")
    install_helper.main()
    assert "--target" in calls[0]
    assert "https://mirror.local/simple" in calls[0]
    assert "--no-index" not in calls[0]
