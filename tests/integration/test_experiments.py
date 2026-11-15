"""Experiment CLI, application wiring of the test runner, and opt-in Docker / Ollama runs."""

from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from app.core.config import Settings
from app.domain.enums import RepairOutcomeKind, RunStatus
from app.experiments.runner import run_scenario
from app.experiments.scenarios import SCENARIOS
from app.infrastructure.docker.test_runner import DockerRunnerConfig, DockerTestRunner
from app.main import build_test_runner, create_app
from app.services.repair_controller import RepairController
from app.services.testing.fake_runner import FakeTestRunner

IMAGE = os.environ.get("DOCKER_IMAGE", "self-healing-test-runner:py3.13")


# ------------------------------------------------------------------ experiment CLI
def test_run_experiment_cli_writes_csv_and_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from scripts.run_experiment import main

    code = main(
        [
            "--scenario",
            "name_error",
            "--scenario",
            "three_failures",
            "--scenario",
            "not_reproduced",
            "--workdir",
            str(tmp_path),
            "--experiment-id",
            "cli",
        ]
    )
    assert code == 0
    out = tmp_path / "cli"
    for table in ("analysis", "patch", "test", "repair"):
        assert (out / f"{table}.csv").is_file()
    with (out / "repair.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert sorted(r["outcome"] for r in rows) == [
        "FAILED_MAX_ATTEMPTS",
        "NOT_REPRODUCED",
        "VERIFIED",
    ]
    summary = json.loads((out / "summary.json").read_bytes())
    [group] = summary["repair"]
    assert group["eligible"] == 2
    assert group["repair_success_rate"] == 0.5
    assert group["excluded_from_denominator"]["NOT_REPRODUCED"] == 1
    assert len(summary["runs"]) == 3
    assert "name_error" in capsys.readouterr().out


def test_run_experiment_cli_list_and_unknown(capsys: pytest.CaptureFixture[str]) -> None:
    from scripts.run_experiment import main

    assert main(["--list"]) == 0
    listing = capsys.readouterr().out
    assert all(name in listing for name in SCENARIOS)
    with pytest.raises(SystemExit):
        main(["--scenario", "nope"])


# ------------------------------------------------------------------ wiring
def test_build_test_runner_maps_settings(settings: Settings) -> None:
    assert build_test_runner(settings) is None  # conftest: TEST_RUNNER=none
    docker = settings.model_copy(
        update={
            "test_runner": "docker",
            "docker_memory_limit": "512m",
            "docker_pids_limit": 128,
            "test_timeout_seconds": 42,
            "test_install_network": "egress",
        }
    )
    runner = build_test_runner(docker)
    assert isinstance(runner, DockerTestRunner)
    assert runner.config.memory == "512m"
    assert runner.config.pids_limit == 128
    assert runner.config.test_timeout_seconds == 42
    assert runner.config.install_network == "egress"


def test_create_app_uses_repair_controller_with_a_runner(settings: Settings) -> None:
    app = create_app(settings, test_runner=FakeTestRunner([]))
    assert isinstance(app.state.test_runner, FakeTestRunner)
    assert isinstance(app.state.repair_stage, RepairController)
    single = create_app(settings, test_runner=None)
    assert single.state.test_runner is None
    assert not isinstance(single.state.repair_stage, RepairController)
    for application in (app, single):  # never started: dispose the engines explicitly
        application.state.database.dispose()


# ------------------------------------------------------------------ real Docker (opt-in)
def _docker_ready() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        probe = subprocess.run(  # noqa: S603
            ["docker", "image", "inspect", IMAGE],  # noqa: S607
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return probe.returncode == 0


requires_docker = [
    pytest.mark.docker,
    pytest.mark.skipif(not _docker_ready(), reason=f"docker daemon or image {IMAGE} missing"),
]


@pytest.mark.parametrize(
    ("name", "status"),
    [
        ("name_error", RunStatus.VERIFIED),
        ("syntax_error", RunStatus.VERIFIED),
        ("docker_timeout", RunStatus.VERIFIED),
        ("dependency_install_failure", RunStatus.VERIFIED),
        ("three_failures", RunStatus.FAILED),
        ("not_reproduced", RunStatus.UNSUPPORTED),
    ],
)
@pytest.mark.docker
def test_scenarios_in_real_docker(name: str, status: RunStatus, tmp_path: Path) -> None:
    if not _docker_ready():
        pytest.skip(f"docker daemon or image {IMAGE} missing")
    scenario = SCENARIOS[name]
    runner = DockerTestRunner(
        DockerRunnerConfig(image=IMAGE, test_timeout_seconds=scenario.test_timeout_seconds)
    )
    result = run_scenario(scenario, workdir=tmp_path, test_runner=runner)
    assert result.status is status, result.failure_reason
    assert result.outcome_kind is scenario.expected_outcome
    leftovers = subprocess.run(
        ["docker", "ps", "-aq", "--filter", "label=io.self-healing-agent=1"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert leftovers == []


@pytest.mark.docker
def test_scenario_to_pull_request_with_real_docker_and_git_push(tmp_path: Path) -> None:
    if not _docker_ready():
        pytest.skip(f"docker daemon or image {IMAGE} missing")
    scenario = SCENARIOS["second_attempt_success"]
    runner = DockerTestRunner(DockerRunnerConfig(image=IMAGE, test_timeout_seconds=60))
    result = run_scenario(scenario, workdir=tmp_path, test_runner=runner, pull_requests="git")
    assert result.status is RunStatus.PR_CREATED, result.failure_reason
    assert result.github is not None
    assert result.outcome is not None
    assert result.github.get_branch_sha(f"self-healing/{result.run_id}") == (
        result.outcome.verified_commit_sha
    )
    assert result.github.pulls[0].draft


@pytest.mark.docker
def test_real_container_has_no_network_and_runs_unprivileged(tmp_path: Path) -> None:
    if not _docker_ready():
        pytest.skip(f"docker daemon or image {IMAGE} missing")
    import io
    import tarfile

    probe = (
        b"import os, socket, pytest\n"
        b"def test_isolation():\n"
        b"    assert os.getuid() == 65534\n"
        b"    with pytest.raises(OSError):\n"
        b"        socket.create_connection(('1.1.1.1', 53), timeout=3)\n"
        b"    with pytest.raises(OSError):\n"
        b"        open('/etc/evil', 'w')\n"
        b"    assert not os.path.exists('/var/run/docker.sock')\n"
        b"    assert 'GITHUB_TOKEN' not in os.environ and 'OPENAI_API_KEY' not in os.environ\n"
    )
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        info = tarfile.TarInfo("test_probe.py")
        info.size = len(probe)
        tar.addfile(info, io.BytesIO(probe))
    result = DockerTestRunner(DockerRunnerConfig(image=IMAGE, test_timeout_seconds=60)).run(
        buffer.getvalue(), ref="probe", label="isolation-probe"
    )
    assert result.status.value == "PASSED", result.test_phase


# ------------------------------------------------------------------ real Ollama (opt-in)
@pytest.mark.live
@pytest.mark.docker
def test_ollama_end_to_end(tmp_path: Path) -> None:
    """Real model + real Docker. Outcome is recorded, not asserted: models vary."""
    if not _docker_ready():
        pytest.skip(f"docker daemon or image {IMAGE} missing")
    import httpx

    from app.llm.base import GenerationConfig
    from app.llm.ollama_provider import OllamaProvider

    url = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
    model = os.environ.get("OLLAMA_MODEL", "qwen2.5:7b-instruct-q4_K_M")
    try:
        tags = httpx.get(f"{url}/api/tags", timeout=5)
        tags.raise_for_status()
    except httpx.HTTPError:
        pytest.skip("ollama not reachable")
    if model not in {m.get("name") for m in tags.json().get("models", [])}:
        pytest.skip(f"ollama model {model} not installed")
    config = GenerationConfig(temperature=0.0, seed=42, max_output_tokens=2048, timeout_seconds=600)
    result = run_scenario(
        SCENARIOS["name_error"],
        workdir=tmp_path,
        test_runner=DockerTestRunner(DockerRunnerConfig(image=IMAGE)),
        provider_factory=lambda: OllamaProvider(base_url=url, model=model, config=config),
    )
    assert result.outcome is not None
    assert result.outcome_kind in set(RepairOutcomeKind) - {RepairOutcomeKind.NOT_REPRODUCED}
    assert result.status is not RunStatus.PR_CREATED  # never beyond VERIFIED in phase 5
