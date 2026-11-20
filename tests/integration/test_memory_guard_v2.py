"""FAZ 8C-2D-1 P0-3: memory-guard-v2 with fake memory readings (no real LLM, no Docker).

Scenarios: low memory after a model load, a drop before an LLM call, a drop before / during a
test run (cancellation), a crash, recovered dips, and resume with exactly-once execution.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from app.benchmark.config import ExperimentConfig, MemoryGuard
from app.benchmark.executor import BenchmarkExecutor
from app.benchmark.memory_guard import GatedTestRunner, MemoryPressureAbort, TrialMemoryMonitor
from app.benchmark.model_isolation import MIB, MemorySnapshot
from app.domain.testing import TestRunResult, TestRunStatus
from app.llm.base import LLMRequest, LLMResponse
from app.llm.mock_provider import MockLLMProvider
from app.services.testing.fake_runner import FakeTestRunner
from tests.gitutil import requires_git
from tests.integration.test_model_comparison_executor import (
    FakeOllama,
    _config,
    _gpu,
    _ollama_config,
    _read,
)

pytestmark = requires_git
V2 = {"min_available_mib": 768, "recheck_seconds": 15, "rechecks": 2,
      "version": "memory-guard-v2", "monitor_seconds": 60}  # fmt: skip


def _kind() -> str:
    names = [frame.function for frame in inspect.stack()[2:14]]
    for name, kind in (("sample", "sample"), ("gate", "gate"), ("switch_model", "switch")):
        if name in names:
            return kind
    return "guard" if "check_memory" in names else "other"


class Memory:
    """Scripted readings per kind of reader: ``guard`` (pre-trial / after load), ``gate``
    (before an LLM call or test run), ``sample`` (monitor), ``switch`` (recorded only)."""

    def __init__(self, **scripts: Callable[[], int]) -> None:
        self.scripts = scripts
        self.log: list[tuple[str, int]] = []

    def probe(self) -> MemorySnapshot:
        kind = _kind()
        value = self.scripts.get(kind, lambda: 4000)()
        self.log.append((kind, value))
        return MemorySnapshot(available_bytes=value * MIB, total_bytes=16000 * MIB)


def _seq(values: list[int], then: int = 4000) -> Callable[[], int]:
    it: Iterator[int] = iter(values)
    return lambda: next(it, then)


def _ollama_executor(
    tmp_path: Path, fake: FakeOllama, memory: Memory, config: ExperimentConfig | None = None
) -> BenchmarkExecutor:
    return BenchmarkExecutor(
        config or _ollama_config(memory_guard=V2),
        output_dir=tmp_path,
        provider_factory=lambda spec, seed: lambda: fake.provider(spec.model),
        installed_models=lambda: dict(fake.installed),
        runner_factory=lambda: FakeTestRunner([]),
        resource_probe=lambda spec: (None, None),
        gpu_probe=_gpu,
        model_manager=fake,
        memory_probe=memory.probe,
        sleep=lambda _s: None,
    )


def test_v1_guard_fields_keep_the_hash_and_v2_is_versioned() -> None:
    v1 = _config()
    explicit = _config(memory_guard={**v1.model_dump()["memory_guard"],
                                     "version": "memory-guard-v1"})  # fmt: skip
    assert v1.sha256() == explicit.sha256()
    v2 = _ollama_config(memory_guard=V2)
    assert v2.system_version()["memory_guard"] == "memory-guard-v2"
    assert "memory_guard" not in v1.system_version()


def test_low_memory_after_the_model_load_stops_before_the_trial(tmp_path: Path) -> None:
    memory = Memory(guard=_seq([4000, 500, 500, 500]))  # pre-trial ok, after-load low (+2 re-reads)
    summary = _ollama_executor(tmp_path, FakeOllama(), memory).run(experiment_run_id="m1")
    assert summary.stop_reason == "memory_guard"
    assert summary.executed_now == 0
    executions, trials, env = _read(tmp_path / "m1", "m1")
    assert executions == []
    assert {t.status.value for t in trials} == {"PENDING"}
    (stop,) = env["memory_guard_stops"]
    assert stop["phase"] == "after_model_load"
    assert stop["check"]["readings_mib"] == [500, 500, 500]


def test_drop_before_an_llm_call_aborts_the_trial_and_resume_runs_it_once(tmp_path: Path) -> None:
    fake = FakeOllama()
    memory = Memory(gate=_seq([4000, 500, 500, 500]))  # 1st call ok, 2nd call refused
    summary = _ollama_executor(tmp_path, fake, memory).run(experiment_run_id="m2")
    assert summary.stop_reason == "memory_guard"
    executions, trials, env = _read(tmp_path / "m2", "m2")
    assert [e.status for e in executions] == ["ABORTED_MEMORY"]
    aborted = next(t for t in trials if t.id == executions[0].trial_id)
    assert aborted.status.value == "PENDING"  # never recorded as a result
    assert aborted.outcome is None
    (abort,) = env["memory_guard_aborts"]
    assert abort["phase"] == "llm_call"
    assert abort["check"]["readings_mib"] == [500, 500, 500]
    assert abort["llm_calls_before_abort"]["calls"] == 1
    assert abort["memory_monitor"]["gates"][-1]["ok"] is False

    resumed = _ollama_executor(tmp_path, fake, Memory()).run(experiment_run_id="m2", resume=True)
    assert resumed.stop_reason is None
    executions, trials, _env = _read(tmp_path / "m2", "m2")
    assert {t.status.value for t in trials} == {"COMPLETED"}
    statuses: dict[str, list[str]] = {}
    for e in executions:
        statuses.setdefault(e.trial_id, []).append(e.status)
    assert statuses[aborted.id] == ["ABORTED_MEMORY", "COMPLETED"]
    assert all(v == ["COMPLETED"] for k, v in statuses.items() if k != aborted.id)
    completed = [e for e in executions if e.status == "COMPLETED"]
    assert len(completed) == len(trials)  # every trial has exactly one result


def test_recovered_dip_is_recorded_not_hidden(tmp_path: Path) -> None:
    memory = Memory(sample=_seq([500]))  # the monitor sees one low reading; gates are fine
    summary = _ollama_executor(tmp_path, FakeOllama(), memory).run(
        experiment_run_id="m3", max_trials=1
    )
    assert summary.stop_reason is None
    assert summary.executed_now == 1
    _executions, trials, _env = _read(tmp_path / "m3", "m3")
    done = next(t for t in trials if t.status.value == "COMPLETED")
    monitor = (done.llm_metrics or {})["memory_monitor"]
    assert monitor["pressure_during_trial"] is True
    assert monitor["min_available_mib"] == 500
    assert monitor["episodes"][0]["samples"] == 1
    assert monitor["version"] == "memory-guard-v2"
    assert monitor["monitor_seconds"] == 60


def test_drop_before_a_test_run_aborts(tmp_path: Path) -> None:
    config = _config(memory_guard=V2)
    memory = Memory(gate=lambda: 500)
    executor = BenchmarkExecutor(
        config,
        output_dir=tmp_path,
        gpu_probe=_gpu,
        runner_factory=lambda: FakeTestRunner([]),
        memory_probe=memory.probe,
        sleep=lambda _s: None,
    )
    summary = executor.run(experiment_run_id="m4")
    assert summary.stop_reason == "memory_guard"
    executions, _trials, env = _read(tmp_path / "m4", "m4")
    assert [e.status for e in executions] == ["ABORTED_MEMORY"]
    assert env["memory_guard_aborts"][0]["phase"].startswith("test_run:")


def test_crash_leaves_the_trial_running_and_resume_executes_it_once(tmp_path: Path) -> None:
    fake = FakeOllama()
    original = fake.provider

    class Crash(MockLLMProvider):
        def generate(self, request: LLMRequest) -> LLMResponse:
            if "Return exactly this JSON" in request.messages[-1].content:
                return original(self.model).generate(request)  # warm-up passes
            raise SystemExit("process killed")  # the trial's first call: the process dies

    fake.provider = lambda model: Crash(lambda _r: "{}", model=model)  # type: ignore[method-assign]
    with pytest.raises(SystemExit):
        _ollama_executor(tmp_path, fake, Memory()).run(experiment_run_id="m5")
    executions, trials, _env = _read(tmp_path / "m5", "m5")
    assert [e.status for e in executions] == ["RUNNING"]
    assert sum(t.status.value == "RUNNING" for t in trials) == 1
    fake.provider = original  # type: ignore[method-assign]
    resumed = _ollama_executor(tmp_path, fake, Memory()).run(experiment_run_id="m5", resume=True)
    assert resumed.stop_reason is None
    executions, trials, _env = _read(tmp_path / "m5", "m5")
    assert {t.status.value for t in trials} == {"COMPLETED"}
    assert sum(e.status == "COMPLETED" for e in executions) == len(trials)


# ------------------------------------------------------------------ unit level
class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_monitor_records_gaps_episodes_and_unmeasurable_samples() -> None:
    clock = Clock()
    readings = iter([4000, 600, 700, None, 4000])

    def probe() -> MemorySnapshot | None:
        value = next(readings)
        return None if value is None else MemorySnapshot(value * MIB, 16000 * MIB)

    monitor = TrialMemoryMonitor(MemoryGuard(min_available_mib=768), probe, clock=clock)
    for t in (0.0, 2.0, 4.0, 9.0, 11.0):
        clock.now = t
        monitor.sample()
    summary = monitor.summary()
    assert summary["samples"] == 5
    assert summary["max_gap_s"] == 5.0
    assert summary["min_available_mib"] == 600
    assert summary["unmeasurable_samples"] == 1
    assert summary["below_threshold_samples"] == 3  # unmeasurable counts as unsafe
    assert summary["episodes"] == [
        {"start_s": 2.0, "end_s": 9.0, "samples": 3, "min_available_mib": 600}
    ]


def test_sustained_pressure_cancels_a_running_test_and_aborts() -> None:
    clock = Clock()
    level = {"mib": 4000}
    guard = MemoryGuard(min_available_mib=768, rechecks=0, cancel_after_seconds=10)
    monitor = TrialMemoryMonitor(
        guard, lambda: MemorySnapshot(level["mib"] * MIB, 16000 * MIB), clock=clock
    )

    class Polling:
        name = "polling"
        polls = 0

        def run(self, archive: bytes, *, ref: str, label: str, cancel_check: Any = None
                ) -> TestRunResult:  # fmt: skip
            while True:  # like the Docker runner's poll loop
                self.polls += 1
                clock.now += 2
                if self.polls == 2:
                    level["mib"] = 500
                monitor.sample()
                if cancel_check():
                    return TestRunResult(status=TestRunStatus.CANCELLED, source_ref=ref)

    inner = Polling()
    with pytest.raises(MemoryPressureAbort) as exc:
        GatedTestRunner(inner, monitor).run(b"", ref="r", label="patched")
    assert exc.value.phase == "test_run_cancelled:patched"
    assert exc.value.check["test_status"] == "CANCELLED"
    assert monitor.cancelled_by_guard is True
    assert inner.polls == 7  # cancelled once 10 s of continuous pressure had passed


def test_abort_is_not_an_exception_the_pipeline_could_swallow() -> None:
    assert not issubclass(MemoryPressureAbort, Exception)

    def pipeline_step() -> None:
        try:
            raise MemoryPressureAbort("llm_call", {"ok": False})
        except Exception:  # what the repair pipeline does with ordinary errors
            pytest.fail("swallowed")

    with pytest.raises(MemoryPressureAbort) as exc:
        pipeline_step()
    assert exc.value.phase == "llm_call"
