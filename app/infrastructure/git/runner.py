"""Hardened git subprocess runner.

* Argument lists only (never ``shell=True``); ``--`` separates options from paths/URLs.
* Minimal environment: system/global git config are ignored (``GIT_CONFIG_NOSYSTEM``,
  ``GIT_CONFIG_GLOBAL=<null device>``), so a user's aliases, hooks, filters, credential helpers
  or ``core.sshCommand`` cannot run. Terminal prompts are disabled.
* Per-command config: hooks point to an empty directory, no fsmonitor, no symlink creation,
  no autocrlf conversion, only ``file`` and ``https`` transports, no submodule recursion,
  LFS filters disabled, no automatic gc/maintenance, no commit signing.
* Every call has a timeout; failures raise typed ``GitError`` with redacted stderr.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from app.core.security import redact_secrets


class GitError(Exception):
    code: ClassVar[str] = "git_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class GitNotAvailableError(GitError):
    code = "git_not_available"


class GitTimeoutError(GitError):
    code = "git_timeout"


class GitCommandError(GitError):
    code = "git_command_failed"

    def __init__(self, message: str, *, returncode: int, stderr: str) -> None:
        super().__init__(message)
        self.returncode = returncode
        self.stderr = stderr


@dataclass(frozen=True, slots=True)
class GitResult:
    returncode: int
    stdout: bytes
    stderr: str

    @property
    def text(self) -> str:
        return self.stdout.decode("utf-8", errors="replace")


_PASSTHROUGH_ENV = ("PATH", "SYSTEMROOT", "SystemRoot", "WINDIR", "TEMP", "TMP", "TMPDIR")


class GitRunner:
    def __init__(
        self,
        *,
        sandbox_dir: str | Path,
        timeout_seconds: float = 120.0,
        git_executable: str | None = None,
    ) -> None:
        executable = git_executable or shutil.which("git")
        if not executable:
            raise GitNotAvailableError("git executable not found on PATH")
        self.executable = executable
        self.timeout = timeout_seconds
        self.sandbox = Path(sandbox_dir).resolve()
        self.hooks_dir = self.sandbox / "empty-hooks"
        self.template_dir = self.sandbox / "empty-template"
        self.home_dir = self.sandbox / "home"
        for directory in (self.hooks_dir, self.template_dir, self.home_dir):
            directory.mkdir(parents=True, exist_ok=True)

    def _config_args(self) -> list[str]:
        settings = {
            "core.hooksPath": str(self.hooks_dir),
            "core.autocrlf": "false",
            "core.symlinks": "false",
            "core.fsmonitor": "false",
            "core.quotePath": "false",
            "core.longpaths": "true",
            "protocol.allow": "never",
            "protocol.file.allow": "always",
            "protocol.https.allow": "always",
            "submodule.recurse": "false",
            "filter.lfs.required": "false",
            "filter.lfs.smudge": "",
            "filter.lfs.clean": "",
            "filter.lfs.process": "",
            "commit.gpgSign": "false",
            "tag.gpgSign": "false",
            "gc.auto": "0",
            "maintenance.auto": "false",
            "advice.detachedHead": "false",
            "init.defaultBranch": "main",
            "credential.helper": "",
        }
        args: list[str] = []
        for key, value in settings.items():
            args += ["-c", f"{key}={value}"]
        return args

    def _env(self, extra: Mapping[str, str] | None) -> dict[str, str]:
        env = {k: v for k in _PASSTHROUGH_ENV if (v := os.environ.get(k)) is not None}
        env.update(
            {
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_ATTR_NOSYSTEM": "1",
                "GIT_TERMINAL_PROMPT": "0",
                "GIT_ASKPASS": "",
                "SSH_ASKPASS": "",
                "GIT_NO_REPLACE_OBJECTS": "1",
                "HOME": str(self.home_dir),
                "LC_ALL": "C",
                "LANG": "C",
            }
        )
        if extra:
            env.update(extra)
        return env

    def run(
        self,
        args: Sequence[str],
        *,
        cwd: str | Path,
        check: bool = True,
        env_extra: Mapping[str, str] | None = None,
        timeout: float | None = None,
    ) -> GitResult:
        command = [self.executable, *self._config_args(), *args]
        try:
            completed = subprocess.run(  # noqa: S603 - fixed executable, argument list, no shell
                command,
                cwd=str(cwd),
                env=self._env(env_extra),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=timeout or self.timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise GitTimeoutError(
                f"git {args[0] if args else ''} timed out after {timeout or self.timeout}s"
            ) from exc
        except OSError as exc:
            raise GitNotAvailableError(f"cannot execute git: {exc}") from exc
        stderr = redact_secrets(completed.stderr.decode("utf-8", errors="replace"))[:2000]
        result = GitResult(completed.returncode, completed.stdout, stderr)
        if check and completed.returncode != 0:
            raise GitCommandError(
                f"git {args[0] if args else ''} failed ({completed.returncode}): "
                f"{stderr.strip()[:300]}",
                returncode=completed.returncode,
                stderr=stderr,
            )
        return result
