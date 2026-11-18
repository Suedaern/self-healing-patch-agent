"""DockerTestRunner against a scripted fake CLI: security flags, phases, timeouts, cleanup."""

from __future__ import annotations

import io
import json
import subprocess
import tarfile
from collections.abc import Sequence
from typing import Any

import pytest

from app.domain.testing import TestRunStatus
from app.infrastructure.docker.cli import (
    DockerCLI,
    DockerCommandError,
    DockerResult,
    DockerTimeoutError,
    DockerUnavailableError,
)
from app.infrastructure.docker.test_runner import (
    DockerRunnerConfig,
    DockerTestRunner,
    _StatsSampler,
    augment_archive,
    parse_size,
    read_file_from_tar,
)

S = TestRunStatus


def _tar(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


SOURCE = _tar(
    {
        "calc.py": b"def add(a, b):\n    return a + b\n",
        "test_calc.py": b"x",
        "requirements.txt": b"pytest\n",
    }
)
PASSING_REPORT = {
    "exitstatus": 0,
    "collected": 1,
    "python_version": "3.13.1",
    "pytest_version": "8.3.4",
    "tests": [{"nodeid": "test_calc.py::test_add", "outcome": "passed"}],
    "collection_errors": [],
}


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class FakeCLI(DockerCLI):
    """Records every docker invocation and answers like a daemon would."""

    def __init__(
        self,
        *,
        test_exit: int = 0,
        install_exit: int = 0,
        report: dict[str, Any] | None = None,
        install_report: dict[str, Any] | None = None,
        running_polls: int = 0,
        fail_on: str | None = None,
        image_missing: bool = False,
        daemon_down: bool = False,
    ) -> None:
        super().__init__(executable="docker")
        self.calls: list[list[str]] = []
        self.inputs: list[bytes] = []
        self.test_exit = test_exit
        self.install_exit = install_exit
        self.report = PASSING_REPORT if report is None else report
        self.install_report = install_report or {
            "mode": "check",
            "returncode": 0,
            "packages": ["pytest==8.3.4"],
            "python_version": "3.13.1",
        }
        self.running_polls = running_polls
        self.fail_on = fail_on
        self.image_missing = image_missing
        self.daemon_down = daemon_down
        self._counter = 0
        self._kinds: dict[str, str] = {}
        self._polls: dict[str, int] = {}
        self.killed: list[str] = []

    def _new(self, kind: str) -> str:
        self._counter += 1
        cid = f"{kind}{self._counter}"
        self._kinds[cid] = kind
        return cid

    def run(
        self,
        args: Sequence[str],
        *,
        check: bool = True,
        timeout: float | None = None,
        input_bytes: bytes | None = None,
    ) -> DockerResult:
        args = list(args)
        self.calls.append(args)
        if input_bytes is not None:
            self.inputs.append(input_bytes)
        if self.daemon_down:
            raise DockerUnavailableError("docker daemon not reachable")
        if self.fail_on and args[0] == self.fail_on:
            raise DockerCommandError(f"docker {args[0]} failed", returncode=1, stderr="boom")
        command = args[0]
        if command == "version":
            return DockerResult(0, b"27.0.0\n", "")
        if command == "image":
            if self.image_missing:
                raise DockerCommandError(
                    "Error: No such image: x", returncode=1, stderr="No such image"
                )
            return DockerResult(0, b'sha256:abc|["repo@sha256:def"]\n', "")
        if command == "create":
            return DockerResult(0, self._new("prep").encode(), "")
        if command == "run":
            kind = "test" if "pytest" in args else "install"
            return DockerResult(0, self._new(kind).encode(), "")
        if command == "inspect":
            cid = args[-1]
            polls = self._polls.get(cid, 0)
            self._polls[cid] = polls + 1
            if cid in self.killed:
                return DockerResult(0, b"false 137 false", "")
            if self._kinds[cid] == "test" and polls < self.running_polls:
                return DockerResult(0, b"true 0 false", "")
            code = self.test_exit if self._kinds[cid] == "test" else self.install_exit
            return DockerResult(0, f"false {code} false".encode(), "")
        if command == "cp" and args[1] != "-" and ":" in args[1]:
            cid, path = args[1].split(":", 1)
            payload = self.report if path.endswith("report.json") else self.install_report
            if payload == {} or cid in self.killed:
                return DockerResult(1, b"", "no such file")
            return DockerResult(
                0, _tar({path.rsplit("/", 1)[-1]: json.dumps(payload).encode()}), ""
            )
        if command == "kill":
            self.killed.append(args[1])
        if command == "logs":
            return DockerResult(0, b"1 passed\n", "")
        if command == "ps":
            return DockerResult(0, b"orphan1\norphan2\n", "")
        if command == "volume" and args[1] == "ls":
            return DockerResult(0, b"vol1\n", "")
        return DockerResult(0, b"", "")

    def of(self, command: str) -> list[list[str]]:
        return [c for c in self.calls if c[0] == command]

    def run_args(self, kind: str) -> list[str]:
        return next(c for c in self.of("run") if ("pytest" in c) == (kind == "test"))


def _runner(cli: FakeCLI, **config: Any) -> tuple[DockerTestRunner, FakeClock]:
    clock = FakeClock()
    cfg = DockerRunnerConfig(collect_stats=False, **config)
    return DockerTestRunner(cfg, cli=cli, clock=clock, sleep=clock.sleep), clock


def _pairs(args: list[str], flag: str) -> list[str]:
    return [args[i + 1] for i, a in enumerate(args) if a == flag]


# ------------------------------------------------------------------ happy path + security
def test_passing_run_records_environment() -> None:
    cli = FakeCLI()
    runner, _ = _runner(cli)
    result = runner.run(SOURCE, ref="abc123", label="run-1")
    assert result.status is S.PASSED
    assert result.passed == 1
    env = result.environment
    assert env is not None
    assert (env.image_id, env.image_digest) == ("sha256:abc", "repo@sha256:def")
    assert env.python_version == "3.13.1"
    assert env.pytest_version == "8.3.4"
    assert env.dependencies == ["pytest==8.3.4"]
    assert env.dependencies_sha256
    assert env.limits["test_network"] == "none"


@pytest.mark.parametrize("kind", ["install", "test"])
def test_containers_are_locked_down(kind: str) -> None:
    cli = FakeCLI()
    runner, _ = _runner(cli)
    runner.run(SOURCE, ref="abc", label="run-1")
    args = cli.run_args(kind)
    assert _pairs(args, "--network") == ["none"]
    assert _pairs(args, "--user") == ["65534:65534"]
    assert _pairs(args, "--cap-drop") == ["ALL"]
    assert "--cap-add" not in args
    assert _pairs(args, "--security-opt") == ["no-new-privileges"]
    assert "--read-only" in args
    assert "--init" in args
    assert "--privileged" not in args
    assert _pairs(args, "--memory") == ["1g"]
    assert _pairs(args, "--memory-swap") == ["1g"]  # no swap beyond the memory limit
    assert _pairs(args, "--pids-limit") == ["256"]
    assert _pairs(args, "--cpus") == ["1.0"]
    assert any(
        t.startswith("/tmp:") and "size=256m" in t and "nosuid" in t
        for t in _pairs(args, "--tmpfs")
    )
    assert any(u.startswith("fsize=") for u in _pairs(args, "--ulimit"))
    assert any(u.startswith("nofile=") for u in _pairs(args, "--ulimit"))
    joined = " ".join(args)
    assert "docker.sock" not in joined
    assert "--volume" not in args
    assert "-v" not in args
    assert all(m.startswith("type=volume,source=shpa-") for m in _pairs(args, "--mount"))
    env_keys = {e.split("=", 1)[0] for e in _pairs(args, "--env")}
    assert "--env-file" not in args
    allowed = {
        "HOME",
        "PYTHONPATH",
        "PYTHONDONTWRITEBYTECODE",
        "PYTHONHASHSEED",
        "SHPA_REPORT_PATH",
        "SHPA_INSTALL_MODE",
        "SHPA_REQUIREMENTS",
        "SHPA_INDEX_URL",
        "PIP_NO_INPUT",
    }
    assert env_keys <= allowed


def test_test_phase_mounts_dependencies_read_only_and_install_mounts_source_read_only() -> None:
    cli = FakeCLI()
    runner, _ = _runner(cli)
    runner.run(SOURCE, ref="abc", label="run-1")
    test_mounts = _pairs(cli.run_args("test"), "--mount")
    install_mounts = _pairs(cli.run_args("install"), "--mount")
    assert any("target=/deps,readonly" in m for m in test_mounts)
    assert any("target=/work,readonly" in m for m in install_mounts)


def test_prepare_container_has_no_network_and_minimal_capabilities() -> None:
    cli = FakeCLI()
    runner, _ = _runner(cli)
    runner.run(SOURCE, ref="abc", label="run-1")
    [create] = cli.of("create")
    assert _pairs(create, "--network") == ["none"]
    assert _pairs(create, "--cap-drop") == ["ALL"]
    assert sorted(_pairs(create, "--cap-add")) == ["CHOWN", "FOWNER"]
    assert create[-5:] == ["chown", "-R", "65534:65534", "/work", "/deps"]
    # the archive is streamed in, with our helpers added
    [payload] = cli.inputs
    with tarfile.open(fileobj=io.BytesIO(payload)) as tar:
        names = set(tar.getnames())
    assert {"calc.py", ".shpa/shpa_report.py", ".shpa/install_helper.py"} <= names


def test_install_is_offline_check_by_default() -> None:
    cli = FakeCLI()
    runner, _ = _runner(cli)
    runner.run(SOURCE, ref="abc", label="run-1")
    env = dict(e.split("=", 1) for e in _pairs(cli.run_args("install"), "--env"))
    assert env["SHPA_INSTALL_MODE"] == "check"
    assert env["SHPA_REQUIREMENTS"] == "requirements.txt"


def test_install_network_only_when_explicitly_named() -> None:
    cli = FakeCLI()
    runner, _ = _runner(cli, install_network="shpa-egress", pip_index_url="https://proxy/simple")
    runner.run(SOURCE, ref="abc", label="run-1")
    install = cli.run_args("install")
    env = dict(e.split("=", 1) for e in _pairs(install, "--env"))
    assert _pairs(install, "--network") == ["shpa-egress"]
    assert env["SHPA_INSTALL_MODE"] == "install"
    assert _pairs(cli.run_args("test"), "--network") == ["none"]  # tests stay offline


def test_no_requirements_file_skips_install() -> None:
    cli = FakeCLI()
    runner, _ = _runner(cli)
    result = runner.run(_tar({"test_a.py": b"x"}), ref="abc", label="r")
    assert result.status is S.PASSED
    assert result.install is not None
    assert result.install.status == "skipped"


def test_cleanup_removes_every_container_and_volume() -> None:
    cli = FakeCLI()
    runner, _ = _runner(cli)
    runner.run(SOURCE, ref="abc", label="r")
    removed = {c[-1] for c in cli.of("rm")}
    assert removed == {"prep1", "install2", "test3"}
    volume_rm = [c[-1] for c in cli.of("volume") if c[1] == "rm"]
    volume_create = [c[-1] for c in cli.of("volume") if c[1] == "create"]
    assert sorted(volume_rm) == sorted(volume_create)
    assert len(volume_create) == 2
    for create in cli.of("volume"):
        if create[1] == "create":
            assert "io.self-healing-agent=1" in create


# ------------------------------------------------------------------ outcomes
def test_failing_tests() -> None:
    report = {
        **PASSING_REPORT,
        "exitstatus": 1,
        "tests": [{"nodeid": "t::a", "outcome": "failed", "message": "NameError: x"}],
    }
    runner, _ = _runner(FakeCLI(test_exit=1, report=report))
    result = runner.run(SOURCE, ref="abc", label="r")
    assert result.status is S.FAILED
    assert result.failing[0].message == "NameError: x"


def test_install_failure_skips_tests() -> None:
    cli = FakeCLI(install_exit=1, install_report={"mode": "check", "returncode": 1})
    runner, _ = _runner(cli)
    result = runner.run(SOURCE, ref="abc", label="r")
    assert result.status is S.INSTALL_FAILED
    assert result.install is not None
    assert "pip exit 1" in (result.install.detail or "")
    assert len(cli.of("run")) == 1  # no test container
    assert len(cli.of("rm")) == 2  # still cleaned up


def test_timeout_kills_container() -> None:
    cli = FakeCLI(running_polls=10_000)
    runner, _ = _runner(cli, test_timeout_seconds=5, poll_interval_seconds=1)
    result = runner.run(SOURCE, ref="abc", label="r")
    assert result.status is S.TIMEOUT
    assert result.timed_out
    assert cli.killed == ["test3"]
    assert "test3" in {c[-1] for c in cli.of("rm")}


def test_cancellation_kills_container() -> None:
    cli = FakeCLI(running_polls=10_000)
    runner, _ = _runner(cli)
    state = {"polls": 0}

    def cancel() -> bool:
        state["polls"] += 1
        return state["polls"] > 3

    result = runner.run(SOURCE, ref="abc", label="r", cancel_check=cancel)
    assert result.status is S.CANCELLED
    assert cli.killed == ["test3"]
    assert {c[-1] for c in cli.of("rm")} == {"prep1", "install2", "test3"}


def test_missing_report_is_infra_error() -> None:
    runner, _ = _runner(FakeCLI(report={}))
    result = runner.run(SOURCE, ref="abc", label="r")
    assert (result.status, result.infra_error_code) == (S.INFRA_ERROR, "report_missing")


@pytest.mark.parametrize(
    ("cli", "code"),
    [
        (FakeCLI(daemon_down=True), "docker_unavailable"),
        (FakeCLI(image_missing=True), "image_not_available"),
    ],
)
def test_daemon_or_image_problems_are_infra_errors(cli: FakeCLI, code: str) -> None:
    runner, _ = _runner(cli)
    result = runner.run(SOURCE, ref="abc", label="r")
    assert (result.status, result.infra_error_code) == (S.INFRA_ERROR, code)
    assert not cli.of("run")


@pytest.mark.parametrize(
    ("cli", "code"),
    [
        (FakeCLI(daemon_down=True), "docker_unavailable"),
        (FakeCLI(image_missing=True), "image_not_available"),
    ],
)
def test_health_check_reports_daemon_and_image_problems(cli: FakeCLI, code: str) -> None:
    """FAZ 8C-1A preflight: never starts a container, never runs tests."""
    runner, _ = _runner(cli)
    health = runner.health_check()
    assert (health.ok, health.code) == (False, code)
    assert not cli.of("run")
    assert not cli.of("volume")


def test_health_check_ok_records_image_id() -> None:
    cli = FakeCLI()
    runner, _ = _runner(cli)
    health = runner.health_check()
    assert health.ok
    assert health.image_id
    assert [c[0] for c in cli.calls] == ["version", "image"]


def test_corrupt_report_is_infra_error_not_a_test_result() -> None:
    class CorruptReport(FakeCLI):
        def run(self, args, *, check=True, timeout=None, input_bytes=None):  # type: ignore[no-untyped-def]
            command = list(args)
            if command[0] == "cp" and str(command[1]).endswith("report.json"):
                self.calls.append(list(args))
                return DockerResult(0, _tar({"report.json": b"{not json"}), "")
            return super().run(args, check=check, timeout=timeout, input_bytes=input_bytes)

    runner, _ = _runner(CorruptReport())
    result = runner.run(SOURCE, ref="abc", label="r")
    assert (result.status, result.infra_error_code) == (S.INFRA_ERROR, "report_missing")


def test_docker_error_mid_run_is_infra_and_cleans_up() -> None:
    cli = FakeCLI(fail_on="run")
    runner, _ = _runner(cli)
    result = runner.run(SOURCE, ref="abc", label="r")
    assert (result.status, result.infra_error_code) == (S.INFRA_ERROR, "container_failed")
    assert [c[-1] for c in cli.of("rm")] == ["prep1"]
    assert len([c for c in cli.of("volume") if c[1] == "rm"]) == 2


def test_prepare_failure_is_infra() -> None:
    class PrepFails(FakeCLI):
        def run(self, args: Sequence[str], **kw: Any) -> DockerResult:
            if args[0] == "start":
                self.calls.append(list(args))
                return DockerResult(1, b"", "chown: denied")
            return super().run(args, **kw)

    runner, _ = _runner(PrepFails())
    result = runner.run(SOURCE, ref="abc", label="r")
    assert result.infra_error_code == "prepare_failed"


def test_cleanup_orphans() -> None:
    cli = FakeCLI()
    runner, _ = _runner(cli)
    assert runner.cleanup_orphans() == 3
    assert {c[-1] for c in cli.of("rm")} == {"orphan1", "orphan2"}
    assert DockerTestRunner(cli=FakeCLI(daemon_down=True)).cleanup_orphans() == 0


# ------------------------------------------------------------------ helpers
def test_augment_archive_cannot_be_shadowed_by_repository() -> None:
    malicious = _tar({"a.py": b"ok", ".shpa/shpa_report.py": b"import os; os.system('evil')"})
    payload, names = augment_archive(malicious)
    assert ".shpa/shpa_report.py" in names
    with tarfile.open(fileobj=io.BytesIO(payload)) as tar:
        members = [m.name for m in tar.getmembers()]
        assert members.count(".shpa/shpa_report.py") == 1
        handle = tar.extractfile(".shpa/shpa_report.py")
        assert handle is not None
        assert b"evil" not in handle.read()


def test_read_file_from_tar() -> None:
    assert read_file_from_tar(_tar({"r.json": b"{}"})) == b"{}"
    assert read_file_from_tar(b"not a tar") is None
    assert read_file_from_tar(_tar({"big": b"x" * 20}), max_bytes=10) is None


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("12MiB", 12 * 1024**2),
        ("1.5GiB", int(1.5 * 1024**3)),
        ("0B", 0),
        ("512kB", 512_000),
        ("7", 7),
        ("abc", None),
        ("3XB", None),
    ],
)
def test_parse_size(text: str, value: int | None) -> None:
    assert parse_size(text) == value


def _peak(sampler: _StatsSampler) -> int | None:
    return sampler.peak_memory


def test_stats_sampler_ignores_stopped_container_samples() -> None:
    sampler = _StatsSampler(FakeCLI(), "c")
    sampler._record("0B / 0B|0.00%")
    assert _peak(sampler) is None
    sampler._record("20MiB / 1GiB|35.5%")
    sampler._record("10MiB / 1GiB|80.0%")
    sampler._record("garbage")
    assert _peak(sampler) == 20 * 1024**2
    assert sampler.max_cpu == 80.0


def test_limits_snapshot() -> None:
    limits = DockerRunnerConfig(memory="512m").limits()
    assert limits["memory"] == "512m"
    assert limits["install_network"] == "none"


# ------------------------------------------------------------------ DockerCLI
def test_cli_passes_only_allow_listed_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_secret")
    monkeypatch.setenv("DOCKER_HOST", "npipe://x")
    seen: dict[str, Any] = {}

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        seen.update(kwargs, cmd=cmd)
        return subprocess.CompletedProcess(cmd, 0, b"ok", b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    result = DockerCLI(executable="docker").run(["ps"])
    assert result.text == "ok"
    assert seen["cmd"] == ["docker", "ps"]
    assert "shell" not in seen
    assert "OPENAI_API_KEY" not in seen["env"]
    assert "GITHUB_TOKEN" not in seen["env"]
    assert seen["env"]["DOCKER_HOST"] == "npipe://x"


def test_cli_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    no_docker = DockerCLI(executable="docker")
    no_docker.executable = ""  # as if shutil.which() found nothing
    with pytest.raises(DockerUnavailableError):
        no_docker.run(["ps"])

    def daemon_down(cmd: list[str], **_: Any) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(cmd, 1, b"", b"Cannot connect to the Docker daemon")

    monkeypatch.setattr(subprocess, "run", daemon_down)
    with pytest.raises(DockerUnavailableError):
        DockerCLI(executable="docker").run(["ps"])
    assert DockerCLI(executable="docker").run(["ps"], check=False).returncode == 1

    def failing(cmd: list[str], **_: Any) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(
            cmd, 125, b"", b"token=ghp_abcdefghijklmnopqrstuvwxyz0123456789 bad"
        )

    monkeypatch.setattr(subprocess, "run", failing)
    with pytest.raises(DockerCommandError) as info:
        DockerCLI(executable="docker").run(["run"])
    assert info.value.returncode == 125
    assert "ghp_abcdefghijklmnopqrstuvwxyz0123456789" not in info.value.stderr

    def slow(cmd: list[str], **_: Any) -> subprocess.CompletedProcess[bytes]:
        raise subprocess.TimeoutExpired(cmd, 1)

    monkeypatch.setattr(subprocess, "run", slow)
    with pytest.raises(DockerTimeoutError):
        DockerCLI(executable="docker").run(["ps"], timeout=1)

    def missing(cmd: list[str], **_: Any) -> subprocess.CompletedProcess[bytes]:
        raise FileNotFoundError("docker")

    monkeypatch.setattr(subprocess, "run", missing)
    with pytest.raises(DockerUnavailableError):
        DockerCLI(executable="docker").run(["ps"])
