"""FAZ 8C-2D-1: automatic difference checks between the r2 and r3 experiment configurations, the
frozen r3 plans and the untouched earlier configurations (no execution, no model call)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from app.benchmark.ablation import Arm, check_arms, plan_checks, plan_sha256
from app.benchmark.config import ExperimentConfig, expand, load_config, schedule, schedule_sha256
from app.benchmark.dataset import load_benchmark

ROOT = Path(__file__).resolve().parents[2]
CONFIGS = ROOT / "experiments" / "configs"
PLAN_R3 = ROOT / "experiments" / "plans" / "shpa-v2-ablation-r3"
PILOT_R3 = ROOT / "experiments" / "plans" / "shpa-v2-pilot-r3"
# frozen earlier configurations: their hashes must never change
FROZEN = {
    "shpa-v2-a-r2": "38268bf13e8d", "shpa-v2-b-r2": "0fbc44602d57", "shpa-v2-c-r2": "7a23f0006489",
    "shpa-v2-pilot-a": "5b1df892d0b0", "shpa-v2-pilot-b": "5fde744d", "shpa-v2-pilot-c": "d95081e5",
    "validation-v1": "a5ecd495c0d5",
}  # fmt: skip
COMMON_R3 = {"name", "description", "memory_guard", "patch_marker_escape", "prompt_diagnostics"}
R3_DELTA = {  # model_dump fields in which r3 differs from r2, per arm
    "a": COMMON_R3,
    "b": COMMON_R3 | {"context_builder"},
    "c": COMMON_R3 | {"context_builder", "analysis_validation"},
}
SYSTEM_DELTA = {  # system_version entries that change (or appear) from r2 to r3
    "a": {"patch_marker_escape", "prompt_diagnostics", "memory_guard"},
    "b": {"patch_marker_escape", "prompt_diagnostics", "memory_guard", "context_builder",
          "context_builder_settings"},
    "c": {"patch_marker_escape", "prompt_diagnostics", "memory_guard", "context_builder",
          "context_builder_settings", "analysis_validation"},
}  # fmt: skip


def _dump(config: ExperimentConfig) -> dict[str, Any]:
    return config.model_dump(mode="json")


def _diff(a: dict[str, Any], b: dict[str, Any]) -> set[str]:
    return {k for k in set(a) | set(b) if a.get(k) != b.get(k)}


@pytest.mark.parametrize("name", sorted(FROZEN))
def test_earlier_configurations_keep_their_hash(name: str) -> None:
    assert load_config(CONFIGS / f"{name}.yaml").sha256().startswith(FROZEN[name])


@pytest.mark.parametrize("arm", "abc")
def test_r3_differs_from_r2_only_in_the_declared_fields(arm: str) -> None:
    r2 = load_config(CONFIGS / f"shpa-v2-{arm}-r2.yaml")
    r3 = load_config(CONFIGS / f"shpa-v2-{arm}-r3.yaml")
    assert _diff(_dump(r2), _dump(r3)) == R3_DELTA[arm]
    assert r3.memory_guard is not None
    assert r2.memory_guard is not None
    guard2, guard3 = r2.memory_guard.model_dump(), r3.memory_guard.model_dump()
    assert _diff(guard2, guard3) == {"version"}  # thresholds and re-reads unchanged
    assert guard3["version"] == "memory-guard-v2"
    assert (r3.patch_marker_escape, r3.prompt_diagnostics) == ("reversible-v2", True)
    sv2, sv3 = r2.system_version(), r3.system_version()
    assert _diff(sv2, sv3) == SYSTEM_DELTA[arm]
    assert r2.sha256() != r3.sha256()


@pytest.mark.parametrize("arm", "abc")
def test_pilot_r3_applies_the_same_delta_to_the_pilot(arm: str) -> None:
    pilot = load_config(CONFIGS / f"shpa-v2-pilot-{arm}.yaml")
    pilot_r3 = load_config(CONFIGS / f"shpa-v2-pilot-{arm}-r3.yaml")
    assert _diff(_dump(pilot), _dump(pilot_r3)) == R3_DELTA[arm]
    assert pilot_r3.benchmark == "benchmark/validation-v1"  # development cases only
    main = load_config(CONFIGS / f"shpa-v2-{arm}-r3.yaml")
    shared = R3_DELTA[arm] - {"name", "description"}
    assert {k: _dump(pilot_r3)[k] for k in shared} == {k: _dump(main)[k] for k in shared}


def test_r3_arms_differ_only_in_component_fields_and_by_design() -> None:
    arms = [Arm(a.upper(), load_config(CONFIGS / f"shpa-v2-{a}-r3.yaml"), f"r3-{a}") for a in "abc"]
    recorded = check_arms(arms)  # raises if anything outside the component fields differs
    a, b, c = (recorded[x]["components"] for x in "ABC")
    assert (a["context_builder"], b["context_builder"], c["context_builder"]) == ("v2", "v4", "v4")
    assert "analysis_validation" not in a
    assert "analysis_validation" not in b
    assert c["analysis_validation"] == "analysis-validation-v3"
    assert (a["patch_apply_policy"], b["patch_apply_policy"], c["patch_apply_policy"]) == (
        "exact-v1", "exact-v1", "safe-v2",
    )  # fmt: skip


def test_frozen_r3_plan_and_r3_pilot() -> None:
    plan = json.loads((PLAN_R3 / "plan.json").read_bytes())
    design = {k: plan[k] for k in ("design", "seed", "arms", "slots", "runs", "checks")}
    assert plan["plan_sha256"] == plan_sha256(design)
    assert plan_checks(design) == plan["checks"]
    assert plan["checks"]["trials"] == 936
    r2 = json.loads((ROOT / "experiments/plans/shpa-v2-ablation-r2/plan.json").read_bytes())
    assert plan["slots"] == r2["slots"]  # same design and seed as r2
    assert plan["benchmark"] == r2["benchmark"]
    for label in "ABC":
        config = load_config(ROOT / plan["config_files"][label])
        assert config.sha256() == plan["arms"][label]["config_sha256"]
    benchmark = load_benchmark(ROOT / "benchmark" / "validation-v1")
    total = 0
    for arm in "abc":
        config = load_config(CONFIGS / f"shpa-v2-pilot-{arm}-r3.yaml")
        frozen = json.loads((PILOT_R3 / arm / "plan.json").read_bytes())
        rows = schedule(expand(config, config.cases.select(benchmark.cases),
                               f"shpa-v2-pilot-{arm}-r3-1"))  # fmt: skip
        assert rows == json.loads((PILOT_R3 / arm / "schedule.json").read_bytes())
        assert schedule_sha256(rows) == frozen["schedule_sha256"]
        total += len(rows)
    assert total == 30
    precheck = json.loads((PILOT_R3 / "precheck.json").read_bytes())
    assert precheck["passed"] is True
    assert precheck["llm_calls_made"] == 0


@pytest.mark.parametrize(
    "directory",
    [
        "experiments/plans/shpa-v2-ablation-r3",
        "experiments/plans/shpa-v2-pilot-r3",
        "experiments/context-eval/context-v4-eval-1",
        "experiments/errata/shpa-v2-pilot-1-e3",
    ],
)
def test_faz8c2d1_records_are_checksummed(directory: str) -> None:
    root = ROOT / directory
    names = []
    for entry in (root / "SHA256SUMS").read_text("utf-8").splitlines():
        digest, name = entry.split(maxsplit=1)
        name = name.lstrip("*")
        assert hashlib.sha256((root / name).read_bytes()).hexdigest() == digest, name
        names.append(name)
    listed = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    assert set(names) == listed - {"SHA256SUMS"}
