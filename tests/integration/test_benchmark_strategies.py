"""FAZ 7C-0 executor: three strategies, counterbalanced order, planned vs actual order archive,
execution sessions across a resume, diagnostics export and the strategy analysis report.

Oracle provider + trusted local runner (no LLM, no Docker)."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from app.benchmark.config import ExperimentConfig, expand
from app.benchmark.dataset import load_benchmark
from app.benchmark.executor import BenchmarkExecutor
from app.benchmark.report import write_reports
from app.infrastructure.database.engine import Database
from app.infrastructure.database.repositories import (
    BenchmarkTrialRepository,
    TrialExecutionRepository,
)
from tests.gitutil import requires_git

pytestmark = requires_git
ROOT = Path(__file__).resolve().parents[2]
CASES = ["syn-01-missing-colon", "nam-03-unbound-global"]


def _config(**overrides: Any) -> ExperimentConfig:
    data: dict[str, Any] = {
        "name": "strategies",
        "benchmark": str(ROOT / "benchmark" / "v1"),
        "models": [{"key": "oracle", "provider": "oracle", "model": "reference"}],
        "feedback": ["single", "retry_no_feedback", "retry_with_feedback"],
        "runner": "local",
        "cases": {"ids": CASES},
        "order": "counterbalanced",
        "connection_probe": True,  # no Ollama model in the matrix: never called
    }
    data.update(overrides)
    return ExperimentConfig.model_validate(data)


def test_counterbalanced_run_archives_planned_and_actual_order(tmp_path: Path) -> None:
    config = _config()
    probes: list[str] = []

    def probe(url: str) -> dict[str, Any]:
        probes.append(url)
        return {}

    def executor() -> BenchmarkExecutor:
        return BenchmarkExecutor(
            config,
            output_dir=tmp_path,
            gpu_probe=lambda: (None, "unavailable"),
            connection_probe=probe,
        )

    first = executor().run(experiment_run_id="s1", max_trials=4)
    assert first.interrupted
    assert first.executed_now == 4
    resumed = executor().run(experiment_run_id="s1", resume=True)
    assert resumed.status_counts == {"COMPLETED": 6}
    assert probes == []  # oracle-only matrix: no LLM endpoint to probe

    directory = tmp_path / "s1"
    planned = json.loads((directory / "schedule.json").read_bytes())
    assert planned["order"] == "counterbalanced"
    assert planned["algorithm"] == "counterbalanced-v1"
    expected = [t.trial_id for t in expand(config, _cases(), "s1")]
    assert [t["trial_id"] for t in planned["trials"]] == expected

    db = Database(f"sqlite:///{(directory / 'experiment.db').as_posix()}")
    with db.session() as session:
        executions = TrialExecutionRepository(session).list_for_experiment("s1")
        trials = {t.id: t for t in BenchmarkTrialRepository(session).list_for_experiment("s1")}
    db.dispose()
    assert [e.sequence for e in executions] == list(range(1, 7))
    assert [e.trial_id for e in executions] == expected  # actual order = planned order
    assert [e.session for e in executions] == [1, 1, 1, 1, 2, 2]
    assert all(e.status == "COMPLETED" and e.finished_at and e.run_id for e in executions)
    assert {trials[e.trial_id].planned_position for e in executions} == set(range(6))
    assert {t.max_attempts for t in trials.values() if t.feedback == "single"} == {1}
    assert {t.max_attempts for t in trials.values() if t.feedback != "single"} == {3}

    write_reports(directory, "s1", load_benchmark(ROOT / "benchmark" / "v1"))
    with (directory / "executions.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [r["trial_id"] for r in rows] == expected
    analysis = json.loads((directory / "strategy_analysis.json").read_bytes())
    assert analysis["strategies"] == ["single", "retry_no_feedback", "retry_with_feedback"]
    assert analysis["single_repetition_warning"] is True
    assert len(analysis["primary"]) == 2
    assert analysis["order_effects"]["available"]
    diagnostics = [
        json.loads(line)
        for line in (directory / "patch_diagnostics.jsonl").read_text("utf-8").splitlines()
    ]
    assert len(diagnostics) == 6  # oracle: one verified attempt per trial
    assert {d["diagnostics_version"] for d in diagnostics} == {"patch-diag-v1"}
    with (directory / "trials.csv").open(encoding="utf-8", newline="") as handle:
        trial_rows = list(csv.DictReader(handle))
    assert {r["outcome_code"] for r in trial_rows} == {"verified"}
    assert {r["planned_position"] for r in trial_rows} == {str(i) for i in range(6)}


def _cases() -> list[Any]:
    benchmark = load_benchmark(ROOT / "benchmark" / "v1")
    return sorted((c for c in benchmark.cases if c.case_id in CASES), key=lambda c: c.case_id)


def test_probe_is_recorded_for_llm_experiments(tmp_path: Path) -> None:
    """The probe runs once per session and lands in the run environment (no generation)."""
    config = _config(
        models=[{"key": "q", "provider": "ollama", "model": "not-installed:1b"}],
        runner="docker",
        feedback=["single"],
    )
    executor = BenchmarkExecutor(
        config,
        output_dir=tmp_path,
        installed_models=lambda: {},  # model missing: trials are SKIPPED, nothing is pulled
        connection_probe=lambda url: {"url": url, "fresh_connection_ms": {"median": 1.5}},
    )
    summary = executor.run(experiment_run_id="p1")
    assert summary.status_counts == {"SKIPPED": 2}
    report = write_reports(tmp_path / "p1", "p1", load_benchmark(ROOT / "benchmark" / "v1"))
    probe = report["environment"]["connection_probe"]
    assert len(probe) == 1
    assert probe[0]["session"] == 1
    assert probe[0]["llm_connection"] == "per_request"
    assert probe[0]["fresh_connection_ms"] == {"median": 1.5}


def test_failing_probe_never_stops_the_experiment(tmp_path: Path) -> None:
    config = _config(
        models=[{"key": "q", "provider": "ollama", "model": "not-installed:1b"}],
        runner="docker",
        feedback=["single"],
    )

    def broken(url: str) -> dict[str, Any]:
        raise OSError("no route")

    BenchmarkExecutor(
        config, output_dir=tmp_path, installed_models=lambda: {}, connection_probe=broken
    ).run(experiment_run_id="p2")
    report = write_reports(tmp_path / "p2", "p2", load_benchmark(ROOT / "benchmark" / "v1"))
    assert report["environment"]["connection_probe"][0]["error"] == "OSError: no route"
