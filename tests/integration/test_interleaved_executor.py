"""FAZ 7C-1.5 executor: interleaved order end to end, resume without double execution, frozen
plan check, model reset before each trial and the session-wide call sequence (no real LLM)."""

from __future__ import annotations

import csv
import itertools
import json
from pathlib import Path
from typing import Any

import pytest

from app.benchmark.config import ExperimentConfig
from app.benchmark.dataset import load_benchmark
from app.benchmark.executor import BenchmarkExecutor, ExperimentConfigMismatchError
from app.benchmark.llm_recording import WARMUP_PROMPT
from app.benchmark.report import write_reports
from app.infrastructure.database.engine import Database
from app.infrastructure.database.repositories import (
    BenchmarkTrialRepository,
    TrialExecutionRepository,
)
from app.llm.base import LLMRequest, LLMResponse, LLMTimeoutError
from app.llm.mock_provider import MockLLMProvider
from app.services.testing.fake_runner import FakeTestRunner
from tests.gitutil import requires_git

pytestmark = requires_git
ROOT = Path(__file__).resolve().parents[2]
CASES = ["syn-01-missing-colon", "nam-03-unbound-global"]


def _config(**overrides: Any) -> ExperimentConfig:
    data: dict[str, Any] = {
        "name": "inter",
        "benchmark": str(ROOT / "benchmark" / "v1"),
        "models": [{"key": "oracle", "provider": "oracle", "model": "reference"}],
        "feedback": ["single", "retry_no_feedback", "retry_with_feedback"],
        "repetitions": 2,
        "runner": "local",
        "cases": {"ids": CASES},
        "order": "interleaved",
        "min_case_gap": 1,  # two cases: strict alternation
    }
    data.update(overrides)
    return ExperimentConfig.model_validate(data)


def _gpu() -> tuple[int | None, str]:
    return None, "unavailable"


def test_interleaved_run_resumes_without_double_execution(tmp_path: Path) -> None:
    config = _config()
    first = BenchmarkExecutor(config, output_dir=tmp_path, gpu_probe=_gpu).run(
        experiment_run_id="i1", max_trials=5
    )
    assert first.executed_now == 5
    resumed = BenchmarkExecutor(config, output_dir=tmp_path, gpu_probe=_gpu).run(
        experiment_run_id="i1", resume=True
    )
    assert resumed.executed_now == 7
    assert resumed.status_counts == {"COMPLETED": 12}

    directory = tmp_path / "i1"
    planned = json.loads((directory / "schedule.json").read_bytes())
    assert planned["algorithm"] == "interleaved-v1"
    assert planned["min_case_gap"] == 1
    assert planned["plan_check"]["unique_combinations"] == 12
    assert planned["plan_check"]["adjacent_same_case"] == 0
    order = [r["trial_id"] for r in planned["trials"]]
    cases = [r["case_id"] for r in planned["trials"]]
    assert all(a != b for a, b in itertools.pairwise(cases))

    db = Database(f"sqlite:///{(directory / 'experiment.db').as_posix()}")
    with db.session() as session:
        executions = TrialExecutionRepository(session).list_for_experiment("i1")
        trials = BenchmarkTrialRepository(session).list_for_experiment("i1")
    db.dispose()
    assert [e.trial_id for e in executions] == order  # actual = planned, each exactly once
    assert len({e.trial_id for e in executions}) == 12
    assert {t.executions for t in trials} == {1}
    assert [e.session for e in executions] == [1] * 5 + [2] * 7

    write_reports(directory, "i1", load_benchmark(ROOT / "benchmark" / "v1"))
    with (directory / "trials.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert {r["first_attempt_code"] for r in rows} == {"verified"}
    analysis = json.loads((directory / "strategy_analysis.json").read_bytes())
    assert analysis["first_attempt_consistency"]["units_with_all_strategies"] == 4
    assert analysis["repetition_variation"]["single"]["cases_with_repetitions"] == 2


def test_frozen_plan_mismatch_is_refused_before_writing(tmp_path: Path) -> None:
    with pytest.raises(ExperimentConfigMismatchError, match="frozen plan"):
        BenchmarkExecutor(_config(), output_dir=tmp_path).run(
            experiment_run_id="i2", expected_schedule_sha256="0" * 64
        )
    assert not (tmp_path / "i2").exists()


class _Timeout(MockLLMProvider):
    """Answers the warm-up, times out on every real request (fast, no pipeline beyond)."""

    def __init__(self) -> None:
        super().__init__(lambda _r: "{}", model="fake")

    def generate(self, request: LLMRequest) -> LLMResponse:
        if request.messages[-1].content == WARMUP_PROMPT:
            return super().generate(request)
        raise LLMTimeoutError("slow")


def _fake_ollama(tmp_path: Path, **overrides: Any) -> tuple[Path, list[str]]:
    resets: list[str] = []
    config = _config(
        models=[{"key": "fake", "provider": "ollama", "model": "fake:1b"}],
        runner="docker",
        feedback=["single", "retry_no_feedback"],
        cases={"ids": [CASES[0]]},
        repetitions=1,
        order="blocked",
        warmup=True,
        **overrides,
    )

    def reset(spec: Any) -> dict[str, Any]:
        resets.append(spec.model)
        return {"unloaded": True, "ms": 1}

    BenchmarkExecutor(
        config,
        output_dir=tmp_path,
        provider_factory=lambda spec, seed: _Timeout,
        installed_models=lambda: {"fake:1b": "sha256:fake"},
        runner_factory=lambda: FakeTestRunner([]),
        resource_probe=lambda spec: (None, None),
        gpu_probe=_gpu,
        model_reset=reset,
    ).run(experiment_run_id="f")
    return tmp_path / "f", resets


def _calls(directory: Path) -> list[list[dict[str, Any]]]:
    db = Database(f"sqlite:///{(directory / 'experiment.db').as_posix()}")
    with db.session() as session:
        trials = BenchmarkTrialRepository(session).list_for_experiment("f")
    db.dispose()
    ordered = sorted(trials, key=lambda t: t.planned_position or 0)
    return [list((t.llm_metrics or {}).get("per_call") or []) for t in ordered]


def test_consecutive_identical_prompts_are_flagged(tmp_path: Path) -> None:
    directory, resets = _fake_ollama(tmp_path)
    assert resets == []  # llm_reset defaults to none
    first, second = _calls(directory)
    # same case, two strategies back to back: identical analysis request
    assert first[0]["input_sha256"] == second[0]["input_sha256"]
    assert first[0]["global_sequence"] < second[0]["global_sequence"]
    assert second[0]["same_input_as_previous_call"] is True


def test_reset_before_each_trial_breaks_the_sequence(tmp_path: Path) -> None:
    directory, resets = _fake_ollama(tmp_path, llm_reset="unload_before_trial")
    assert resets == ["fake:1b", "fake:1b"]
    _first, second = _calls(directory)
    assert second[0]["same_input_as_previous_call"] is False
    db = Database(f"sqlite:///{(directory / 'experiment.db').as_posix()}")
    with db.session() as session:
        trials = BenchmarkTrialRepository(session).list_for_experiment("f")
    db.dispose()
    assert all((t.llm_metrics or {})["reset"] == {"unloaded": True, "ms": 1} for t in trials)


def test_cli_freezes_and_enforces_the_plan(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from scripts.run_benchmark import main

    config = tmp_path / "c.json"
    config.write_text(json.dumps(_config().model_dump(mode="json")), encoding="utf-8")
    plan_dir = tmp_path / "plan"
    assert (
        main(
            [
                "--config",
                str(config),
                "--dry-run",
                "--experiment-run-id",
                "p1",
                "--write-plan",
                str(plan_dir),
            ]
        )
        == 0
    )
    frozen = json.loads((plan_dir / "plan.json").read_bytes())
    assert frozen["experiment_run_id"] == "p1"
    assert frozen["order_algorithm"] == "interleaved-v1"
    assert frozen["analysis_version"] == "strategy-analysis-v2"
    assert frozen["plan_check"]["unique_combinations"] == 12
    rows = json.loads((plan_dir / "schedule.json").read_bytes())
    assert len(rows) == 12
    capsys.readouterr()
    out = tmp_path / "out"
    assert (
        main(
            [
                "--config",
                str(config),
                "--output-dir",
                str(out),
                "--experiment-run-id",
                "p1",
                "--expect-schedule-sha256",
                "f" * 64,
            ]
        )
        == 2
    )
    assert not (out / "p1").exists()
    with pytest.raises(FileExistsError):  # a frozen plan is never overwritten
        main(
            [
                "--config",
                str(config),
                "--dry-run",
                "--experiment-run-id",
                "p1",
                "--write-plan",
                str(plan_dir),
            ]
        )
