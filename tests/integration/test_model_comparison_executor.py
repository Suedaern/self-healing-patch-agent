"""FAZ 7D-1 executor: model-blocks-v1 end to end, model switches at block boundaries, resume
without double execution, memory guard stop / recovery, model isolation stop, model analysis
(no real LLM)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app.benchmark.config import MODEL_BLOCK_PATTERN, ExperimentConfig
from app.benchmark.dataset import load_benchmark
from app.benchmark.executor import BenchmarkExecutor
from app.benchmark.model_isolation import MIB, MemorySnapshot
from app.benchmark.report import write_reports
from app.infrastructure.database.engine import Database
from app.infrastructure.database.repositories import (
    BenchmarkTrialRepository,
    ExperimentRunRepository,
    TrialExecutionRepository,
)
from app.llm.base import LLMRequest, LLMResponse
from app.llm.mock_provider import MockLLMProvider
from app.services.testing.fake_runner import FakeTestRunner
from tests.gitutil import requires_git

pytestmark = requires_git
ROOT = Path(__file__).resolve().parents[2]
CASES = ["syn-01-missing-colon", "nam-03-unbound-global", "att-04-list-push"]
GUARD = {"min_available_mib": 768, "recheck_seconds": 15, "rechecks": 2}


def _config(**overrides: Any) -> ExperimentConfig:
    data: dict[str, Any] = {
        "name": "mc",
        "benchmark": str(ROOT / "benchmark" / "v1"),
        "models": [
            {"key": "oracle-a", "provider": "oracle", "model": "reference"},
            {"key": "oracle-b", "provider": "oracle", "model": "reference"},
        ],
        "feedback": ["retry_no_feedback"],
        "repetitions": 3,
        "runner": "local",
        "cases": {"ids": CASES},
        "order": "model_blocks",
        "min_case_gap": 1,
        "model_isolation": True,
        "memory_guard": GUARD,
    }
    data.update(overrides)
    return ExperimentConfig.model_validate(data)


def _gpu() -> tuple[int | None, str]:
    return None, "unavailable"


def _plenty() -> MemorySnapshot:
    return MemorySnapshot(available_bytes=4000 * MIB, total_bytes=16000 * MIB)


def _read(directory: Path, run_id: str) -> tuple[list[Any], list[Any], dict[str, Any]]:
    db = Database(f"sqlite:///{(directory / 'experiment.db').as_posix()}")
    with db.session() as session:
        executions = TrialExecutionRepository(session).list_for_experiment(run_id)
        trials = BenchmarkTrialRepository(session).list_for_experiment(run_id)
        run = ExperimentRunRepository(session).get(run_id)
    db.dispose()
    assert run is not None
    return executions, trials, dict(run.environment or {})


def test_model_blocks_switch_at_boundaries_and_resume_once_each(tmp_path: Path) -> None:
    config = _config()

    def executor() -> BenchmarkExecutor:
        return BenchmarkExecutor(config, output_dir=tmp_path, gpu_probe=_gpu, memory_probe=_plenty)

    first = executor().run(experiment_run_id="m1", max_trials=7)
    assert first.executed_now == 7
    assert first.stop_reason is None
    resumed = executor().run(experiment_run_id="m1", resume=True)
    assert resumed.executed_now == 11
    assert resumed.status_counts == {"COMPLETED": 18}

    directory = tmp_path / "m1"
    planned = json.loads((directory / "schedule.json").read_bytes())
    assert planned["algorithm"] == "model-blocks-v1"
    assert planned["model_block_check"]["pattern_matches"] is True
    assert planned["model_block_check"]["repeated_case_order_within_model"] is False
    rows = planned["trials"]
    keys = ["oracle-a", "oracle-b"]
    for row in rows:  # every trial runs the model of its block
        assert row["model_key"] == keys[MODEL_BLOCK_PATTERN[row["block"]]]

    executions, trials, env = _read(directory, "m1")
    assert [e.trial_id for e in executions] == [r["trial_id"] for r in rows]  # actual = planned
    assert {t.executions for t in trials} == {1}  # nothing executed twice
    assert [e.session for e in executions] == [1] * 7 + [2] * 11
    # switches: session start (0), block 1 (3); block 2 is the same model (no switch);
    # resume = new session at position 7 (block 2), then blocks 3 (9) and 5 (15)
    switches = env["model_switches"]
    assert [(s["session"], s["position"], s["model_key"]) for s in switches] == [
        (1, 0, "oracle-a"),
        (1, 3, "oracle-b"),
        (2, 7, "oracle-b"),
        (2, 9, "oracle-a"),
        (2, 15, "oracle-b"),
    ]
    assert {s["isolation"] for s in switches} == {"not_applicable"}  # oracle: no Ollama

    write_reports(directory, "m1", load_benchmark(ROOT / "benchmark" / "v1"))
    analysis = json.loads((directory / "model_analysis.json").read_bytes())
    assert analysis["analysis_version"] == "model-analysis-v1"
    assert analysis["models"] == keys
    assert analysis["primary"]["contrast"] == "oracle-b - oracle-a"
    assert analysis["primary"]["shared_units"] == 9
    assert analysis["primary"]["success"]["difference"] == 0.0
    assert analysis["summary"]["oracle-a"]["trials"] == 9
    assert len(analysis["model_switches"]) == 5
    assert analysis["not_executed"] == []


def test_memory_guard_stops_before_a_trial_and_the_run_resumes(tmp_path: Path) -> None:
    config = _config()
    slept: list[float] = []
    low = MemorySnapshot(available_bytes=500 * MIB, total_bytes=16000 * MIB)
    stopped = BenchmarkExecutor(
        config, output_dir=tmp_path, gpu_probe=_gpu, memory_probe=lambda: low, sleep=slept.append
    ).run(experiment_run_id="g1")
    assert stopped.stop_reason == "memory_guard"
    assert stopped.executed_now == 0
    assert slept == [15, 15]  # pre-registered re-reads, never adapted
    executions, trials, env = _read(tmp_path / "g1", "g1")
    assert executions == []
    assert {t.status.value for t in trials} == {"PENDING"}
    (stop,) = env["memory_guard_stops"]
    assert stop["position"] == 0
    assert stop["check"]["readings_mib"] == [500, 500, 500]
    assert stop["check"]["reason"] == "below_threshold"

    resumed = BenchmarkExecutor(
        config, output_dir=tmp_path, gpu_probe=_gpu, memory_probe=_plenty
    ).run(experiment_run_id="g1", resume=True)
    assert resumed.stop_reason is None
    assert resumed.status_counts == {"COMPLETED": 18}


def test_memory_guard_waits_for_recovery_without_stopping(tmp_path: Path) -> None:
    readings = iter([500, 900] + [4000] * 100)

    def probe() -> MemorySnapshot:
        return MemorySnapshot(available_bytes=next(readings) * MIB, total_bytes=16000 * MIB)

    slept: list[float] = []
    summary = BenchmarkExecutor(
        _config(cases={"ids": CASES}),
        output_dir=tmp_path,
        gpu_probe=_gpu,
        memory_probe=probe,
        sleep=slept.append,
    ).run(experiment_run_id="g2", max_trials=2)
    assert summary.stop_reason is None
    assert summary.executed_now == 2
    assert slept == [15]


# ------------------------------------------------------------------ ollama-like isolation
class FakeOllama:
    """Loaded-model state shared by the fake manager and the fake provider."""

    def __init__(self) -> None:
        self.installed = {"fake:3b": "3" * 64, "fake:7b": "7" * 64}
        self.state: list[str] = []
        self.intruder: str | None = None

    # ModelManager
    def loaded(self) -> list[dict[str, Any]]:
        names = self.state + ([self.intruder] if self.intruder else [])
        return [
            {
                "name": n,
                "model": n,
                "digest": self.installed.get(n, "0" * 64),
                "size": 1,
                "size_vram": 1,
            }
            for n in names
        ]

    def installed_digest(self, model: str) -> str | None:
        return self.installed.get(model)

    def unload(self, model: str) -> dict[str, Any]:
        if model in self.state:
            self.state.remove(model)
        return {"unloaded": True, "ms": 1}

    def provider(self, model: str) -> MockLLMProvider:
        owner = self

        class _Provider(MockLLMProvider):
            def generate(self, request: LLMRequest) -> LLMResponse:
                if model not in owner.state:
                    owner.state.append(model)  # Ollama loads on demand
                return super().generate(request)

        return _Provider(lambda _r: "{}", model=model)


def _ollama_config(**overrides: Any) -> ExperimentConfig:
    data: dict[str, Any] = {
        "models": [
            {"key": "small", "provider": "ollama", "model": "fake:3b", "digest": "3" * 64},
            {"key": "large", "provider": "ollama", "model": "fake:7b", "digest": "7" * 64},
        ],
        "runner": "docker",
        "cases": {"ids": CASES},
        "warmup": True,
    }
    data.update(overrides)
    return _config(**data)


def _ollama_executor(
    tmp_path: Path, fake: FakeOllama, config: ExperimentConfig
) -> BenchmarkExecutor:
    return BenchmarkExecutor(
        config,
        output_dir=tmp_path,
        provider_factory=lambda spec, seed: lambda: fake.provider(spec.model),
        installed_models=lambda: dict(fake.installed),
        runner_factory=lambda: FakeTestRunner([]),
        resource_probe=lambda spec: (None, None),
        gpu_probe=_gpu,
        model_manager=fake,
        memory_probe=_plenty,
    )


def test_isolation_unloads_verifies_and_checks_before_every_trial(tmp_path: Path) -> None:
    fake = FakeOllama()
    fake.state = ["fake:7b"]  # left over from an earlier session
    summary = _ollama_executor(tmp_path, fake, _ollama_config()).run(
        experiment_run_id="o1", max_trials=5
    )
    assert summary.stop_reason is None
    assert summary.executed_now == 5
    _executions, trials, env = _read(tmp_path / "o1", "o1")
    switches = env["model_switches"]
    assert [(s["position"], s["model_key"], s["isolation"]) for s in switches] == [
        (0, "small", "verified"),
        (3, "large", "verified"),
    ]
    assert switches[0]["unloaded_before"][0]["model"] == "fake:7b"
    assert switches[1]["unloaded_before"][0]["model"] == "fake:3b"
    assert switches[1]["installed_digest"] == "7" * 64
    assert [w["status"] for w in env["warmup"]["small"]] == ["ok"]
    done = [t for t in trials if t.status.value != "PENDING"]
    for trial in done:
        pre = (trial.llm_metrics or {})["pre_trial"]
        assert pre["model_check"]["model_loaded"] is True
        assert pre["memory_guard"]["ok"] is True


def test_isolation_stops_before_a_trial_when_another_model_is_loaded(tmp_path: Path) -> None:
    fake = FakeOllama()
    config = _ollama_config()
    executor = _ollama_executor(tmp_path, fake, config)
    original = fake.provider

    def provider_with_intruder(model: str) -> MockLLMProvider:
        fake.intruder = "fake:7b" if model == "fake:3b" else None  # someone loads the other model
        return original(model)

    fake.provider = provider_with_intruder  # type: ignore[method-assign]
    summary = executor.run(experiment_run_id="o2")
    assert summary.stop_reason == "model_isolation"
    executions, trials, env = _read(tmp_path / "o2", "o2")
    (failure,) = env["model_isolation_failures"]
    assert "other model" in failure["error"] or "expected only" in failure["error"]
    assert executions == []  # no trial was started with the wrong set of models
    assert {t.status.value for t in trials} == {"PENDING"}


def test_cli_returns_3_when_the_memory_guard_stops(tmp_path: Path) -> None:
    from scripts.run_benchmark import main

    config = _config(memory_guard={"min_available_mib": 1_048_576, "rechecks": 0})
    path = tmp_path / "c.json"
    path.write_text(json.dumps(config.model_dump(mode="json")), encoding="utf-8")
    code = main(
        ["--config", str(path), "--output-dir", str(tmp_path / "out"), "--experiment-run-id", "c1"]
    )
    assert code == 3


@pytest.mark.parametrize("bad", ["0" * 64])
def test_wrong_expected_digest_never_starts_a_trial(tmp_path: Path, bad: str) -> None:
    fake = FakeOllama()
    config = _ollama_config(
        models=[
            {"key": "small", "provider": "ollama", "model": "fake:3b", "digest": bad},
            {"key": "large", "provider": "ollama", "model": "fake:7b", "digest": "7" * 64},
        ]
    )
    summary = _ollama_executor(tmp_path, fake, config).run(experiment_run_id="o3")
    assert summary.stop_reason == "model_isolation"
    assert fake.state == []  # the mismatching model was never loaded
