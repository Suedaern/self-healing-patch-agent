"""SHPA-v2 A/B/C ablation harness (FAZ 8C-2A): plan balance, orchestration with the real
executor (oracle provider, trusted local runner; no LLM), resume, guards, isolation, analysis."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from app.benchmark.ablation import (
    AblationPlanError,
    AblationRunner,
    Arm,
    analyse_ablation,
    build_plan,
    check_arms,
)
from app.benchmark.config import ExperimentConfig
from app.benchmark.dataset import load_benchmark
from app.benchmark.executor import BenchmarkExecutor
from app.benchmark.metrics import TrialRow
from tests.gitutil import requires_git

ROOT = Path(__file__).resolve().parents[2]
CASES = ["syn-01-missing-colon", "nam-03-unbound-global", "dep-01-conflicting-pins"]
MODELS = [
    {"key": "o1", "provider": "oracle", "model": "reference"},
    {"key": "o2", "provider": "oracle", "model": "reference-b"},
]
COMPONENTS = {
    "A": {},
    "B": {"context_builder": "v3", "context_max_tokens": 3500, "prompt_budget": {}},
    "C": {
        "context_builder": "v3",
        "context_max_tokens": 3500,
        "prompt_budget": {},
        "analysis_prompt_version": "analysis-v2",
        "patch_apply_policy": "safe-v2",
    },
}


def _config(label: str, output: Path, **extra: Any) -> ExperimentConfig:
    data: dict[str, Any] = {
        "name": f"abl-{label.lower()}",
        "benchmark": str(ROOT / "benchmark" / "v1"),
        "models": MODELS,
        "feedback": ["single"],
        "patch_formats": ["block_replacement"],
        "repetitions": 3,
        "order": "model_blocks",
        "order_seed": 7,
        "min_case_gap": 1,
        "runner": "local",
        "cases": {"ids": CASES},
        "output_dir": str(output),
        **COMPONENTS[label],
    }
    data.update(extra)
    return ExperimentConfig.model_validate(data)


def _arms(output: Path, **extra: Any) -> list[Arm]:
    return [
        Arm(label, _config(label, output, **extra), f"abl-{label.lower()}-1") for label in "ABC"
    ]


def _cases() -> list[Any]:
    bench = load_benchmark(ROOT / "benchmark" / "v1")
    return [c for c in bench.cases if c.case_id in CASES]


def test_plan_is_balanced_and_deterministic(tmp_path: Path) -> None:
    arms = _arms(tmp_path)
    plan = build_plan(arms, _cases(), seed=20261120)
    checks = plan["checks"]
    assert checks["block_runs"] == 18
    assert checks["trials"] == 3 * 2 * 3 * 3  # arms x models x repetitions x cases
    assert checks["trials_unique"]
    assert checks["each_arm_once_per_position_per_model"]
    assert checks["same_units_in_every_arm"]
    assert checks["blocks_in_order_per_arm"]
    assert checks["positions_per_arm"] == {k: [0, 0, 1, 1, 2, 2] for k in "ABC"}
    assert sorted(s["family"] for s in plan["slots"]) == ["ABC", "ABC", "BCA", "BCA", "CAB", "CAB"]
    assert [s["model_key"] for s in plan["slots"]] == ["o1", "o2", "o2", "o1", "o1", "o2"]
    again = build_plan(_arms(tmp_path), _cases(), seed=20261120)
    assert again["plan_sha256"] == plan["plan_sha256"]
    for slot in range(6):
        cases = {tuple(r["cases"]) for r in plan["runs"] if r["slot"] == slot}
        assert len(cases) == 1  # same case order for the three arms of a slot
    components = plan["arms"]["C"]["components"]
    assert components["patch_apply_policy"] == "safe-v2"
    assert plan["arms"]["A"]["system_version"]["verification"] == "fail-closed-v1"


def test_arms_may_differ_only_in_components(tmp_path: Path) -> None:
    arms = _arms(tmp_path)
    broken = [arms[0], Arm("B", _config("B", tmp_path, repetitions=3, order_seed=8), "x"), arms[2]]
    with pytest.raises(AblationPlanError, match="order_seed"):
        check_arms(broken)
    with pytest.raises(AblationPlanError, match="A, B, C"):
        check_arms([arms[1], arms[0], arms[2]])
    with pytest.raises(AblationPlanError, match="own experiment run id"):
        check_arms([arms[0], Arm("B", arms[1].config, arms[0].run_id), arms[2]])
    blocked = [Arm(a.label, _config(a.label, tmp_path, order="blocked"), a.run_id) for a in arms]
    with pytest.raises(AblationPlanError, match="model_blocks"):
        check_arms(blocked)


def _tree_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(path.relative_to(root).as_posix().encode() + path.read_bytes())
    return digest.hexdigest()


@requires_git
def test_orchestration_runs_blocks_in_plan_order_and_resumes(tmp_path: Path) -> None:
    output = tmp_path / "out"
    arms = _arms(output)
    plan = build_plan(arms, _cases(), seed=20261120)
    benchmark_before = _tree_digest(ROOT / "benchmark" / "v1")

    def factory(config: ExperimentConfig) -> BenchmarkExecutor:
        return BenchmarkExecutor(config, output_dir=output, gpu_probe=lambda: (None, "n/a"))

    runner = AblationRunner(plan, arms, output_dir=output, executor_factory=factory)
    first = runner.run(max_block_runs=4)
    assert first.stopped
    assert first.stop_reason == "max_block_runs"
    assert first.executed_runs == [0, 1, 2, 3]
    done = {
        label: {t for t, s in runner.statuses(label).items() if s == "COMPLETED"} for label in "ABC"
    }
    expected: dict[str, set[str]] = {label: set() for label in "ABC"}
    for run in plan["runs"][:4]:
        expected[run["arm"]].update(run["trial_ids"])
    assert done == expected  # exactly the first four block runs, nothing else

    second = AblationRunner(plan, arms, output_dir=output, executor_factory=factory).run()
    assert not second.stopped
    assert second.skipped_runs == [0, 1, 2, 3]
    assert second.executed_runs == list(range(4, 18))
    for label in "ABC":
        statuses = runner.statuses(label)
        assert len(statuses) == 18
        assert set(statuses.values()) == {"COMPLETED"}
    # only the per-arm experiment directories were written; benchmark data unchanged
    assert sorted(p.name for p in output.iterdir()) == ["abl-a-1", "abl-b-1", "abl-c-1"]
    assert _tree_digest(ROOT / "benchmark" / "v1") == benchmark_before


def test_runner_refuses_a_modified_plan_or_config(tmp_path: Path) -> None:
    arms = _arms(tmp_path)
    plan = build_plan(arms, _cases(), seed=1)
    tampered = {**plan, "seed": 2}
    with pytest.raises(AblationPlanError, match="plan hash"):
        AblationRunner(tampered, arms, output_dir=tmp_path, executor_factory=lambda c: None)
    changed = [
        arms[0],
        arms[1],
        Arm("C", _config("C", tmp_path, patch_apply_policy="exact-v1"), arms[2].run_id),
    ]
    with pytest.raises(AblationPlanError, match="differs from the frozen plan"):
        AblationRunner(plan, changed, output_dir=tmp_path, executor_factory=lambda c: None)


@dataclass
class _Result:
    stop_reason: str | None = None


class _Wrapped:
    """A real executor whose run is tampered with: one trial too many, or a guard stop."""

    def __init__(
        self, inner: BenchmarkExecutor, *, overrun: bool = False, stop: str | None = None
    ) -> None:
        self.inner, self.overrun, self.stop = inner, overrun, stop

    def run(self, **kw: Any) -> _Result:
        if self.overrun:
            kw["max_trials"] += 1
        if self.stop:
            kw["max_trials"] = 1
        self.inner.run(**kw)
        return _Result(stop_reason=self.stop)


@requires_git
def test_out_of_block_execution_and_guards_stop_the_orchestration(tmp_path: Path) -> None:
    out_a, out_b = tmp_path / "o", tmp_path / "g"
    arms_a, arms_b = _arms(out_a), _arms(out_b)
    plan_a = build_plan(arms_a, _cases(), seed=3)
    plan_b = build_plan(arms_b, _cases(), seed=3)

    def overrunning(config: ExperimentConfig) -> _Wrapped:
        return _Wrapped(
            BenchmarkExecutor(config, output_dir=out_a, gpu_probe=lambda: (None, "n/a")),
            overrun=True,
        )

    summary = AblationRunner(plan_a, arms_a, output_dir=out_a, executor_factory=overrunning).run()
    assert summary.stopped
    assert summary.stop_reason == "executed_outside_block"

    def guarded(config: ExperimentConfig) -> _Wrapped:
        return _Wrapped(
            BenchmarkExecutor(config, output_dir=out_b, gpu_probe=lambda: (None, "n/a")),
            stop="memory_guard",
        )

    summary = AblationRunner(plan_b, arms_b, output_dir=out_b, executor_factory=guarded).run()
    assert summary.stopped
    assert summary.stop_reason == "memory_guard"
    assert summary.executed_runs == [0]


def _row(case: str, model: str, rep: int, success: bool, *, supported: bool = True) -> TrialRow:
    return TrialRow(
        trial_id=f"{case}-{model}-{rep}",
        case_id=case,
        category="X",
        supported=supported,
        model_key=model,
        model=model,
        model_digest=None,
        feedback="retry_no_feedback",
        max_attempts=3,
        patch_format="block_replacement",
        repetition=rep,
        seed=42,
        status="COMPLETED",
        outcome_class="verified" if success else "failed",
        success=success,
        first_attempt_success=success,
        attempts_used=1,
        attempts_to_success=1 if success else None,
        run_id="r",
        trial_ms=1000,
        total_repair_ms=900,
        strict_eligible=True,
    )


def test_pre_registered_analysis_on_synthetic_rows() -> None:
    cases = [f"p{p}-c{c}" for p in range(4) for c in range(2)]
    project_of = {c: c.split("-")[0] for c in cases}

    def arm(rate: dict[str, bool]) -> list[TrialRow]:
        return [_row(c, m, r, rate[c]) for c in cases for m in ("3b", "7b") for r in range(3)]

    a = arm(dict.fromkeys(cases, False))
    b = arm({c: c.endswith("c0") for c in cases})
    c_rows = [*arm(dict.fromkeys(cases, True)), _row("u1", "3b", 0, False, supported=False)]
    result = analyse_ablation({"A": a, "B": b, "C": c_rows}, {**project_of, "u1": "p9"})
    primary = result["primary_e2e_rsr"]
    assert primary["B-A"]["estimate"] == 0.5
    assert primary["C-B"]["estimate"] == 0.5
    assert primary["B-A"]["projects"] == 4
    assert primary["B-A"]["cases_better"] == 4
    assert primary["B-A"]["cases_worse"] == 0
    low, high = primary["B-A"]["ci95_project_bootstrap"]
    assert low <= 0.5 <= high
    assert primary["B-A"]["p_holm"] >= primary["B-A"]["p_project_sign_flip"]
    assert result["arms"]["C"]["unsupported_trials"] == 1
    assert result["arms"]["C"]["unsupported_verified"] == 0
    assert result["arms"]["A"]["e2e_rsr_case_mean"] == 0.0
    assert set(result["secondary"]["per_model_e2e_rsr"]) == {"3b", "7b"}
    assert "not evidence of equivalence" in result["note"]
