"""Docker test runner: executes untrusted repository tests in restricted containers.

Three containers per test run, all labelled for orphan cleanup:

1. **prepare** - no network, no repository code executed: the source tar (``git archive``
   of the exact commit, no ``.git``, no untracked files) is copied into a fresh volume and
   ``chown``-ed to the unprivileged user (only ``CHOWN``/``FOWNER`` capabilities).
2. **install** - dependency phase. Default ``TEST_INSTALL_NETWORK=none``: offline check that
   the requirements are already satisfied by the image. Network only if the operator names a
   Docker network explicitly (e.g. one with an egress proxy); never automatic.
3. **test** - ``--network none``; source volume is a private copy (writable), dependency volume
   read-only; pytest with an in-tree report plugin.

Every container: non-root user, ``--cap-drop ALL``, ``no-new-privileges``, read-only root
filesystem, ``/tmp`` tmpfs with size limit, memory/swap, CPU, PID, file-size and open-file
limits, bounded logs, explicit environment only (no host variables, credentials or sockets),
timeout and cancellation (``docker kill``), and removal of containers and volumes in all cases.

Docker is not a strong isolation boundary (shared kernel); see docs/architecture.md §13.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import tarfile
import threading
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from importlib import resources
from typing import Any

from app.domain.testing import (
    CancelCheck,
    InfraHealth,
    PhaseResult,
    TestEnvironment,
    TestRunResult,
    TestRunStatus,
)
from app.infrastructure.docker.cli import DockerCLI, DockerCommandError, DockerError
from app.services.testing.results import parse_test_run

logger = logging.getLogger(__name__)

LABEL = "io.self-healing-agent"
_PLUGIN_DIR = ".shpa"
_UNITS = {
    "b": 1,
    "kb": 1000,
    "kib": 1024,
    "mb": 1000**2,
    "mib": 1024**2,
    "gb": 1000**3,
    "gib": 1024**3,
}


@dataclass(frozen=True, slots=True)
class DockerRunnerConfig:
    image: str = "self-healing-test-runner:py3.13"
    memory: str = "1g"
    cpus: float = 1.0
    pids_limit: int = 256
    tmpfs_size: str = "256m"
    file_size_limit_bytes: int = 100 * 1024 * 1024
    nofile_limit: int = 1024
    test_timeout_seconds: float = 300
    install_timeout_seconds: float = 300
    prepare_timeout_seconds: float = 120
    install_network: str = "none"
    pip_index_url: str = ""
    requirements_files: tuple[str, ...] = ("requirements.txt",)
    pytest_args: tuple[str, ...] = ()
    collect_stats: bool = True
    output_tail_bytes: int = 20_000
    user: str = "65534:65534"
    poll_interval_seconds: float = 0.5

    def limits(self) -> dict[str, Any]:
        return {
            "memory": self.memory,
            "cpus": self.cpus,
            "pids_limit": self.pids_limit,
            "tmpfs_size": self.tmpfs_size,
            "file_size_limit_bytes": self.file_size_limit_bytes,
            "nofile_limit": self.nofile_limit,
            "test_timeout_seconds": self.test_timeout_seconds,
            "install_timeout_seconds": self.install_timeout_seconds,
            "user": self.user,
            "test_network": "none",
            "install_network": self.install_network,
        }


@dataclass(slots=True)
class _StatsSampler:
    """Best-effort sampling of ``docker stats`` (peak memory, max CPU %)."""

    cli: DockerCLI
    container: str
    interval: float = 1.0
    peak_memory: int | None = None
    max_cpu: float | None = None
    _stop: threading.Event = field(default_factory=threading.Event)
    _thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, daemon=True, name="docker-stats")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                out = self.cli.run(
                    [
                        "stats",
                        "--no-stream",
                        "--format",
                        "{{.MemUsage}}|{{.CPUPerc}}",
                        self.container,
                    ],
                    check=False,
                    timeout=10,
                ).text.strip()
                self._record(out)
            except DockerError:
                pass
            self._stop.wait(self.interval)

    def _record(self, line: str) -> None:
        if "|" not in line:
            return
        memory, cpu = line.split("|", 1)
        used = parse_size(memory.split("/")[0].strip())
        if not used:
            return  # container already stopped (docker reports 0B): not a measurement
        self.peak_memory = max(self.peak_memory or 0, used)
        try:
            value = float(cpu.strip().rstrip("%"))
        except ValueError:
            return
        self.max_cpu = max(self.max_cpu or 0.0, value)


def parse_size(text: str) -> int | None:
    match = re.fullmatch(r"([\d.]+)\s*([A-Za-z]*)", text.strip())
    if not match:
        return None
    unit = (match.group(2) or "b").lower()
    factor = _UNITS.get(unit)
    return int(float(match.group(1)) * factor) if factor else None


def _resource(name: str) -> bytes:
    return resources.files("app.infrastructure.docker").joinpath(name).read_bytes()


def augment_archive(archive: bytes) -> tuple[bytes, set[str]]:
    """Add the report plugin and install helper under ``.shpa/``; return member names."""
    out = io.BytesIO()
    with (
        tarfile.open(fileobj=io.BytesIO(archive), mode="r:*") as source,
        tarfile.open(fileobj=out, mode="w") as target,
    ):
        names = {m.name.removeprefix("./") for m in source.getmembers()}
        for member in source.getmembers():
            if member.name.removeprefix("./").split("/")[0] == _PLUGIN_DIR:
                continue  # never let the repository shadow our helpers
            data = source.extractfile(member) if member.isfile() else None
            target.addfile(member, data)
        for filename, arcname in (
            ("pytest_report_plugin.py", f"{_PLUGIN_DIR}/shpa_report.py"),
            ("install_helper.py", f"{_PLUGIN_DIR}/install_helper.py"),
        ):
            payload = _resource(filename)
            info = tarfile.TarInfo(arcname)
            info.size = len(payload)
            info.mode = 0o644
            target.addfile(info, io.BytesIO(payload))
    return out.getvalue(), names


def read_file_from_tar(stream: bytes, max_bytes: int = 5_000_000) -> bytes | None:
    try:
        with tarfile.open(fileobj=io.BytesIO(stream), mode="r:*") as tar:
            for member in tar.getmembers():
                if member.isfile() and member.size <= max_bytes:
                    handle = tar.extractfile(member)
                    return handle.read() if handle else None
    except tarfile.TarError:
        return None
    return None


class DockerTestRunner:
    def __init__(
        self,
        config: DockerRunnerConfig | None = None,
        *,
        cli: DockerCLI | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.config = config or DockerRunnerConfig()
        self.cli = cli or DockerCLI()
        self._clock = clock
        self._sleep = sleep

    @property
    def name(self) -> str:
        return "docker"

    # ------------------------------------------------------------------ public
    def run(
        self,
        archive: bytes,
        *,
        ref: str,
        label: str,
        cancel_check: CancelCheck | None = None,
    ) -> TestRunResult:
        cancel = cancel_check or (lambda: False)
        environment = TestEnvironment(
            runner=self.name, image=self.config.image, limits=self.config.limits()
        )
        try:
            self.cli.run(["version", "--format", "{{.Server.Version}}"], timeout=30)
            image_id, digest = self._inspect_image()
        except DockerError as exc:
            code = "image_not_available" if "No such image" in exc.message else exc.code
            return self._infra(ref, environment, code, exc.message)
        environment = environment.model_copy(update={"image_id": image_id, "image_digest": digest})

        payload, names = augment_archive(archive)
        uid = uuid.uuid4().hex[:12]
        src, deps = f"shpa-src-{uid}", f"shpa-deps-{uid}"
        containers: list[str] = []
        volumes: list[str] = []
        try:
            for volume in (src, deps):
                self.cli.run(["volume", "create", "--label", f"{LABEL}=1", volume], timeout=60)
                volumes.append(volume)
            prepared = self._prepare(payload, src, deps, label, containers)
            if prepared is not None:
                return self._infra(ref, environment, "prepare_failed", prepared)

            requirements = [r for r in self.config.requirements_files if r in names]
            install, install_report = self._install(
                requirements, src, deps, label, containers, cancel
            )
            environment = self._environment_from_install(environment, install_report)
            if install.status != "ok" and install.status != "skipped":
                return parse_test_run(
                    source_ref=ref,
                    install=install,
                    test_phase=None,
                    report=None,
                    environment=environment,
                )

            test_phase, report, sampler = self._test(src, deps, label, containers, cancel)
            if report is not None:
                environment = environment.model_copy(
                    update={
                        "python_version": environment.python_version
                        or report.get("python_version"),
                        "pytest_version": report.get("pytest_version"),
                    }
                )
            return parse_test_run(
                source_ref=ref,
                install=install,
                test_phase=test_phase,
                report=report,
                environment=environment,
                peak_memory_bytes=sampler.peak_memory if sampler else None,
                max_cpu_percent=sampler.max_cpu if sampler else None,
            )
        except DockerError as exc:
            logger.warning("docker test run failed", extra={"code": exc.code, "label": label})
            return self._infra(ref, environment, "container_failed", exc.message)
        finally:
            self._cleanup(containers, volumes)

    def health_check(self) -> InfraHealth:
        """Preflight (FAZ 8C-1A): daemon reachable and test image present; runs no container."""
        try:
            self.cli.run(["version", "--format", "{{.Server.Version}}"], timeout=30)
            image_id, _ = self._inspect_image()
        except DockerError as exc:
            code = "image_not_available" if "No such image" in exc.message else exc.code
            return InfraHealth(ok=False, code=code, detail=exc.message[:300])
        if not image_id:
            return InfraHealth(ok=False, code="image_not_available", detail=self.config.image)
        return InfraHealth(ok=True, image_id=image_id)

    def cleanup_orphans(self) -> int:
        """Remove containers/volumes left by a crashed process (call at startup)."""
        removed = 0
        try:
            ids = self.cli.run(
                ["ps", "-aq", "--filter", f"label={LABEL}=1"], timeout=30
            ).text.split()
            vols = self.cli.run(
                ["volume", "ls", "-q", "--filter", f"label={LABEL}=1"], timeout=30
            ).text.split()
        except DockerError:
            return 0
        self._cleanup(ids, vols)
        removed = len(ids) + len(vols)
        if removed:
            logger.warning("removed orphaned test containers/volumes", extra={"count": removed})
        return removed

    # ------------------------------------------------------------------ phases
    def _inspect_image(self) -> tuple[str | None, str | None]:
        out = self.cli.run(
            ["image", "inspect", "--format", "{{.Id}}|{{json .RepoDigests}}", self.config.image],
            timeout=30,
        ).text.strip()
        image_id, _, digests_json = out.partition("|")
        try:
            digests = json.loads(digests_json) if digests_json else []
        except json.JSONDecodeError:
            digests = []
        return image_id or None, (digests[0] if digests else None)

    def _base_args(self, *, network: str, label: str, user: str) -> list[str]:
        cfg = self.config
        return [
            "--label",
            f"{LABEL}=1",
            "--label",
            f"{LABEL}.label={label[:60]}",
            "--network",
            network,
            "--user",
            user,
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--read-only",
            "--tmpfs",
            f"/tmp:rw,nosuid,nodev,size={cfg.tmpfs_size}",
            "--memory",
            cfg.memory,
            "--memory-swap",
            cfg.memory,
            "--cpus",
            str(cfg.cpus),
            "--pids-limit",
            str(cfg.pids_limit),
            "--ulimit",
            f"fsize={cfg.file_size_limit_bytes}",
            "--ulimit",
            f"nofile={cfg.nofile_limit}:{cfg.nofile_limit}",
            "--log-driver",
            "json-file",
            "--log-opt",
            "max-size=1m",
            "--log-opt",
            "max-file=1",
            "--init",
        ]

    @staticmethod
    def _mount(volume: str, target: str, *, readonly: bool) -> list[str]:
        spec = f"type=volume,source={volume},target={target}"
        return ["--mount", spec + (",readonly" if readonly else "")]

    @staticmethod
    def _env(variables: dict[str, str]) -> list[str]:
        args: list[str] = []
        for key, value in variables.items():
            args += ["--env", f"{key}={value}"]
        return args

    def _prepare(
        self, payload: bytes, src: str, deps: str, label: str, containers: list[str]
    ) -> str | None:
        args = [
            "create",
            "--label",
            f"{LABEL}=1",
            "--network",
            "none",
            "--user",
            "0:0",
            "--cap-drop",
            "ALL",
            "--cap-add",
            "CHOWN",
            "--cap-add",
            "FOWNER",
            "--security-opt",
            "no-new-privileges",
            "--read-only",
            *self._mount(src, "/work", readonly=False),
            *self._mount(deps, "/deps", readonly=False),
            self.config.image,
            "chown",
            "-R",
            self.config.user,
            "/work",
            "/deps",
        ]
        container = self.cli.run(args, timeout=60).text.strip()
        containers.append(container)
        self.cli.run(
            ["cp", "-", f"{container}:/work"],
            input_bytes=payload,
            timeout=self.config.prepare_timeout_seconds,
        )
        result = self.cli.run(
            ["start", "--attach", container],
            check=False,
            timeout=self.config.prepare_timeout_seconds,
        )
        if result.returncode != 0:
            return f"prepare container exited {result.returncode}: {result.stderr.strip()[:200]}"
        return None

    def _install(
        self,
        requirements: Sequence[str],
        src: str,
        deps: str,
        label: str,
        containers: list[str],
        cancel: CancelCheck,
    ) -> tuple[PhaseResult, dict[str, Any] | None]:
        cfg = self.config
        online = cfg.install_network not in ("", "none")
        mode = "install" if online else "check"
        args = [
            *self._base_args(
                network=cfg.install_network if online else "none", label=label, user=cfg.user
            ),
            *self._mount(src, "/work", readonly=True),
            *self._mount(deps, "/deps", readonly=False),
            *self._env(
                {
                    "HOME": "/tmp",
                    "SHPA_INSTALL_MODE": mode,
                    "SHPA_REQUIREMENTS": ":".join(requirements),
                    "SHPA_INDEX_URL": cfg.pip_index_url,
                    "PIP_NO_INPUT": "1",
                }
            ),
            "--workdir",
            "/work",
            cfg.image,
            "python",
            f"/work/{_PLUGIN_DIR}/install_helper.py",
        ]
        phase, container, _ = self._run_phase(
            args, cfg.install_timeout_seconds, containers, cancel, stats=False
        )
        report = self._copy_json(container, "/deps/.shpa_install.json")
        if not requirements and phase.status == "ok":
            phase = phase.model_copy(
                update={"status": "skipped", "detail": "no requirements files"}
            )
        if phase.status == "failed" and report is not None:
            phase = phase.model_copy(
                update={"detail": f"pip exit {report.get('returncode')} ({mode})"}
            )
        return phase, report

    def _test(
        self, src: str, deps: str, label: str, containers: list[str], cancel: CancelCheck
    ) -> tuple[PhaseResult, dict[str, Any] | None, _StatsSampler | None]:
        cfg = self.config
        args = [
            *self._base_args(network="none", label=label, user=cfg.user),
            *self._mount(src, "/work", readonly=False),
            *self._mount(deps, "/deps", readonly=True),
            *self._env(
                {
                    "HOME": "/tmp",
                    "PYTHONPATH": f"/work/{_PLUGIN_DIR}:/deps",
                    "PYTHONDONTWRITEBYTECODE": "1",
                    "PYTHONHASHSEED": "0",
                    "SHPA_REPORT_PATH": f"/work/{_PLUGIN_DIR}/report.json",
                }
            ),
            "--workdir",
            "/work",
            cfg.image,
            "python",
            "-m",
            "pytest",
            "-p",
            "shpa_report",
            "-p",
            "no:cacheprovider",
            "-q",
            *cfg.pytest_args,
        ]
        phase, container, sampler = self._run_phase(
            args, cfg.test_timeout_seconds, containers, cancel, stats=cfg.collect_stats
        )
        report = None
        if phase.status in ("ok", "failed"):
            report = self._copy_json(container, f"/work/{_PLUGIN_DIR}/report.json")
        return phase, report, sampler

    def _run_phase(
        self,
        args: list[str],
        timeout: float,
        containers: list[str],
        cancel: CancelCheck,
        *,
        stats: bool,
    ) -> tuple[PhaseResult, str, _StatsSampler | None]:
        started = self._clock()
        container = self.cli.run(["run", "--detach", *args], timeout=120).text.strip()
        containers.append(container)
        sampler = _StatsSampler(self.cli, container) if stats else None
        if sampler:
            sampler.start()
        status = "ok"
        exit_code: int | None = None
        detail: str | None = None
        try:
            while True:
                state = self.cli.run(
                    [
                        "inspect",
                        "--format",
                        "{{.State.Running}} {{.State.ExitCode}} {{.State.OOMKilled}}",
                        container,
                    ],
                    timeout=30,
                ).text.split()
                if state and state[0] == "false":
                    exit_code = (
                        int(state[1]) if len(state) > 1 and state[1].lstrip("-").isdigit() else None
                    )
                    if len(state) > 2 and state[2] == "true":
                        detail = "oom_killed"
                    break
                if cancel():
                    self._kill(container)
                    status, detail = "cancelled", "run cancelled"
                    break
                if self._clock() - started > timeout:
                    self._kill(container)
                    status, detail = "timeout", f"exceeded {timeout:.0f}s"
                    break
                self._sleep(self.config.poll_interval_seconds)
        finally:
            if sampler:
                sampler.stop()
        if status == "ok" and exit_code not in (0, None):
            status = "failed"
        logs = self.cli.run(["logs", "--tail", "400", container], check=False, timeout=30)
        tail = (logs.text + logs.stderr)[-self.config.output_tail_bytes :]
        return (
            PhaseResult(
                status=status,
                exit_code=exit_code,
                duration_ms=max(0, round((self._clock() - started) * 1000)),
                output_tail=tail,
                detail=detail,
            ),
            container,
            sampler,
        )

    # ------------------------------------------------------------------ helpers
    def _copy_json(self, container: str, path: str) -> dict[str, Any] | None:
        result = self.cli.run(["cp", f"{container}:{path}", "-"], check=False, timeout=60)
        if result.returncode != 0:
            return None
        data = read_file_from_tar(result.stdout)
        if data is None:
            return None
        try:
            parsed = json.loads(data)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return None
        return parsed if isinstance(parsed, dict) else None

    def _kill(self, container: str) -> None:
        try:
            self.cli.run(["kill", container], check=False, timeout=30)
        except DockerError:
            logger.warning("could not kill container", extra={"container": container})

    def _cleanup(self, containers: Sequence[str], volumes: Sequence[str]) -> None:
        for container in containers:
            try:
                self.cli.run(["rm", "--force", "--volumes", container], check=False, timeout=60)
            except DockerError:
                logger.warning("container cleanup failed", extra={"container": container})
        for volume in volumes:
            try:
                self.cli.run(["volume", "rm", "--force", volume], check=False, timeout=60)
            except DockerError:
                logger.warning("volume cleanup failed", extra={"volume": volume})

    @staticmethod
    def _environment_from_install(
        environment: TestEnvironment, report: dict[str, Any] | None
    ) -> TestEnvironment:
        if not report:
            return environment
        packages = [str(p) for p in report.get("packages") or []][:500]
        digest = hashlib.sha256("\n".join(packages).encode()).hexdigest() if packages else None
        return environment.model_copy(
            update={
                "python_version": report.get("python_version"),
                "install_network": str(report.get("mode")),
                "dependencies": packages,
                "dependencies_sha256": digest,
            }
        )

    @staticmethod
    def _infra(ref: str, environment: TestEnvironment, code: str, detail: str) -> TestRunResult:
        return TestRunResult(
            status=TestRunStatus.INFRA_ERROR,
            source_ref=ref,
            environment=environment,
            infra_error_code=code,
            infra_error_detail=detail[:500],
        )


__all__ = ["DockerCommandError", "DockerRunnerConfig", "DockerTestRunner", "augment_archive"]
