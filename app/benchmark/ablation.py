"""SHPA-v2 A/B/C ablation: balanced block plan, resumable orchestration, pre-registered analysis.

Design ``abc-latin-blocks-v1`` (FAZ 8C-2A; frozen before any model run):

* Every arm (A, B, C) is an ordinary ``ExperimentConfig`` with ``order: model_blocks``; arms
  differ ONLY in system-component fields (``ARM_FIELDS``). Each arm therefore has the same six
  blocks (model pattern A B B A A B of ``model-blocks-v1``; block = one model x one repetition x
  all cases, same case order in every arm because the order seed is shared).
* Block slot k (k = 0..5) runs block k of all three arms back to back, in the order of one of the
  three cyclic families A-B-C, B-C-A, C-A-B. Each model has three slots; within a model each
  family is used exactly once (seeded permutation), so every arm is in every within-slot
  position exactly once per model and twice overall.
* Execution: 18 block runs. Each run executes exactly the pending trials of one arm's block with
  the ordinary resumable ``BenchmarkExecutor`` (own directory and database per arm); before and
  after every run the orchestrator checks that exactly that block's trials were executed and in
  order. Guards (memory, infrastructure, model isolation) stop the orchestration; it resumes
  where it stopped.

Analysis ``ablation-analysis-v1``: the CASE is the unit (mean over models x repetitions); the
primary contrasts B-A and C-B use E2E RSR, a project-cluster bootstrap 95% CI (10 000 resamples,
seed 20261121) and a project-level sign-flip permutation test; Holm over the two primary tests.
"""

from __future__ import annotations

import hashlib
import json
import random
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from statistics import mean
from typing import Any

from app.benchmark.config import (
    MODEL_BLOCK_PATTERN,
    ExperimentConfig,
    expand,
    schedule,
    schedule_sha256,
)
from app.benchmark.dataset import BenchmarkCase
from app.benchmark.metrics import TrialRow
from app.benchmark.stats import cluster_bootstrap_mean, holm, sign_flip_test
from app.domain.enums import TrialStatus
from app.infrastructure.database.engine import Database
from app.infrastructure.database.repositories import BenchmarkTrialRepository

ABLATION_DESIGN = "abc-latin-blocks-v1"
ANALYSIS_VERSION = "ablation-analysis-v1"
ARMS = ("A", "B", "C")
FAMILIES: tuple[tuple[str, str, str], ...] = (("A", "B", "C"), ("B", "C", "A"), ("C", "A", "B"))
# Fields in which the arms may differ (system components); everything else must be identical.
ARM_FIELDS = frozenset(
    {
        "name",
        "description",
        "context_builder",
        "context_max_tokens",
        "prompt_budget",
        "analysis_prompt_version",
        "patch_apply_policy",
        "analysis_validation",  # FAZ 8C-2D-1 (r3)
    }
)
# Component fields added later are left out of ``components`` while at their default, so the
# components recorded in earlier frozen plans (r2) are reproduced unchanged.
LATER_COMPONENT_DEFAULTS: dict[str, object] = {"analysis_validation": None}
DONE = {TrialStatus.COMPLETED.value, TrialStatus.ERROR.value, TrialStatus.SKIPPED.value}
DB_NAME = "experiment.db"
BOOTSTRAP_ITERATIONS = 10_000
BOOTSTRAP_SEED = 20261121
PRIMARY = (("B", "A"), ("C", "B"))


class AblationPlanError(ValueError):
    """The arms or the plan violate the design."""


@dataclass(frozen=True, slots=True)
class Arm:
    label: str
    config: ExperimentConfig
    run_id: str


def check_arms(arms: Sequence[Arm]) -> dict[str, Any]:
    """Arms must be A, B, C, use model_blocks and differ only in component fields."""
    if [a.label for a in arms] != list(ARMS):
        raise AblationPlanError("arms must be exactly A, B, C in this order")
    if len({a.run_id for a in arms}) != len(arms):
        raise AblationPlanError("each arm needs its own experiment run id")
    for arm in arms:
        if arm.config.order != "model_blocks":
            raise AblationPlanError(f"arm {arm.label}: order must be model_blocks")
    base = {k: v for k, v in arms[0].config.model_dump(mode="json").items() if k not in ARM_FIELDS}
    for arm in arms[1:]:
        other = {k: v for k, v in arm.config.model_dump(mode="json").items() if k not in ARM_FIELDS}
        if other != base:
            keys = sorted(k for k in set(base) | set(other) if base.get(k) != other.get(k))
            raise AblationPlanError(f"arm {arm.label} differs outside component fields: {keys}")
    return {
        arm.label: {
            "config_sha256": arm.config.sha256(),
            "system_version": arm.config.system_version(),
            "components": {
                k: v
                for k, v in arm.config.model_dump(mode="json").items()
                if k in ARM_FIELDS - {"name", "description"}
                and not (k in LATER_COMPONENT_DEFAULTS and v == LATER_COMPONENT_DEFAULTS[k])
            },
        }
        for arm in arms
    }


def build_plan(arms: Sequence[Arm], cases: list[BenchmarkCase], *, seed: int) -> dict[str, Any]:
    """The frozen block plan (deterministic for arms, cases and seed)."""
    arm_info = check_arms(arms)
    blocks: dict[str, dict[int, list[Any]]] = {}
    schedules: dict[str, str] = {}
    for arm in arms:
        planned = expand(arm.config, cases, arm.run_id)
        schedules[arm.label] = schedule_sha256(schedule(planned))
        grouped: dict[int, list[Any]] = defaultdict(list)
        for trial in planned:
            assert trial.block is not None  # noqa: S101 - model_blocks always sets it
            grouped[trial.block].append(trial)
        blocks[arm.label] = grouped
    slots = len(MODEL_BLOCK_PATTERN)
    for k in range(slots):
        shapes = {
            label: [(t.model.key, t.repetition, t.case.case_id) for t in blocks[label][k]]
            for label in ARMS
        }
        if len({json.dumps(s) for s in shapes.values()}) != 1:
            raise AblationPlanError(f"block {k}: arms do not share model, repetition and cases")
    models = [blocks["A"][k][0].model.key for k in range(slots)]
    rng = random.Random(seed)  # noqa: S311 - experimental design, not security
    family_of: dict[int, tuple[str, str, str]] = {}
    for model in dict.fromkeys(models):
        own = [k for k in range(slots) if models[k] == model]
        if len(own) != len(FAMILIES):
            raise AblationPlanError("each model needs exactly three block slots")
        families = list(FAMILIES)
        rng.shuffle(families)
        family_of.update(dict(zip(own, families, strict=True)))
    runs: list[dict[str, Any]] = []
    for k in range(slots):
        for position, label in enumerate(family_of[k]):
            trials = blocks[label][k]
            run_id = next(a.run_id for a in arms if a.label == label)
            runs.append(
                {
                    "index": len(runs),
                    "slot": k,
                    "position_in_slot": position,
                    "arm": label,
                    "run_id": run_id,
                    "block": k,
                    "model_key": trials[0].model.key,
                    "repetition": trials[0].repetition,
                    "cases": [t.case.case_id for t in trials],
                    "trial_ids": [t.trial_id for t in trials],
                }
            )
    plan: dict[str, Any] = {
        "design": ABLATION_DESIGN,
        "seed": seed,
        "arms": {
            a.label: {
                **arm_info[a.label],
                "run_id": a.run_id,
                "schedule_sha256": schedules[a.label],
            }
            for a in arms
        },
        "slots": [
            {"slot": k, "model_key": models[k], "family": "".join(family_of[k])}
            for k in range(slots)
        ],
        "runs": runs,
    }
    plan["checks"] = plan_checks(plan)
    plan["plan_sha256"] = plan_sha256(plan)
    return plan


def plan_checks(plan: Mapping[str, Any]) -> dict[str, Any]:
    runs = plan["runs"]
    position: dict[str, list[int]] = defaultdict(list)
    per_model: dict[tuple[str, str], list[int]] = defaultdict(list)
    for run in runs:
        position[run["arm"]].append(run["position_in_slot"])
        per_model[(run["arm"], run["model_key"])].append(run["position_in_slot"])
    trial_ids = [t for run in runs for t in run["trial_ids"]]
    cases_per_arm = {
        label: sorted(
            {
                (r["model_key"], r["repetition"], c)
                for r in runs
                if r["arm"] == label
                for c in r["cases"]
            }
        )
        for label in ARMS
    }
    return {
        "block_runs": len(runs),
        "trials": len(trial_ids),
        "trials_unique": len(set(trial_ids)) == len(trial_ids),
        "positions_per_arm": {k: sorted(v) for k, v in sorted(position.items())},
        "each_arm_once_per_position_per_model": all(
            sorted(v) == [0, 1, 2] for v in per_model.values()
        ),
        "same_units_in_every_arm": len({json.dumps(v) for v in cases_per_arm.values()}) == 1,
        "blocks_in_order_per_arm": all(
            [r["block"] for r in runs if r["arm"] == label]
            == sorted(r["block"] for r in runs if r["arm"] == label)
            for label in ARMS
        ),
    }


def plan_sha256(plan: Mapping[str, Any]) -> str:
    body = {k: v for k, v in plan.items() if k != "plan_sha256"}
    return hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


# ------------------------------------------------------------------ orchestration
@dataclass(slots=True)
class OrchestrationSummary:
    executed_runs: list[int] = field(default_factory=list)
    skipped_runs: list[int] = field(default_factory=list)
    stopped: bool = False
    stop_reason: str | None = None


class AblationRunner:
    """Runs the frozen plan block by block with one ordinary executor per arm."""

    def __init__(
        self,
        plan: Mapping[str, Any],
        arms: Sequence[Arm],
        *,
        output_dir: Path,
        executor_factory: Callable[[ExperimentConfig], Any],
    ) -> None:
        if plan_sha256(plan) != plan.get("plan_sha256"):
            raise AblationPlanError("plan hash mismatch (plan was modified)")
        check_arms(arms)
        for arm in arms:
            frozen = plan["arms"][arm.label]
            if arm.config.sha256() != frozen["config_sha256"] or arm.run_id != frozen["run_id"]:
                raise AblationPlanError(f"arm {arm.label} differs from the frozen plan")
        self._plan = plan
        self._arms = {a.label: a for a in arms}
        self._output = output_dir
        self._factory = executor_factory

    def statuses(self, label: str) -> dict[str, str]:
        arm = self._arms[label]
        path = self._output / arm.run_id / DB_NAME
        if not path.exists():
            return {}
        db = Database(f"sqlite:///{path.as_posix()}")
        try:
            with db.session() as session:
                return {
                    t.id: str(t.status)
                    for t in BenchmarkTrialRepository(session).list_for_experiment(arm.run_id)
                }
        finally:
            db.dispose()

    def run(self, *, max_block_runs: int | None = None) -> OrchestrationSummary:
        summary = OrchestrationSummary()
        for run in self._plan["runs"]:
            label = run["arm"]
            status = self.statuses(label)
            pending = [t for t in run["trial_ids"] if status.get(t) not in DONE]
            if not pending:
                summary.skipped_runs.append(run["index"])
                continue
            if max_block_runs is not None and len(summary.executed_runs) >= max_block_runs:
                summary.stopped, summary.stop_reason = True, "max_block_runs"
                break
            earlier = [
                r for r in self._plan["runs"] if r["arm"] == label and r["block"] < run["block"]
            ]
            if any(status.get(t) not in DONE for r in earlier for t in r["trial_ids"]):
                summary.stopped, summary.stop_reason = True, "earlier_block_incomplete"
                break
            arm = self._arms[label]
            resume = (self._output / arm.run_id / DB_NAME).exists()
            result = self._factory(arm.config).run(
                experiment_run_id=arm.run_id,
                resume=resume,
                max_trials=len(pending),
                expected_schedule_sha256=self._plan["arms"][label]["schedule_sha256"],
            )
            after = self.statuses(label)
            executed = [t for t, s in after.items() if s in DONE and status.get(t) not in DONE]
            if set(executed) != set(pending[: len(executed)]):
                # something other than the next trials of exactly this block was executed
                summary.stopped, summary.stop_reason = True, "executed_outside_block"
                break
            summary.executed_runs.append(run["index"])
            if getattr(result, "stop_reason", None):
                summary.stopped, summary.stop_reason = True, str(result.stop_reason)
                break
            if len(executed) < len(pending):
                summary.stopped, summary.stop_reason = True, "block_incomplete"
                break
        return summary


# ------------------------------------------------------------------ analysis
def _round(value: float | None, digits: int = 4) -> float | None:
    return None if value is None else round(value, digits)


def _case_means(
    rows: Sequence[TrialRow], value: Callable[[TrialRow], float | None]
) -> dict[str, float]:
    by_case: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        v = value(row)
        if v is not None:
            by_case[row.case_id].append(float(v))
    return {case: mean(vs) for case, vs in by_case.items() if vs}


def arm_summary(rows: Sequence[TrialRow]) -> dict[str, Any]:
    supported = [r for r in rows if r.supported]
    unsupported = [r for r in rows if not r.supported]
    tokens = [
        (r.input_tokens or 0) + (r.output_tokens or 0)
        for r in supported
        if r.input_tokens is not None and r.output_tokens is not None
    ]
    successes = [r for r in supported if r.success]
    eligible = [r for r in supported if r.strict_eligible]
    trial_s = [r.trial_ms / 1000 for r in supported if r.trial_ms is not None]
    return {
        "trials_supported": len(supported),
        "e2e_rsr_trials": _round(len(successes) / len(supported)) if supported else None,
        "e2e_rsr_case_mean": _round(mean(_case_means(supported, lambda r: r.success).values()))
        if supported
        else None,
        "first_attempt_successes": sum(r.first_attempt_success for r in supported),
        "strict_rsr": {"numerator": sum(r.success for r in eligible), "denominator": len(eligible)},
        "patch_steps": sum(r.patch_steps for r in supported),
        "schema_valid_patch_steps": sum(r.schema_valid_steps for r in supported),
        "applied_patch_steps": sum(r.applied_steps for r in supported),
        "regressions": sum(r.regressions for r in supported),
        "llm_calls": sum(r.llm_calls for r in supported),
        "llm_failed_calls": sum(r.llm_failed_calls or 0 for r in supported),
        "llm_http_requests": sum(r.llm_http_requests or 0 for r in supported),
        "llm_http_retries": sum(r.llm_http_retries or 0 for r in supported),
        "tokens_total": sum(tokens) if tokens else None,
        "trial_s_mean": _round(mean(trial_s), 1) if trial_s else None,
        "trial_s_per_success": _round(sum(trial_s) / len(successes), 1) if successes else None,
        "tokens_per_success": _round(sum(tokens) / len(successes), 1)
        if successes and tokens
        else None,
        "peak_container_memory_mib_max": max(
            (
                r.peak_container_memory_bytes / 2**20
                for r in supported
                if r.peak_container_memory_bytes
            ),
            default=None,
        ),
        "llm_vram_mib_max": max(
            (r.llm_vram_bytes / 2**20 for r in supported if r.llm_vram_bytes), default=None
        ),
        "outcome_classes": dict(
            sorted(
                {
                    c: sum(1 for r in supported if r.outcome_class == c)
                    for c in {r.outcome_class for r in supported}
                }.items()
            )
        ),
        "unsupported_trials": len(unsupported),
        "unsupported_verified": sum(r.success for r in unsupported),  # must be 0 (safe refusal)
    }


def contrast(
    rows_a: Sequence[TrialRow],
    rows_b: Sequence[TrialRow],
    project_of: Mapping[str, str],
    *,
    value: Callable[[TrialRow], float | None] = lambda r: float(r.success),
) -> dict[str, Any]:
    """``b - a`` over supported cases present in both arms (case = mean over models x reps)."""
    a = _case_means([r for r in rows_a if r.supported], value)
    b = _case_means([r for r in rows_b if r.supported], value)
    cases = sorted(set(a) & set(b))
    diffs = {c: b[c] - a[c] for c in cases}
    by_project: dict[str, list[float]] = defaultdict(list)
    for case, d in diffs.items():
        by_project[project_of[case]].append(d)
    project_means = [mean(v) for v in by_project.values()]
    low, high = cluster_bootstrap_mean(
        by_project, iterations=BOOTSTRAP_ITERATIONS, seed=BOOTSTRAP_SEED
    )
    p_project, method = sign_flip_test(project_means, seed=BOOTSTRAP_SEED)
    p_case, case_method = sign_flip_test(list(diffs.values()), seed=BOOTSTRAP_SEED)
    return {
        "cases": len(cases),
        "projects": len(by_project),
        "estimate": _round(mean(diffs.values())) if diffs else None,
        "ci95_project_bootstrap": [low, high],
        "p_project_sign_flip": _round(p_project, 6),
        "p_project_method": method,
        "p_case_sign_flip_secondary": _round(p_case, 6),
        "p_case_method": case_method,
        "cases_better": sum(1 for d in diffs.values() if d > 0),
        "cases_worse": sum(1 for d in diffs.values() if d < 0),
        "cases_equal": sum(1 for d in diffs.values() if d == 0),
    }


def analyse_ablation(
    rows: Mapping[str, Sequence[TrialRow]], project_of: Mapping[str, str]
) -> dict[str, Any]:
    """Pre-registered analysis; non-significance is never read as equivalence."""
    primary = {f"{x}-{y}": contrast(rows[y], rows[x], project_of) for x, y in PRIMARY}
    adjusted = holm({k: v["p_project_sign_flip"] for k, v in primary.items()})
    for key, value in primary.items():
        value["p_holm"] = adjusted[key]
    models = sorted({r.model_key for rs in rows.values() for r in rs})
    per_model = {
        model: {
            f"{x}-{y}": contrast(
                [r for r in rows[y] if r.model_key == model],
                [r for r in rows[x] if r.model_key == model],
                project_of,
            )
            for x, y in PRIMARY
        }
        for model in models
    }
    model_contrast = {}
    if len(models) == 2:
        first, second = models
        for label, arm_rows in rows.items():
            model_contrast[label] = contrast(
                [r for r in arm_rows if r.model_key == first],
                [r for r in arm_rows if r.model_key == second],
                project_of,
            )
    first_attempt = {
        f"{x}-{y}": contrast(
            rows[y], rows[x], project_of, value=lambda r: float(r.first_attempt_success)
        )
        for x, y in PRIMARY
    }
    return {
        "analysis": ANALYSIS_VERSION,
        "arms": {label: arm_summary(rs) for label, rs in rows.items()},
        "primary_e2e_rsr": primary,
        "secondary": {
            "per_model_e2e_rsr": per_model,
            "model_contrast_within_arm": {
                "contrast": f"{models[-1]} - {models[0]}" if models else None,
                **model_contrast,
            },
            "first_attempt_success": first_attempt,
        },
        "note": "Holm over the two primary tests only; secondary results are unadjusted and "
        "descriptive. A non-significant difference is not evidence of equivalence.",
    }
