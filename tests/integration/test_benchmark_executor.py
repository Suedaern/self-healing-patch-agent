"""Benchmark executor end to end (oracle provider, trusted local runner, real pipeline)."""

from __future__ import annotations

import csv
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa

from app.benchmark.config import ExperimentConfig
from app.benchmark.dataset import BenchmarkError, load_benchmark
from app.benchmark.executor import BenchmarkExecutor, ExperimentConfigMismatchError
from app.benchmark.metrics import (
    ExperimentRecords,
    compute_metrics,
    paired_comparisons,
    trial_rows,
)
from app.benchmark.report import write_reports
from app.domain.enums import (
    AnalysisOutcome,
    ErrorType,
    PatchFormat,
    RepairOutcomeKind,
    TrialStatus,
)
from app.domain.models import AnalysisRecord, BenchmarkTrial, RepairOutcome
from app.infrastructure.database.engine import Database
from app.infrastructure.database.repositories import BenchmarkTrialRepository
from tests.gitutil import requires_git

pytestmark = requires_git
ROOT = Path(__file__).resolve().parents[2]
CASES = [
    "syn-01-missing-colon",
    "nam-03-unbound-global",
    "dep-01-conflicting-pins",
    "uns-01-zero-division",
    "uns-05-not-reproduced",
]
ORACLE = {"key": "oracle", "provider": "oracle", "model": "reference"}


def _config(**overrides: object) -> ExperimentConfig:
    data: dict[str, object] = {
        "name": "itest",
        "benchmark": str(ROOT / "benchmark" / "v1"),
        "models": [ORACLE],
        "feedback": ["single"],
        "patch_formats": ["block_replacement"],
        "runner": "local",
        "cases": {"ids": CASES},
    }
    data.update(overrides)
    return ExperimentConfig.model_validate(data)


def _trials(directory: Path, run_id: str) -> list[BenchmarkTrial]:
    db = Database(f"sqlite:///{(directory / 'experiment.db').as_posix()}")
    with db.session() as session:
        trials = BenchmarkTrialRepository(session).list_for_experiment(run_id)
    db.dispose()
    return trials


def _gpu_unavailable() -> tuple[int | None, str]:
    return None, "unavailable"


def test_oracle_run_reports_and_resume(tmp_path: Path) -> None:
    config = _config()
    executor = BenchmarkExecutor(config, output_dir=tmp_path, gpu_probe=_gpu_unavailable)
    first = executor.run(experiment_run_id="exp1", max_trials=2)
    assert first.interrupted
    assert first.status_counts == {"COMPLETED": 2, "PENDING": 3}

    with pytest.raises(ExperimentConfigMismatchError, match="exists"):
        BenchmarkExecutor(config, output_dir=tmp_path).run(experiment_run_id="exp1")
    with pytest.raises(ExperimentConfigMismatchError, match="configuration changed"):
        BenchmarkExecutor(_config(repetitions=2), output_dir=tmp_path).run(
            experiment_run_id="exp1", resume=True
        )
    with pytest.raises(ExperimentConfigMismatchError, match="no experiment"):
        BenchmarkExecutor(config, output_dir=tmp_path).run(experiment_run_id="nope", resume=True)

    resumed = BenchmarkExecutor(config, output_dir=tmp_path, gpu_probe=_gpu_unavailable).run(
        experiment_run_id="exp1", resume=True
    )
    assert resumed.executed_now == 3  # completed trials were not repeated
    assert resumed.status_counts == {"COMPLETED": 5}
    trials = {t.case_id: t for t in _trials(tmp_path / "exp1", "exp1")}
    assert trials["syn-01-missing-colon"].outcome == "VERIFIED"
    assert trials["nam-03-unbound-global"].outcome == "VERIFIED"
    assert trials["dep-01-conflicting-pins"].outcome == "VERIFIED"
    assert trials["uns-05-not-reproduced"].outcome == "NOT_REPRODUCED"
    assert trials["uns-01-zero-division"].run_status == "UNSUPPORTED"
    assert all(t.executions == 1 for t in trials.values())
    assert all(t.gpu_status == "unavailable" for t in trials.values())

    benchmark = load_benchmark(ROOT / "benchmark" / "v1")
    summary = write_reports(tmp_path / "exp1", "exp1", benchmark)
    assert summary["config_sha256"] == config.sha256()
    assert summary["benchmark"]["sha256"] == benchmark.sha256
    assert summary["status"] == "completed"
    assert summary["environment"]["python"]
    assert summary["environment"]["hardware"]["cpu_count"]
    assert "determinism_note" in summary
    with (tmp_path / "exp1" / "trials.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 5
    lines = (tmp_path / "exp1" / "trials.jsonl").read_bytes().decode().splitlines()
    assert [json.loads(line)["case_id"] for line in lines] == [r["case_id"] for r in rows]
    metrics = json.loads((tmp_path / "exp1" / "metrics.json").read_bytes())
    [group] = metrics["groups"]
    assert group["e2e_rsr"]["denominator"] == 3  # supported, executed
    assert group["e2e_rsr"]["numerator"] == 3
    assert group["strict_rsr"]["rate"] == group["strict_rsr_check"] == 1.0
    assert group["llm_vram_bytes"] == "unavailable"  # never invented
    assert group["unsupported_cases"]["trials"] == 2
    assert group["unsupported_cases"]["acceptable_outcome"]["rate"] == 1.0
    for table in ("analysis", "patch", "test", "repair", "metrics"):
        assert (tmp_path / "exp1" / f"{table}.csv").is_file()


def test_prompts_never_contain_reference_or_evaluation_metadata(tmp_path: Path) -> None:
    config = _config(cases={"ids": ["nam-06-renamed-helper", "imp-07-removed-constant"]})
    summary = BenchmarkExecutor(config, output_dir=tmp_path, gpu_probe=_gpu_unavailable).run(
        experiment_run_id="leak"
    )
    assert summary.status_counts == {"COMPLETED": 2}
    benchmark = load_benchmark(ROOT / "benchmark" / "v1").by_id()
    artifacts = tmp_path / "leak" / "runs" / "artifacts"
    trials = {t.run_id: t.case_id for t in _trials(tmp_path / "leak", "leak")}
    for run_id, case_id in trials.items():
        case = benchmark[case_id]
        other = next(c for c in trials.values() if c != case_id)
        # Only what was SENT to the model (system + user messages), not its raw answers.
        sent = [json.loads(p.read_bytes()) for p in (artifacts / str(run_id)).glob("*prompt*.json")]
        prompts = " ".join(f"{d['system']} {d['user']}" for d in sent)
        assert prompts  # the stages recorded their prompts
        assert case.meta.expected_behavior not in prompts
        assert case.meta.description not in prompts
        for key in ("target_tests", "expected_baseline", "acceptable_outcomes", "difficulty"):
            assert key not in prompts
        for rel, fixed in case.reference_files.items():
            original = set(case.repo_files[rel].splitlines())
            for line in set(fixed.splitlines()) - original:
                if line.strip():
                    assert line not in prompts, line
        assert other not in prompts  # no cross-case contamination


def test_missing_model_is_skipped_never_pulled(tmp_path: Path) -> None:
    calls: list[str] = []

    def provider(spec, seed):  # type: ignore[no-untyped-def]
        calls.append(spec.model)
        raise AssertionError("must not be called for a missing model")

    config = ExperimentConfig.model_validate(
        {
            "name": "missing",
            "benchmark": str(ROOT / "benchmark" / "v1"),
            "models": [{"key": "big", "provider": "ollama", "model": "not-installed:70b"}],
            "cases": {"ids": CASES[:2]},
        }
    )
    executor = BenchmarkExecutor(
        config,
        output_dir=tmp_path,
        provider_factory=provider,
        installed_models=lambda: {"qwen2.5:7b-instruct-q4_K_M": "sha256:abc"},
    )
    summary = executor.run(experiment_run_id="m")
    assert summary.status_counts == {"SKIPPED": 2}
    assert calls == []
    trials = _trials(tmp_path / "m", "m")
    assert all("never pulled" in (t.skip_reason or "") for t in trials)
    summary_json = write_reports(tmp_path / "m", "m", load_benchmark(ROOT / "benchmark" / "v1"))
    assert summary_json["trial_status"] == {"SKIPPED": 2}


def test_harness_errors_are_recorded_not_dropped(tmp_path: Path) -> None:
    def broken_runner():  # type: ignore[no-untyped-def]
        raise RuntimeError("docker exploded")

    config = _config(cases={"ids": CASES[:2]})
    executor = BenchmarkExecutor(config, output_dir=tmp_path, runner_factory=broken_runner)
    summary = executor.run(experiment_run_id="err")
    assert summary.status_counts == {"ERROR": 2}
    report = write_reports(tmp_path / "err", "err", load_benchmark(ROOT / "benchmark" / "v1"))
    assert report["trial_status"] == {"ERROR": 2}
    rows = list(csv.DictReader((tmp_path / "err" / "trials.csv").open(encoding="utf-8")))
    assert {r["outcome_class"] for r in rows} == {"HARNESS_ERROR"}
    assert all("docker exploded" in r["error"] for r in rows)
    group = json.loads((tmp_path / "err" / "metrics.json").read_bytes())["groups"][0]
    assert group["e2e_rsr"] == {
        "numerator": 0,
        "denominator": 2,
        "rate": 0.0,
        "ci95": [0.0, 0.6576],
    }
    assert group["failure_taxonomy"]["infrastructure"] == 2


def test_infra_guard_stops_before_the_trial_and_resume_runs_it_once(tmp_path: Path) -> None:
    """FAZ 8C-1A: an unhealthy test infrastructure stops the session like the memory guard;
    the trial stays PENDING (no LLM call, no run) and --resume executes it exactly once."""
    from app.benchmark.local_runner import LocalPytestRunner
    from app.domain.testing import InfraHealth

    class DownRunner(LocalPytestRunner):
        def health_check(self) -> InfraHealth:
            return InfraHealth(ok=False, code="docker_unavailable", detail="daemon not reachable")

    config = _config(cases={"ids": CASES[:2]})
    stopped = BenchmarkExecutor(
        config,
        output_dir=tmp_path,
        gpu_probe=_gpu_unavailable,
        runner_factory=lambda: DownRunner(timeout_seconds=60),
    ).run(experiment_run_id="guard")
    assert stopped.interrupted
    assert stopped.stop_reason == "infra_guard"
    assert stopped.executed_now == 0
    assert stopped.status_counts == {"PENDING": 2}
    db = Database(f"sqlite:///{(tmp_path / 'guard' / 'experiment.db').as_posix()}")
    from app.infrastructure.database.repositories import ExperimentRunRepository

    with db.session() as session:
        env = ExperimentRunRepository(session).get("guard").environment  # type: ignore[union-attr]
        assert session.execute(sa.text("SELECT COUNT(*) FROM runs")).scalar() == 0
    db.dispose()
    assert env is not None
    [stop] = env["infra_guard_stops"]
    assert stop["position"] == 0
    assert stop["check"]["code"] == "docker_unavailable"

    resumed = BenchmarkExecutor(config, output_dir=tmp_path, gpu_probe=_gpu_unavailable).run(
        experiment_run_id="guard", resume=True
    )
    assert resumed.stop_reason is None
    assert resumed.executed_now == 2
    assert resumed.status_counts == {"COMPLETED": 2}
    assert all(t.executions == 1 for t in _trials(tmp_path / "guard", "guard"))


def test_modified_benchmark_is_refused(tmp_path: Path) -> None:
    copy = tmp_path / "bench"
    shutil.copytree(ROOT / "benchmark" / "v1", copy)
    target = copy / "cases" / "syn-01-missing-colon" / "repo" / "inventory" / "stock.py"
    target.write_bytes(target.read_bytes().replace(b"items)", b"items):"))
    with pytest.raises(BenchmarkError, match="modified case"):
        BenchmarkExecutor(_config(benchmark=str(copy)), output_dir=tmp_path).load()


# ------------------------------------------------------------------ metric denominators
NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _trial(
    n: int,
    status: TrialStatus = TrialStatus.COMPLETED,
    *,
    supported: bool = True,
    feedback: str = "feedback",
    case: str | None = None,
) -> BenchmarkTrial:
    return BenchmarkTrial(
        id=f"t{n}-{feedback}",
        experiment_run_id="e",
        case_id=case or f"case-{n}",
        category="NAME_ERROR",
        supported=supported,
        model_key="m",
        provider="ollama",
        model="m",
        feedback=feedback,
        max_attempts=3,
        patch_format=PatchFormat.BLOCK_REPLACEMENT,
        repetition=0,
        status=status,
        run_id=f"r{n}-{feedback}" if status is TrialStatus.COMPLETED else None,
    )


def _outcome(trial: BenchmarkTrial, kind: RepairOutcomeKind, attempts: int = 1) -> RepairOutcome:
    return RepairOutcome(
        id=f"o-{trial.id}",
        run_id=trial.run_id or "",
        created_at=NOW,
        outcome=kind,
        max_attempts=3,
        attempts_used=attempts,
        attempts_to_success=attempts if kind is RepairOutcomeKind.VERIFIED else None,
        experiment_id="e",
        model="m",
        patch_format=PatchFormat.BLOCK_REPLACEMENT,
    )


def test_metric_denominators_are_explicit() -> None:
    kinds = RepairOutcomeKind
    trials = [_trial(i) for i in range(1, 7)] + [
        _trial(7, TrialStatus.ERROR),
        _trial(8, TrialStatus.SKIPPED),
        _trial(9, supported=False, case="uns-01-zero-division"),
    ]
    records = ExperimentRecords(trials)
    for trial, kind, attempts in [
        (trials[0], kinds.VERIFIED, 1),
        (trials[1], kinds.VERIFIED, 2),
        (trials[2], kinds.FAILED_MAX_ATTEMPTS, 3),
        (trials[3], kinds.MODEL_DECLINED, 1),
        (trials[4], kinds.INFRA_ERROR, 1),
    ]:
        records.outcomes[trial.run_id or ""] = _outcome(trial, kind, attempts)
    for trial in (trials[5], trials[8]):  # ended in analysis, never entered the loop
        records.analyses[trial.run_id or ""] = [
            AnalysisRecord(
                id=f"a-{trial.id}",
                run_id=trial.run_id or "",
                created_at=NOW,
                outcome=AnalysisOutcome.UNSUPPORTED_BY_CLASSIFIER,
                classifier_category=ErrorType.UNKNOWN,
                experiment_id="e",
            )
        ]
    rows = trial_rows(records)
    acceptable = {"uns-01-zero-division": ["UNSUPPORTED_BY_CLASSIFIER"]}
    [group] = compute_metrics(rows, records, acceptable)["groups"]
    # eligible = VERIFIED x2 + FAILED_MAX_ATTEMPTS + MODEL_DECLINED
    assert (group["strict_rsr"]["numerator"], group["strict_rsr"]["denominator"]) == (2, 4)
    assert group["strict_rsr"]["rate"] == group["strict_rsr_check"] == 0.5
    # all executed supported trials, incl. infra, not attempted and the harness error
    assert (group["e2e_rsr"]["numerator"], group["e2e_rsr"]["denominator"]) == (2, 7)
    assert (group["first_attempt_sr"]["numerator"], group["first_attempt_sr"]["denominator"]) == (
        1,
        4,
    )
    assert group["trials_skipped"] == 1
    assert group["failure_taxonomy"] == {
        "repaired": 2,
        "repair_failed": 1,
        "model_declined": 1,
        "invalid_output": 0,
        "not_attempted": 1,
        "infrastructure": 2,
        "unverified_pass": 0,
    }
    assert group["attempts_to_success"]["mean"] == 1.5
    assert group["unsupported_cases"]["acceptable_outcome"]["rate"] == 1.0
    assert group["llm_vram_bytes"] == "unavailable"


def test_paired_comparison_inputs() -> None:
    kinds = RepairOutcomeKind
    single = [_trial(i, feedback="single") for i in range(1, 6)]
    loop = [_trial(i, feedback="feedback") for i in range(1, 6)]
    records = ExperimentRecords(single + loop)
    results = {
        1: (True, True),
        2: (False, True),
        3: (False, True),
        4: (False, False),
        5: (True, False),
    }
    for i, (s_ok, l_ok) in results.items():
        for trial, ok in ((single[i - 1], s_ok), (loop[i - 1], l_ok)):
            records.outcomes[trial.run_id or ""] = _outcome(
                trial, kinds.VERIFIED if ok else kinds.FAILED_MAX_ATTEMPTS
            )
    [comparison] = paired_comparisons(trial_rows(records))
    assert comparison["factor"] == "feedback"
    assert comparison["pairs"] == 5
    assert comparison["unit"] == "case"
    assert comparison["cases"] == 5
    a_is_feedback = comparison["a"]["feedback"] == "feedback"
    better_a, better_b = comparison["cases_a_better"], comparison["cases_b_better"]
    feedback_better, single_better = ["case-2", "case-3"], ["case-5"]
    assert (better_a, better_b) == (
        (feedback_better, single_better) if a_is_feedback else (single_better, feedback_better)
    )
    # one repetition: the case-level sign test equals the trial-level McNemar test
    assert comparison["sign_test_p"] == comparison["trial_level_mcnemar_p"] == 1.0
    assert comparison["sign_test_p_holm"] == 1.0
    low, high = comparison["difference_ci95"]
    assert low <= comparison["difference"] <= high


def _rep_trial(case: int, rep: int, feedback: str) -> BenchmarkTrial:
    return _trial(case, feedback=feedback).model_copy(
        update={
            "id": f"t{case}-{rep}-{feedback}",
            "repetition": rep,
            "run_id": f"r{case}-{rep}-{feedback}",
        }
    )


def test_repetitions_are_not_independent_units() -> None:
    """3 repetitions of 4 cases: 12 trial pairs but only 4 independent units (cases)."""
    trials = [
        _rep_trial(c, r, fb) for c in range(1, 5) for r in range(3) for fb in ("single", "feedback")
    ]
    records = ExperimentRecords(trials)
    for t in trials:
        ok = t.feedback == "feedback"  # feedback always succeeds, single always fails
        kind = RepairOutcomeKind.VERIFIED if ok else RepairOutcomeKind.FAILED_MAX_ATTEMPTS
        records.outcomes[t.run_id or ""] = _outcome(t, kind)
    [comparison] = paired_comparisons(trial_rows(records))
    assert comparison["pairs"] == 12
    assert comparison["cases"] == 4
    assert comparison["repetitions_per_case"] == 3
    # 12 discordant trial pairs would give p = 2 * 0.5**12; with 4 cases the honest p is 0.125
    assert comparison["trial_level_mcnemar_p"] == round(2 * 0.5**12, 6)
    assert comparison["sign_test_p"] == 0.125
    group = compute_metrics(trial_rows(records), records, {})["groups"][0]
    assert group["e2e_rsr_case_level"]["cases"] == 4
    assert group["e2e_rsr_case_level"]["trials"] == 12
