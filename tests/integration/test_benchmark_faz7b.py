"""FAZ 7B preparation: context builder v1/v2 experiments, paired comparison, LLM measurements.

Oracle trials use the trusted local runner (reference code only); the Ollama path uses a fake
provider. No real model, Docker daemon or network is needed.
"""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
from collections import Counter
from pathlib import Path

import pytest

from app.benchmark.config import ExperimentConfig
from app.benchmark.dataset import load_benchmark
from app.benchmark.executor import BenchmarkExecutor
from app.benchmark.llm_recording import WARMUP_PROMPT
from app.benchmark.metrics import failure_code
from app.benchmark.report import write_reports
from app.domain.models import BenchmarkTrial
from app.infrastructure.database.engine import Database
from app.infrastructure.database.repositories import (
    BenchmarkTrialRepository,
    ExperimentRunRepository,
)
from app.llm.base import LLMRequest, LLMResponse, LLMTimeoutError
from app.llm.mock_provider import MockLLMProvider
from app.services.testing.fake_runner import FakeTestRunner
from scripts import compare_experiments
from tests.gitutil import requires_git

ROOT = Path(__file__).resolve().parents[2]
TARGETS = [
    "ast-04-reversed-sort",
    "ast-06-mutable-default",
    "ast-07-format-padding",
    "dep-06-constraints-file",
]
ORACLE = {"key": "oracle", "provider": "oracle", "model": "reference"}


def _config(name: str, **overrides: object) -> ExperimentConfig:
    data: dict[str, object] = {
        "name": name,
        "benchmark": str(ROOT / "benchmark" / "v1"),
        "models": [ORACLE],
        "feedback": ["single"],
        "patch_formats": ["block_replacement"],
        "runner": "local",
        "cases": {"ids": TARGETS},
    }
    data.update(overrides)
    return ExperimentConfig.model_validate(data)


def _gpu() -> tuple[int | None, str]:
    return None, "unavailable"


def _trials(directory: Path, run_id: str) -> list[BenchmarkTrial]:
    db = Database(f"sqlite:///{(directory / 'experiment.db').as_posix()}")
    with db.session() as session:
        trials = BenchmarkTrialRepository(session).list_for_experiment(run_id)
    db.dispose()
    return trials


@pytest.fixture(scope="module")
def v1_v2(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    requires_git()
    base = tmp_path_factory.mktemp("faz7b")
    benchmark = load_benchmark(ROOT / "benchmark" / "v1")
    dirs = []
    for version in ("v1", "v2"):
        config = _config(f"ctx-{version}", context_builder=version)
        summary = BenchmarkExecutor(config, output_dir=base, gpu_probe=_gpu).run(
            experiment_run_id=f"ctx-{version}"
        )
        assert summary.status_counts == {"COMPLETED": len(TARGETS)}
        write_reports(base / f"ctx-{version}", f"ctx-{version}", benchmark)
        dirs.append(base / f"ctx-{version}")
    return dirs[0], dirs[1]


def _outcomes(directory: Path) -> dict[str, str]:
    lines = (directory / "trials.jsonl").read_bytes().decode().splitlines()
    return {r["case_id"]: r["outcome_class"] for r in map(json.loads, lines)}


def test_v2_repairs_the_cases_v1_could_not_reach(v1_v2: tuple[Path, Path]) -> None:
    v1, v2 = v1_v2
    assert set(_outcomes(v1).values()) == {"UNSUPPORTED_BY_MODEL"}
    assert set(_outcomes(v2).values()) == {"VERIFIED"}


def test_system_version_and_provenance_recorded(v1_v2: tuple[Path, Path]) -> None:
    for directory, version in zip(v1_v2, ("v1", "v2"), strict=True):
        summary = json.loads((directory / "summary.json").read_bytes())
        assert summary["system_version"]["context_builder"] == version
        assert summary["system_version"]["classifier"] == "v1"
        assert summary["benchmark"]["sha256"].startswith("7b50d1f3")
        assert summary["config_sha256"]
        assert "git_commit" in summary
        assert "git_dirty" in summary
        assert summary["wall_clock_seconds"] is not None
        rows = [json.loads(x) for x in (directory / "trials.jsonl").read_bytes().splitlines()]
        assert {r["context_builder"] for r in rows} == {version}
    a = json.loads((v1_v2[0] / "summary.json").read_bytes())["config_sha256"]
    b = json.loads((v1_v2[1] / "summary.json").read_bytes())["config_sha256"]
    assert a != b


def test_v2_prompts_do_not_leak_reference_fixes(v1_v2: tuple[Path, Path]) -> None:
    """The v2 context now contains the defective source files; it must still contain no
    line that only the reference fix has (lines also visible in the repository or the CI log,
    such as ``pytest>=8`` in requirements.txt, are agent-visible information)."""
    v2 = v1_v2[1]
    benchmark = load_benchmark(ROOT / "benchmark" / "v1").by_id()
    artifacts = v2 / "runs" / "artifacts"
    for trial in _trials(v2, "ctx-v2"):
        case = benchmark[trial.case_id]
        sent = [
            json.loads(p.read_bytes())
            for p in (artifacts / str(trial.run_id)).glob("*prompt*.json")
        ]
        prompts = " ".join(f"{d['system']} {d['user']}" for d in sent)
        assert prompts
        visible = {line for text in case.repo_files.values() for line in text.splitlines()}
        visible |= set((case.ci_log or "").splitlines())
        reference_only = {
            line
            for fixed in case.reference_files.values()
            for line in fixed.splitlines()
            if line.strip() and line not in visible
        }
        # Not vacuous for the source-code cases; dep-06's only fixed line (pytest>=8) is already
        # in requirements.txt and in the CI log, so nothing in it is reference-only.
        assert reference_only or trial.case_id == "dep-06-constraints-file"
        for line in reference_only:
            assert line not in prompts, (trial.case_id, line)
        assert case.meta.description not in prompts
        assert case.meta.expected_behavior not in prompts
        for key in ("target_tests", "acceptable_outcomes", "difficulty", "family"):
            assert key not in prompts


def test_paired_comparison_of_two_experiments(v1_v2: tuple[Path, Path], tmp_path: Path) -> None:
    out = tmp_path / "cmp"
    assert (
        compare_experiments.main(["--a", str(v1_v2[0]), "--b", str(v1_v2[1]), "--output", str(out)])
        == 0
    )
    report = json.loads((out / "comparison.json").read_bytes())
    assert report["a"]["system_version"]["context_builder"] == "v1"
    assert report["b"]["system_version"]["context_builder"] == "v2"
    [condition] = report["conditions"]
    assert condition["unit"] == "case"
    assert condition["cases"] == 4
    assert (condition["success_a"], condition["success_b"]) == (0.0, 1.0)
    assert condition["cases_b_better"] == sorted(TARGETS)
    assert condition["sign_test_p"] == 0.125  # 4 of 4 cases improved: 2 * 0.5**4
    assert {u["case_id"] for u in condition["changed_units"]} == set(TARGETS)
    rows = (out / "changed_cases.csv").read_bytes().decode().splitlines()
    assert len(rows) == 1 + len(TARGETS)
    # inputs are read only
    assert (v1_v2[0] / "trials.jsonl").is_file()


def test_comparison_refuses_different_benchmarks(v1_v2: tuple[Path, Path], tmp_path: Path) -> None:
    other = tmp_path / "other"
    shutil.copytree(v1_v2[1], other, ignore=shutil.ignore_patterns("runs", "*.db"))
    summary = json.loads((other / "summary.json").read_bytes())
    summary["benchmark"]["sha256"] = "0" * 64
    (other / "summary.json").write_bytes(json.dumps(summary).encode())
    code = compare_experiments.main(
        ["--a", str(v1_v2[0]), "--b", str(other), "--output", str(tmp_path / "x")]
    )
    assert code == 2


def test_archived_faz7a_trials_load_with_implicit_v1() -> None:
    directory = ROOT / "experiments" / "archive" / "oracle-docker-v1"
    rows = compare_experiments.load_rows(directory)
    assert len(rows) == 108
    assert {r.context_builder for r in rows} == {"v1"}
    assert compare_experiments.provenance(directory)["git_dirty"] is True  # kept as recorded


# ------------------------------------------------------------------ fake Ollama path
class _SlowModel(MockLLMProvider):
    """Answers the warm-up (with a cold-load time) and times out on every real request."""

    def __init__(self) -> None:
        super().__init__(lambda _r: "{}", model="fake")

    def generate(self, request: LLMRequest) -> LLMResponse:
        if request.messages[-1].content == WARMUP_PROMPT:
            return (
                super()
                .generate(request)
                .model_copy(update={"provider_timings_ms": {"load": 4200, "total": 4500}})
            )
        raise LLMTimeoutError("no answer within the timeout")


def test_warmup_timeouts_and_failure_codes_are_recorded(tmp_path: Path) -> None:
    requires_git()
    config = ExperimentConfig.model_validate(
        {
            "name": "slow",
            "benchmark": str(ROOT / "benchmark" / "v1"),
            "models": [{"key": "fake", "provider": "ollama", "model": "fake:1b"}],
            "feedback": ["feedback"],
            "cases": {"ids": ["nam-01-variable-typo", "syn-01-missing-colon"]},
            "context_builder": "v2",
            "warmup": True,
        }
    )
    factories: list[object] = []

    def provider_factory(spec, seed):  # type: ignore[no-untyped-def]
        factories.append(seed)
        return _SlowModel

    executor = BenchmarkExecutor(
        config,
        output_dir=tmp_path,
        provider_factory=provider_factory,
        installed_models=lambda: {"fake:1b": "sha256:fake"},
        runner_factory=lambda: FakeTestRunner([]),
        resource_probe=lambda spec: (None, None),
        gpu_probe=_gpu,
    )
    summary = executor.run(experiment_run_id="slow")
    assert summary.status_counts == {"COMPLETED": 2}
    db = Database(f"sqlite:///{(tmp_path / 'slow' / 'experiment.db').as_posix()}")
    with db.session() as session:
        run = ExperimentRunRepository(session).get("slow")
    db.dispose()
    assert run is not None
    assert run.environment is not None
    [warm] = run.environment["warmup"]["fake"]  # once per model, not per trial
    assert (warm["status"], warm["load_ms"]) == ("ok", 4200)
    assert run.environment["system_version"]["context_builder"] == "v2"
    for trial in _trials(tmp_path / "slow", "slow"):
        assert trial.llm_metrics is not None
        assert trial.llm_metrics["timeouts"] >= 1
        assert trial.llm_metrics["load_ms"] is None  # nothing measured: not invented
    report = write_reports(tmp_path / "slow", "slow", load_benchmark(ROOT / "benchmark" / "v1"))
    assert report["warmup"]["fake"][0]["load_ms"] == 4200
    group = json.loads((tmp_path / "slow" / "metrics.json").read_bytes())["groups"][0]
    assert group["timeouts"]["llm_trials"] == 2
    assert group["timeouts"]["dependency_install_runs"] == 0
    assert group["failure_codes"] == {"llm_timeout": 2}
    assert group["e2e_rsr"]["denominator"] == 2  # failed trials stay in the denominator
    assert group["llm_load_ms_per_trial"]["n"] == 0


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (("VERIFIED", None, {}, 0, 0, []), None),
        (("SKIPPED", None, {}, 0, 0, []), "skipped"),
        (("HARNESS_ERROR", "RuntimeError: x", {}, 0, 0, []), "harness_error:RuntimeError"),
        (("HARNESS_ERROR", None, {}, 0, 0, []), "harness_error:unknown"),
        (("FAILED_MAX_ATTEMPTS", None, {"timeouts": 1}, 1, 1, []), "llm_timeout"),
        (
            ("ANALYSIS_PROVIDER_ERROR", None, {"errors": {"llm_server_error": 2}}, 0, 0, []),
            "llm_server_error",
        ),
        (("FAILED_MAX_ATTEMPTS", None, {}, 1, 1, ["x"]), "install_timeout"),
        (("FAILED_MAX_ATTEMPTS", None, {}, 0, 2, []), "test_timeout"),
        (("INFRA_ERROR", None, {}, 0, 0, ["container_failed"]), "container_failed"),
        (("MODEL_DECLINED", None, {}, 0, 0, []), "model_declined"),
    ],
)
def test_failure_code_precedence(args: tuple, expected: str | None) -> None:  # type: ignore[type-arg]
    assert failure_code(*args) == expected


# ------------------------------------------------------------------ frozen archives
ARCHIVE = ROOT / "experiments" / "archive"


@pytest.mark.parametrize(
    "name",
    [
        "oracle-docker-v1",
        "oracle-docker-v1-confirm",
        "oracle-docker-v2",
        "comparison-v1-confirm-vs-v2",
        "smoke-llm-1",
        "feedback-ablation-v2-1",
        "strategy-pilot-v1-1",
        "prompt-cache-v1-1",
        "oracle-validation-441-r2",
        "strategy-ablation-v1-1",
        "model-pilot-7b-v1-1",
        "model-comparison-v1-precheck-1",
        "model-comparison-v1-oracle-validation-r1",
        "model-comparison-v1-1",
        "validation-v1-1",
    ],
)
def test_archived_results_are_unchanged(name: str) -> None:
    directory = ARCHIVE / name
    entries = (directory / "SHA256SUMS").read_bytes().decode().splitlines()
    assert entries
    for entry in entries:
        digest, filename = entry.split(maxsplit=1)
        data = (directory / filename.lstrip("*")).read_bytes()
        assert hashlib.sha256(data).hexdigest() == digest, filename


def test_archived_oracle_ceilings() -> None:
    expected = {
        "oracle-docker-v1": ("v1", 0.9184, True),
        "oracle-docker-v1-confirm": ("v1", 0.9184, False),
        "oracle-docker-v2": ("v2", 1.0, False),
    }
    for name, (version, rate, dirty) in expected.items():
        summary = json.loads((ARCHIVE / name / "summary.json").read_bytes())
        assert summary["benchmark"]["sha256"].startswith("7b50d1f3")
        assert summary["overall_supported"]["e2e_rsr"] == rate
        assert summary["git_dirty"] is dirty
        assert (
            compare_experiments.provenance(ARCHIVE / name)["system_version"]["context_builder"]
            == version
        )


def test_archived_smoke_llm_provenance() -> None:
    directory = ARCHIVE / "smoke-llm-1"
    summary = json.loads((directory / "summary.json").read_bytes())
    assert summary["benchmark"]["sha256"].startswith("7b50d1f3")
    assert summary["config_sha256"].startswith("1d9c1c63")
    assert summary["git_dirty"] is False
    assert summary["trial_status"] == {"COMPLETED": 8}
    rows = compare_experiments.load_rows(directory)
    assert len(rows) == 8
    assert {r.context_builder for r in rows} == {"v2"}
    assert {r.model_digest for r in rows} == {
        "357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b"
    }


def test_archived_feedback_ablation_is_complete_and_paired() -> None:
    directory = ARCHIVE / "feedback-ablation-v2-1"
    summary = json.loads((directory / "summary.json").read_bytes())
    assert summary["benchmark"]["sha256"].startswith("7b50d1f3")
    assert summary["config_sha256"].startswith("1bdc58b3")
    assert summary["git_dirty"] is False
    assert summary["trial_status"] == {"COMPLETED": 98}
    rows = compare_experiments.load_rows(directory)
    assert len(rows) == 98
    assert {r.context_builder for r in rows} == {"v2"}
    by_condition: dict[str, set[str]] = {}
    for row in rows:
        by_condition.setdefault(row.feedback, set()).add(row.case_id)
    assert set(by_condition) == {"single", "feedback"}
    assert by_condition["single"] == by_condition["feedback"]
    assert len(by_condition["single"]) == 49
    analysis = json.loads((directory / "paired_analysis.json").read_bytes())
    assert (analysis["success_single"], analysis["success_feedback"]) == (14, 17)
    assert analysis["only_single"] == []


def test_archived_strategy_pilot_is_complete_and_isolated() -> None:
    directory = ARCHIVE / "strategy-pilot-v1-1"
    summary = json.loads((directory / "summary.json").read_bytes())
    assert summary["benchmark"]["sha256"].startswith("7b50d1f3")
    assert summary["config_sha256"].startswith("bf44d5b6")
    assert summary["git_dirty"] is False
    assert summary["trial_status"] == {"COMPLETED": 42}
    rows = compare_experiments.load_rows(directory)
    assert len(rows) == 42
    by_strategy: dict[str, set[str]] = {}
    for row in rows:
        by_strategy.setdefault(row.feedback, set()).add(row.case_id)
    assert set(by_strategy) == {"single", "retry_no_feedback", "retry_with_feedback"}
    assert len({frozenset(v) for v in by_strategy.values()}) == 1
    assert all(r.attempts_used == 1 for r in rows if r.feedback == "single")
    assert all((r.attempts_used or 0) <= 3 for r in rows)
    checks = json.loads((directory / "pilot_checks.json").read_bytes())
    assert checks["issues"] == []  # isolation / notice / feedback-record checks
    assert checks["secret_hits"] == 0
    schedule = json.loads((directory / "schedule.json").read_bytes())
    with (directory / "executions.csv").open(encoding="utf-8", newline="") as handle:
        executed = [r["trial_id"] for r in csv.DictReader(handle)]
    assert executed == [t["trial_id"] for t in schedule["trials"]]


def test_archived_strategy_ablation_is_complete_and_follows_the_frozen_plan() -> None:
    directory = ARCHIVE / "strategy-ablation-v1-1"
    summary = json.loads((directory / "summary.json").read_bytes())
    assert summary["benchmark"]["sha256"].startswith("7b50d1f3")
    assert summary["config_sha256"].startswith("1f0defde")
    assert summary["git_dirty"] is False
    assert summary["trial_status"] == {"COMPLETED": 441}
    rows = compare_experiments.load_rows(directory)
    assert len(rows) == 441
    units = {(r.case_id, r.feedback, r.repetition) for r in rows}
    assert len(units) == 441
    assert {r.feedback for r in rows} == {"single", "retry_no_feedback", "retry_with_feedback"}
    assert len({r.case_id for r in rows}) == 49
    assert {r.repetition for r in rows} == {0, 1, 2}
    assert all((r.attempts_used or 0) <= 1 for r in rows if r.feedback == "single")
    assert all((r.attempts_used or 0) <= 3 for r in rows)
    assert {r.model_digest for r in rows} == {
        "357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b"
    }
    schedule = json.loads((directory / "schedule.json").read_bytes())
    frozen = json.loads((directory / "frozen_plan" / "schedule.json").read_bytes())
    assert schedule["schedule_sha256"].startswith("28e611b7")
    assert schedule["trials"] == frozen
    with (directory / "executions.csv").open(encoding="utf-8", newline="") as handle:
        executions = list(csv.DictReader(handle))
    assert [r["trial_id"] for r in executions] == [t["trial_id"] for t in frozen]
    assert {r["session"] for r in executions} == {"1"}
    integrity = json.loads((directory / "integrity_checks.json").read_bytes())
    assert integrity["planned_equals_actual_order"] is True
    assert integrity["executions_per_trial"] == {"1": 441}
    analysis = json.loads((directory / "strategy_analysis.json").read_bytes())
    assert analysis["analysis_version"] == "strategy-analysis-v2"
    assert [c["contrast"] for c in analysis["primary"]] == [
        "retry_no_feedback - single",
        "retry_with_feedback - retry_no_feedback",
    ]
    assert analysis["not_executed"] == []


def test_archived_7b_pilot_is_complete_and_follows_the_frozen_plan() -> None:
    directory = ARCHIVE / "model-pilot-7b-v1-1"
    summary = json.loads((directory / "summary.json").read_bytes())
    assert summary["benchmark"]["sha256"].startswith("7b50d1f3")
    assert summary["git_dirty"] is False
    assert summary["trial_status"] == {"COMPLETED": 6}
    rows = compare_experiments.load_rows(directory)
    assert {r.model_digest for r in rows} == {
        "845dbda0ea48ed749caafd9e6037047aa19acfcfd82e704d7ca97d631a0b697e"
    }
    assert {r.feedback for r in rows} == {"retry_no_feedback"}
    selection = json.loads((directory / "frozen_plan" / "case_selection.json").read_bytes())
    assert sorted(r.case_id for r in rows) == sorted(c["case_id"] for c in selection["cases"])
    schedule = json.loads((directory / "schedule.json").read_bytes())
    assert schedule["schedule_sha256"].startswith("5bd81d63")
    with (directory / "executions.csv").open(encoding="utf-8", newline="") as handle:
        executed = [r["trial_id"] for r in csv.DictReader(handle)]
    assert executed == [t["trial_id"] for t in schedule["trials"]]
    runner = json.loads((directory / "host" / "runner_command_line.json").read_bytes())
    assert "%USERPROFILE%" in runner["command_line"]  # user path redacted


def test_frozen_model_comparison_plan_matches_the_configuration() -> None:
    from app.benchmark.config import expand, load_config, schedule, schedule_sha256
    from app.benchmark.dataset import load_benchmark

    plan_dir = ROOT / "experiments" / "plans" / "model-comparison-v1"
    frozen = json.loads((plan_dir / "plan.json").read_bytes())
    rows = json.loads((plan_dir / "schedule.json").read_bytes())
    config = load_config(ROOT / "experiments" / "configs" / "model-comparison-v1.yaml")
    cases = config.cases.select(load_benchmark(ROOT / "benchmark" / "v1").cases)
    planned = schedule(expand(config, cases, "model-comparison-v1-1"))
    assert planned == rows
    assert schedule_sha256(rows) == frozen["schedule_sha256"]
    assert frozen["schedule_sha256"].startswith("94e589d5")
    assert frozen["config_sha256"] == config.sha256()
    assert frozen["order_algorithm"] == "model-blocks-v1"
    assert frozen["analysis_version"] == "model-analysis-v1"
    assert frozen["model_block_check"]["pattern_matches"] is True
    assert frozen["model_digests"] == {
        "qwen2.5-3b": "357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b",
        "qwen2.5-7b": "845dbda0ea48ed749caafd9e6037047aa19acfcfd82e704d7ca97d631a0b697e",
    }


def test_archived_model_precheck_used_one_call_per_model() -> None:
    result = json.loads((ARCHIVE / "model-comparison-v1-precheck-1" / "precheck.json").read_bytes())
    assert result["llm_calls_made"] == 2
    assert result["problems"] == []
    assert result["loaded_after"] == []
    for entry in result["models"]:
        isolation = entry["isolation"]
        assert isolation["installed_digest"] == isolation["expected_digest"]
        assert isolation["loaded"]["digest"] == isolation["expected_digest"]
        assert entry["http_check"] == {"requests": 1, "missing_fields": [], "final_ok": True}
    assert result["memory_guard"]["real_reading"]["ok"] is True
    assert result["memory_guard"]["self_test_impossible_threshold"]["ok"] is False


def test_archived_model_comparison_oracle_validation_passed() -> None:
    directory = ARCHIVE / "model-comparison-v1-oracle-validation-r1"
    checks = json.loads((directory / "validation_checks.json").read_bytes())
    assert checks["all_passed"] is True
    assert checks["status"] == {"COMPLETED": 294}
    assert checks["sessions"] == {"1": 100, "2": 194}
    assert checks["switch_positions"] == [0, 49, 100, 147, 245]
    summary = json.loads((directory / "summary.json").read_bytes())
    assert summary["git_dirty"] is False


def test_archived_model_comparison_is_complete_and_follows_the_frozen_plan() -> None:
    directory = ARCHIVE / "model-comparison-v1-1"
    plan_dir = ROOT / "experiments" / "plans" / "model-comparison-v1"
    summary = json.loads((directory / "summary.json").read_bytes())
    assert summary["git_commit"].startswith("b0b8c4b")
    assert summary["git_dirty"] is False
    assert summary["benchmark"]["sha256"].startswith("7b50d1f3")
    assert (
        summary["config_sha256"]
        == json.loads((plan_dir / "plan.json").read_bytes())["config_sha256"]
    )
    assert summary["trial_status"] == {"COMPLETED": 294}
    # the archived plan copy is byte-identical to the frozen plan
    for name in ("plan.json", "schedule.json", "README.md"):
        assert (directory / "frozen_plan" / name).read_bytes() == (plan_dir / name).read_bytes()
    schedule = json.loads((directory / "schedule.json").read_bytes())
    assert schedule["schedule_sha256"].startswith("94e589d5")
    with (directory / "executions.csv").open(encoding="utf-8", newline="") as handle:
        executions = list(csv.DictReader(handle))
    assert [e["trial_id"] for e in executions] == [t["trial_id"] for t in schedule["trials"]]
    assert Counter(e["session"] for e in executions) == {"1": 51, "2": 243}
    rows = compare_experiments.load_rows(directory)
    assert len({(r.model_key, r.case_id, r.repetition) for r in rows}) == 294
    assert {r.feedback for r in rows} == {"retry_no_feedback"}
    assert {(r.model_key, r.model_digest) for r in rows} == {
        ("qwen2.5-3b", "357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b"),
        ("qwen2.5-7b", "845dbda0ea48ed749caafd9e6037047aa19acfcfd82e704d7ca97d631a0b697e"),
    }
    environment = summary["environment"]
    assert [s["position"] for s in environment["model_switches"]] == [0, 49, 51, 147, 245]
    assert all(s["isolation"] == "verified" for s in environment["model_switches"])
    # one documented memory-guard stop before position 51, followed by one resume
    (stop,) = environment["memory_guard_stops"]
    assert (stop["position"], stop["check"]["threshold_mib"]) == (51, 768)
    assert len(environment["resumed_at"]) == 1
    checks = json.loads((directory / "integrity_checks.json").read_bytes())
    assert checks["all_passed"] is False  # strict check: no stop allowed
    assert checks["all_passed_except_resumed_memory_guard_stops"] is True
    assert checks["duplicate_combinations"] == []
    assert checks["missing_trials"] == []
    analysis = json.loads((directory / "model_analysis.json").read_bytes())
    assert analysis["analysis_version"] == "model-analysis-v1"
    assert analysis["not_executed"] == []
    primary = analysis["primary"]["success"]
    assert (primary["cases"], primary["units"]) == (49, 147)
    assert (primary["mean_a"], primary["mean_b"], primary["difference"]) == (
        0.3946,
        0.6054,
        0.2109,
    )
