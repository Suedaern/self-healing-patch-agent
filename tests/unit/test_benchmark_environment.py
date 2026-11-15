"""Reproducibility metadata and resource probes (no real Ollama, GPU or Docker needed)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import respx

from app.benchmark import environment as env

OLLAMA = "http://ollama.test"


@pytest.fixture
def mock() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as router:
        yield router


def test_ollama_models_and_digests(mock: respx.MockRouter) -> None:
    mock.get(f"{OLLAMA}/api/tags").respond(
        200, json={"models": [{"name": "qwen2.5:7b", "digest": "sha256:aa"}, {"name": "x"}]}
    )
    assert env.ollama_models(OLLAMA) == {"qwen2.5:7b": "sha256:aa", "x": ""}


@pytest.mark.parametrize("response", [httpx.Response(500), httpx.Response(200, text="nope")])
def test_ollama_models_unreachable_is_empty(
    mock: respx.MockRouter, response: httpx.Response
) -> None:
    mock.get(f"{OLLAMA}/api/tags").mock(return_value=response)
    assert env.ollama_models(OLLAMA) == {}


def test_ollama_connection_error(mock: respx.MockRouter) -> None:
    mock.get(f"{OLLAMA}/api/tags").mock(side_effect=httpx.ConnectError("down"))
    assert env.ollama_models(OLLAMA) == {}
    mock.get(f"{OLLAMA}/api/version").mock(side_effect=httpx.ConnectError("down"))
    assert env.ollama_version(OLLAMA) is None


def test_loaded_model_memory(mock: respx.MockRouter) -> None:
    mock.get(f"{OLLAMA}/api/ps").respond(
        200,
        json={"models": [{"name": "qwen2.5:7b", "size": 5_000_000_000, "size_vram": 3_000}]},
    )
    assert env.ollama_loaded_memory(OLLAMA, "qwen2.5:7b") == (5_000_000_000, 3_000)
    assert env.ollama_loaded_memory(OLLAMA, "other") == (None, None)


def test_loaded_model_memory_cpu_only_and_errors(mock: respx.MockRouter) -> None:
    mock.get(f"{OLLAMA}/api/ps").respond(200, json={"models": [{"model": "m", "size": 10}]})
    assert env.ollama_loaded_memory(OLLAMA, "m") == (10, 0)  # on CPU: VRAM 0 is measured
    mock.get(f"{OLLAMA}/api/ps").respond(503)
    assert env.ollama_loaded_memory(OLLAMA, "m") == (None, None)


def test_ollama_version(mock: respx.MockRouter) -> None:
    mock.get(f"{OLLAMA}/api/version").respond(200, json={"version": "0.12.3"})
    assert env.ollama_version(OLLAMA) == "0.12.3"


def test_gpu_reading_parses_nvidia_smi(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(env, "_run", lambda args, **_: "NVIDIA GeForce GTX 1650, 812, 4096")
    reading = env.gpu_reading()
    assert reading.status == "available"
    assert reading.used_bytes == 812 * 1024 * 1024
    assert reading.total_bytes == 4096 * 1024 * 1024
    assert reading.name == "NVIDIA GeForce GTX 1650"


@pytest.mark.parametrize("output", [None, "", "garbage line"])
def test_gpu_unavailable_is_never_invented(
    monkeypatch: pytest.MonkeyPatch, output: str | None
) -> None:
    monkeypatch.setattr(env, "_run", lambda args, **_: output)
    reading = env.gpu_reading()
    assert reading.status == "unavailable"
    assert reading.used_bytes is None


def test_run_missing_executable() -> None:
    assert env._run(["definitely-not-a-command-xyz", "--version"]) is None


def test_git_state(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    commit, _dirty = env.git_state(root)
    assert commit is None or len(commit) == 40
    assert env.git_state(tmp_path) == (None, None) or env.git_state(tmp_path)[0] is not None


def test_docker_image_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(env, "_run", lambda args, **_: None)
    info = env.docker_image("missing:tag")
    assert info == {"image": "missing:tag", "available": False, "server_version": None}


def test_docker_image_available(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = {"image": 'sha256:abc|["repo@sha256:def"]', "version": "27.0.0"}
    monkeypatch.setattr(env, "_run", lambda args, **_: answers[args[1]])
    info = env.docker_image("x")
    assert info["available"] is True
    assert info["image_id"] == "sha256:abc"
    assert info["server_version"] == "27.0.0"


def test_total_memory_and_capture(monkeypatch: pytest.MonkeyPatch) -> None:
    memory = env.total_memory_bytes()
    assert memory is None or memory > 0
    monkeypatch.setattr(env, "gpu_reading", lambda: env.GpuReading("unavailable"))
    snapshot = env.capture_environment(
        root=Path(__file__).resolve().parents[2],
        runner="local",
        image="img",
        ollama_url=None,
        patch_prompt_version="patch-v2",
    )
    assert snapshot["hardware"]["gpu"] == {
        "status": "unavailable",
        "used_bytes": None,
        "total_bytes": None,
        "name": None,
    }
    assert snapshot["docker"] is None
    assert set(snapshot["prompts"]) == {"analysis-v1", "patch-v2"}
    assert snapshot["context_budget"]["max_tokens"] > 0
    assert snapshot["packages"]["pydantic"]
    assert "not guaranteed" in snapshot["determinism_note"]
