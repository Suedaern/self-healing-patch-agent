"""Local pytest runner for TRUSTED code only (benchmark validation, oracle harness runs).

It executes the repository on the host with the current interpreter: no container, no
network isolation, no resource limits. It must never run model-generated patches; the
benchmark executor refuses it for real LLM providers (``app.benchmark.config``). It mirrors the
Docker runner's phases (offline dependency check, pytest with the same report plugin) so the
same result parser and verdict logic apply.
"""

from __future__ import annotations

import io
import json
import os
import platform
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

from app.domain.testing import CancelCheck, PhaseResult, TestEnvironment, TestRunResult
from app.infrastructure.docker.test_runner import augment_archive
from app.services.testing.results import parse_test_run

_PASSTHROUGH = (
    "PATH",
    "SYSTEMROOT",
    "SystemRoot",
    "WINDIR",
    "TEMP",
    "TMP",
    "TMPDIR",
    "HOME",
    "USERPROFILE",
    "LOCALAPPDATA",
    "APPDATA",
)


def make_archive(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for rel in sorted(files):
            data = files[rel].encode("utf-8")
            info = tarfile.TarInfo(rel)
            info.size = len(data)
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


class LocalPytestRunner:
    def __init__(
        self,
        *,
        python: str = sys.executable,
        timeout_seconds: float = 120,
        requirements_files: tuple[str, ...] = ("requirements.txt",),
    ) -> None:
        self._python = python
        self._timeout = timeout_seconds
        self._requirements = requirements_files

    @property
    def name(self) -> str:
        return "local"

    def _env(self, work: Path) -> dict[str, str]:
        env = {k: v for k in _PASSTHROUGH if (v := os.environ.get(k)) is not None}
        env.update(
            {
                "PYTHONPATH": str(work / ".shpa"),
                "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONHASHSEED": "0",
                "SHPA_REPORT_PATH": str(work / ".shpa" / "report.json"),
                "PIP_NO_INPUT": "1",
                "PIP_DISABLE_PIP_VERSION_CHECK": "1",
            }
        )
        return env

    def _phase(self, args: list[str], work: Path) -> PhaseResult:
        started = time.monotonic()
        try:
            done = subprocess.run(  # noqa: S603 - fixed interpreter, argument list, no shell
                args,
                cwd=work,
                env=self._env(work),
                capture_output=True,
                timeout=self._timeout,
                check=False,
                stdin=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired:
            return PhaseResult(status="timeout", detail=f"exceeded {self._timeout:.0f}s")
        output = (done.stdout + done.stderr).decode("utf-8", errors="replace")[-20_000:]
        return PhaseResult(
            status="ok" if done.returncode == 0 else "failed",
            exit_code=done.returncode,
            duration_ms=round((time.monotonic() - started) * 1000),
            output_tail=output.replace(str(work) + os.sep, "").replace(str(work), "."),
        )

    def run(
        self,
        archive: bytes,
        *,
        ref: str,
        label: str,
        cancel_check: CancelCheck | None = None,
    ) -> TestRunResult:
        payload, names = augment_archive(archive)
        environment = TestEnvironment(
            runner=self.name, python_version=platform.python_version(), limits={"isolation": "none"}
        )
        with tempfile.TemporaryDirectory(prefix="shpa-local-") as tmp:
            work = Path(tmp)
            with tarfile.open(fileobj=io.BytesIO(payload)) as tar:
                tar.extractall(work, filter="data")
            requirements = [r for r in self._requirements if r in names]
            if requirements:
                args = [self._python, "-m", "pip", "install", "--dry-run", "--no-index"]
                for req in requirements:
                    args += ["-r", req]
                install = self._phase(args, work)
            else:
                install = PhaseResult(status="skipped", detail="no requirements files")
            if install.status not in ("ok", "skipped"):
                return parse_test_run(
                    source_ref=ref,
                    install=install,
                    test_phase=None,
                    report=None,
                    environment=environment,
                )
            test = self._phase(
                [self._python, "-m", "pytest", "-p", "shpa_report", "-p", "no:cacheprovider", "-q"],
                work,
            )
            report_path = work / ".shpa" / "report.json"
            report = None
            if report_path.is_file():
                try:
                    loaded = json.loads(report_path.read_bytes())
                    report = loaded if isinstance(loaded, dict) else None
                except (json.JSONDecodeError, UnicodeDecodeError):
                    report = None
            if report is not None:
                environment = environment.model_copy(
                    update={"pytest_version": report.get("pytest_version")}
                )
            return parse_test_run(
                source_ref=ref,
                install=install,
                test_phase=test,
                report=report,
                environment=environment,
            )
