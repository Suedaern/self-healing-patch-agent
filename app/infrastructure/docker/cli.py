"""Docker CLI wrapper: argument lists only, timeouts, typed errors, minimal environment.

The CLI process receives only what it needs to reach the daemon (PATH, DOCKER_HOST/CONTEXT/
CONFIG/TLS and the OS profile variables Docker Desktop needs). Containers never inherit this
environment: every container variable is passed explicitly by the runner.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from typing import ClassVar

from app.core.security import redact_secrets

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
    "APPDATA",
    "LOCALAPPDATA",
    "ProgramData",
    "DOCKER_HOST",
    "DOCKER_CONTEXT",
    "DOCKER_CONFIG",
    "DOCKER_TLS_VERIFY",
    "DOCKER_CERT_PATH",
)


class DockerError(Exception):
    code: ClassVar[str] = "docker_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class DockerUnavailableError(DockerError):
    code = "docker_unavailable"


class DockerTimeoutError(DockerError):
    code = "docker_timeout"


class DockerCommandError(DockerError):
    code = "docker_command_failed"

    def __init__(self, message: str, *, returncode: int, stderr: str) -> None:
        super().__init__(message)
        self.returncode = returncode
        self.stderr = stderr


@dataclass(frozen=True, slots=True)
class DockerResult:
    returncode: int
    stdout: bytes
    stderr: str

    @property
    def text(self) -> str:
        return self.stdout.decode("utf-8", errors="replace")


class DockerCLI:
    def __init__(self, *, executable: str | None = None, timeout_seconds: float = 120.0) -> None:
        self.executable = executable or shutil.which("docker") or ""
        self.timeout = timeout_seconds

    def _env(self) -> dict[str, str]:
        return {k: v for k in _PASSTHROUGH if (v := os.environ.get(k)) is not None}

    def run(
        self,
        args: Sequence[str],
        *,
        check: bool = True,
        timeout: float | None = None,
        input_bytes: bytes | None = None,
    ) -> DockerResult:
        if not self.executable:
            raise DockerUnavailableError("docker executable not found on PATH")
        try:
            completed = subprocess.run(  # noqa: S603 - fixed executable, argument list, no shell
                [self.executable, *args],
                env=self._env(),
                input=input_bytes,
                stdin=None if input_bytes is not None else subprocess.DEVNULL,
                capture_output=True,
                timeout=timeout or self.timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise DockerTimeoutError(
                f"docker {args[0] if args else ''} timed out after {timeout or self.timeout}s"
            ) from exc
        except OSError as exc:
            raise DockerUnavailableError(f"cannot execute docker: {exc}") from exc
        stderr = redact_secrets(completed.stderr.decode("utf-8", errors="replace"))[:2000]
        result = DockerResult(completed.returncode, completed.stdout, stderr)
        if check and completed.returncode != 0:
            lowered = stderr.lower()
            if (
                "cannot connect to the docker daemon" in lowered
                or "error during connect" in lowered
            ):
                raise DockerUnavailableError(f"docker daemon not reachable: {stderr.strip()[:200]}")
            raise DockerCommandError(
                f"docker {args[0] if args else ''} failed ({completed.returncode}): "
                f"{stderr.strip()[:300]}",
                returncode=completed.returncode,
                stderr=stderr,
            )
        return result
