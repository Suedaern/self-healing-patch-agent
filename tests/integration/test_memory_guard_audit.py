"""FAZ 8C-2C memory-guard audit: deterministic characterisation tests with fake memory readings
(no real LLM, no system change).

They pin down the behaviour observed in the pilot (experiments/archive/shpa-v2-pilot-1):

1. the guard decides only BEFORE a trial; nothing is measured or enforced while a trial runs,
   so a dip during the trial cannot stop it;
2. the guard's reading is taken before the model switch; the readings ``switch_model`` takes
   after unloading / loading are recorded but never enforced;
3. a guard stop leaves the trial PENDING and ``--resume`` executes every trial exactly once.
"""

from __future__ import annotations

import inspect
from pathlib import Path
from typing import Any

from app.benchmark.executor import BenchmarkExecutor
from app.benchmark.model_isolation import MIB, MemorySnapshot
from app.llm.base import LLMRequest, LLMResponse
from app.llm.mock_provider import MockLLMProvider
from app.services.testing.fake_runner import FakeTestRunner
from tests.gitutil import requires_git
from tests.integration.test_model_comparison_executor import (
    FakeOllama,
    _gpu,
    _ollama_config,
    _read,
)

pytestmark = requires_git


def _caller() -> str:
    names = [frame.function for frame in inspect.stack()[2:12]]
    if "switch_model" in names:
        return "switch_model"
    if "check_memory" in names:
        return "guard"
    return "other:" + names[0]


class Recorder:
    """Shared event log: memory readings (with their caller) and model calls, in order."""

    def __init__(self, guard_mib: int = 4000, during_trial_mib: int = 200) -> None:
        self.events: list[tuple[str, Any]] = []
        self.guard_mib = guard_mib
        self.during_trial_mib = during_trial_mib

    def probe(self) -> MemorySnapshot:
        caller = _caller()
        value = self.guard_mib if caller == "guard" else self.during_trial_mib
        self.events.append(("memory:" + caller, value))
        return MemorySnapshot(available_bytes=value * MIB, total_bytes=16000 * MIB)


def _executor(tmp_path: Path, fake: FakeOllama, recorder: Recorder) -> BenchmarkExecutor:
    def provider(model: str) -> MockLLMProvider:
        owner = fake

        class _Provider(MockLLMProvider):
            def generate(self, request: LLMRequest) -> LLMResponse:
                if model not in owner.state:
                    owner.state.append(model)
                recorder.events.append(("llm", model))
                return super().generate(request)

        return _Provider(lambda _r: "{}", model=model)

    return BenchmarkExecutor(
        _ollama_config(),
        output_dir=tmp_path,
        provider_factory=lambda spec, seed: lambda: provider(spec.model),
        installed_models=lambda: dict(fake.installed),
        runner_factory=lambda: FakeTestRunner([]),
        resource_probe=lambda spec: (None, None),
        gpu_probe=_gpu,
        model_manager=fake,
        memory_probe=recorder.probe,
        sleep=lambda _s: None,
    )


def test_guard_reads_only_before_each_trial_and_a_low_reading_inside_does_not_stop(
    tmp_path: Path,
) -> None:
    recorder = Recorder(guard_mib=4000, during_trial_mib=200)  # 200 MiB << 768 MiB threshold
    summary = _executor(tmp_path, FakeOllama(), recorder).run(experiment_run_id="m1", max_trials=6)
    assert summary.stop_reason is None
    assert summary.executed_now == 6
    guard_reads = [e for e in recorder.events if e[0] == "memory:guard"]
    assert len(guard_reads) == 6  # exactly one guard reading per trial, none during a trial
    # every reading below the threshold came from the model switch, never from the guard
    low = {e[0] for e in recorder.events if e[0].startswith("memory:") and e[1] < 768}
    assert low == {"memory:switch_model"}


def test_guard_reading_precedes_the_model_switch_and_its_readings_are_not_enforced(
    tmp_path: Path,
) -> None:
    recorder = Recorder(guard_mib=4000, during_trial_mib=200)
    _executor(tmp_path, FakeOllama(), recorder).run(experiment_run_id="m2", max_trials=4)
    kinds = [e[0] for e in recorder.events]
    first_switch = kinds.index("memory:switch_model")
    assert kinds[first_switch - 1] == "memory:guard"  # guard first, then unload/load
    _executions, _trials, env = _read(tmp_path / "m2", "m2")
    switches = env["model_switches"]
    assert [s["position"] for s in switches] == [0, 3]
    for switch in switches:  # recorded below the threshold ...
        assert switch["memory_after_load"]["available_mib"] == 200
    assert "memory_guard_stops" not in env  # ... but never enforced


def test_guard_stop_keeps_the_trial_pending_and_resume_runs_each_trial_once(
    tmp_path: Path,
) -> None:
    fake = FakeOllama()
    low = Recorder(guard_mib=500, during_trial_mib=500)
    stopped = _executor(tmp_path, fake, low).run(experiment_run_id="m3")
    assert stopped.stop_reason == "memory_guard"
    assert stopped.executed_now == 0
    assert not any(e[0] == "llm" for e in low.events)  # no model call before the stop
    fine = Recorder(guard_mib=4000, during_trial_mib=4000)
    resumed = _executor(tmp_path, fake, fine).run(experiment_run_id="m3", resume=True)
    assert resumed.stop_reason is None
    executions, trials, env = _read(tmp_path / "m3", "m3")
    assert {t.executions for t in trials} == {1}
    assert len(executions) == len(trials)
    (stop,) = env["memory_guard_stops"]
    assert stop["check"]["readings_mib"] == [500, 500, 500]  # 1 reading + 2 pre-registered re-reads
