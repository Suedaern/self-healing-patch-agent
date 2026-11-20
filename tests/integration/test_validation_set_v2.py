"""FAZ 8C-2A: the frozen independent benchmark (validation-v2), its selection record, the frozen
A/B/C ablation plan, the pilot configurations and the cost estimate.

No execution and no model call: the Docker checks are recorded in
experiments/validation-set/validation-v2/ and re-run with
``scripts/validate_benchmark.py --root benchmark/validation-v2 --execute docker``.
"""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from app.benchmark.ablation import ARM_FIELDS, Arm, check_arms, plan_checks, plan_sha256
from app.benchmark.config import expand, load_config, schedule, schedule_sha256
from app.benchmark.dataset import _target_test_exists, load_benchmark
from app.domain.enums import ErrorType

ROOT = Path(__file__).resolve().parents[2]
VALIDATION = ROOT / "benchmark" / "validation-v2"
RECORD = ROOT / "experiments" / "validation-set" / "validation-v2"
PLAN = ROOT / "experiments" / "plans" / "shpa-v2-ablation"
CONFIGS = ROOT / "experiments" / "configs"
MANIFEST_SHA256 = "175277cf45d514346999382532db081d706ff78ecbf22413857c4c9c4f7b7c0e"
PLAN_SHA256 = "0120ae3892100c426b3b7a198f777dea8834a80cd425f3dcc721370a0e0d9ce8"
CONFIG_SHA256 = {
    "A": "5366c7333149c3cbd2e477d07ec4fbf727929d4c213af4d3be502d066989d3c5",
    "B": "c375839ec90656ad1ae7024ec4b365b7f644c41c8ced8d81e5516f3c02fc9825",
    "C": "bc34901d2bbafb25ca6f7f824a6fbc7e188765034e5d0d62504ea8270a0b6992",
}
SUPPORTED_PER_PROJECT = {
    "mistune": 5, "tinydb": 5, "xmltodict": 5, "multipart": 4, "pathspec": 3, "pyasn1": 1,
    "tabulate": 1,
}  # fmt: skip
EARLIER_PROJECTS = {"boltons", "docstring_parser", "parse", "schema"}
FROZEN_COMMIT = "7113650"


@pytest.fixture(scope="module")
def validation():  # type: ignore[no-untyped-def]
    return load_benchmark(VALIDATION)


def _provenance(case: Any) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((case.directory / "provenance.json").read_bytes())
    return data


def _checksums_hold(directory: Path) -> list[str]:
    entries = (directory / "SHA256SUMS").read_bytes().decode().splitlines()
    assert entries
    names = []
    for entry in entries:
        digest, filename = entry.split(maxsplit=1)
        name = filename.lstrip("*")
        assert hashlib.sha256((directory / name).read_bytes()).hexdigest() == digest, name
        names.append(name)
    return names


def test_validation_v2_is_frozen_and_matches_the_reported_distribution(validation) -> None:  # type: ignore[no-untyped-def]
    assert (validation.name, validation.version) == ("shpa-validation", "2.0.0")
    assert validation.sha256 == MANIFEST_SHA256
    assert hashlib.sha256((VALIDATION / "manifest.json").read_bytes()).hexdigest() == (
        MANIFEST_SHA256
    )
    supported: dict[str, int] = {}
    unsupported: dict[str, int] = {}
    for case in validation.cases:
        project = _provenance(case)["project"]
        target = supported if case.meta.supported else unsupported
        target[project] = target.get(project, 0) + 1
        if case.meta.supported:
            assert case.meta.category is ErrorType.PYTEST_ASSERTION_FAILURE
        else:
            assert case.meta.category is ErrorType.UNKNOWN
            assert case.meta.out_of_scope_reason
    assert supported == SUPPORTED_PER_PROJECT  # 24 cases, 7 projects: below the floor (B.2)
    assert sum(unsupported.values()) == 11
    assert max(unsupported.values()) <= 2  # A.7
    assert not (set(supported) | set(unsupported)) & EARLIER_PROJECTS  # L1
    earlier = {c.case_id for c in load_benchmark(ROOT / "benchmark" / "validation-v1").cases}
    development = {c.case_id for c in load_benchmark(ROOT / "benchmark" / "v1").cases}
    assert not {c.case_id for c in validation.cases} & (earlier | development)


def test_every_v2_case_has_complete_provenance(validation) -> None:  # type: ignore[no-untyped-def]
    for case in validation.cases:
        provenance = _provenance(case)
        source = case.meta.source
        assert source.type == "open_source"
        assert source.commit == provenance["fix_commit"]
        assert len(source.commit) == 40
        assert len(provenance["buggy_parent_commit"]) == 40
        assert provenance["repository_url"].startswith("https://github.com/")
        assert provenance["fix_commit_date"] >= "2024-10-01"  # C1
        assert provenance["runtime_dependencies"] == []
        assert provenance["license"]["spdx"]
        for name in provenance["license"]["stored_as"]:
            assert (case.directory / name).stat().st_size > 0
        assert provenance["family_group"]
        assert case.case_id not in provenance["family_group_members"]
        runs = provenance["execution_checks"]
        statuses = [runs[k]["status"] for k in ("baseline_1", "baseline_2", "fixed_1", "fixed_2")]
        assert statuses == ["FAILED", "FAILED", "PASSED", "PASSED"], case.case_id
        assert runs["baseline_1"]["failing"] == runs["baseline_2"]["failing"]
        for nodeid in runs["baseline_1"]["failing"]:
            assert nodeid.split("[", 1)[0] in case.meta.target_tests
        assert case.reference_files
        assert set(case.reference_files) <= set(case.repo_files)
        if case.meta.supported:
            assert provenance["m_review"]["accepted"] is True


def test_family_groups_are_symmetric(validation) -> None:  # type: ignore[no-untyped-def]
    groups: dict[str, set[str]] = {}
    for case in validation.cases:
        provenance = _provenance(case)
        groups.setdefault(provenance["family_group"], set()).add(provenance["candidate"])
    by_candidate = {_provenance(c)["candidate"]: _provenance(c) for c in validation.cases}
    for members in groups.values():
        for candidate in members:
            assert set(by_candidate[candidate]["family_group_members"]) == members - {candidate}
    assert sorted(len(m) for m in groups.values() if len(m) > 1) == [2, 2, 2, 4]


def test_selection_record_is_checksummed_and_consistent(validation) -> None:  # type: ignore[no-untyped-def]
    names = _checksums_hold(RECORD)
    assert "README.md" in names
    assert "scripts/validate_v2.py.txt" in names
    for name in names:
        data = (RECORD / name).read_bytes()
        assert b"\r\n" not in data
        assert b"AppData" not in data  # no local clone paths
        assert b"scratchpad" not in data
    decisions = json.loads((RECORD / "decisions.json").read_bytes())
    with (RECORD / "decisions.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [r["candidate"] for r in rows] == [d["candidate"] for d in decisions]
    status: dict[str, int] = {}
    for d in decisions:
        status[d["status"]] = status.get(d["status"], 0) + 1
    assert status == {
        "rejected_x": 326,
        "rejected_m": 6,
        "selected_supported": 24,
        "selected_unsupported": 11,
        "unsupported_over_project_cap": 1,
    }
    selected = {d["candidate"] for d in decisions if d["status"].startswith("selected")}
    assert selected == {_provenance(c)["candidate"] for c in validation.cases}
    leakage = json.loads((RECORD / "leakage.json").read_bytes())
    assert set(leakage["L1"]["earlier_projects"]) == EARLIER_PROJECTS
    assert leakage["L1"]["overlap_with_earlier_projects"] == []
    assert leakage["L1"]["names_in_prompts_or_agents"] == []
    assert leakage["L2_max_source_ratio"] < leakage["L2_threshold"]
    assert leakage["L4"]["family_overlap"] == []
    assert leakage["L4"]["case_id_overlap"] == []
    assert leakage["L6_frozen_components_diff_vs_7113650"] == "(empty)"
    official = (RECORD / "official_validation.txt").read_text("utf-8")
    assert MANIFEST_SHA256 in official
    assert "execution checks: 35/35 cases valid" in official


def test_shpa_components_are_unchanged_since_the_frozen_commit() -> None:
    """L6: only the benchmark harness may change in FAZ 8C-2A."""
    git = shutil.which("git")
    if git is None or not (ROOT / ".git").exists():
        pytest.skip("git repository not available")
    known = subprocess.run(  # noqa: S603 - resolved git executable, fixed arguments
        [git, "-C", str(ROOT), "cat-file", "-e", f"{FROZEN_COMMIT}^{{commit}}"],
        capture_output=True,
        check=False,
    )
    if known.returncode != 0:
        pytest.skip("frozen commit not available (shallow clone)")
    diff = subprocess.run(  # noqa: S603 - resolved git executable, fixed arguments
        [
            git,
            "-C",
            str(ROOT),
            "diff",
            "--name-only",
            FROZEN_COMMIT,
            "--",
            "app",
            ":!app/benchmark",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    # FAZ 8C-2A/8C-2B: no change at all. FAZ 8C-2D-1 adds opt-in component versions in exactly
    # these files (docs/faz8c2d1-system-fixes.md); their defaults reproduce the frozen
    # components, which the configuration-hash, system_version, golden and replay tests check.
    faz8c2d1_versioned = {
        "app/agents/analysis_agent.py",  # analysis-validation-v3 selection, shown line ranges
        "app/agents/output_models.py",  # analysis-validation-v3
        "app/agents/patch_agent.py",  # patch marker escape reversible-v2 (rendering)
        "app/experiments/runner.py",  # passes the new versions through
        "app/services/analysis_service.py",  # passes the validation version through
        "app/services/context_builder.py",  # context builder v4 selection, shown_line_ranges
        "app/services/context_builder_v3.py",  # v4 condensed views (v3 path unchanged)
        "app/services/patch_service.py",  # reversible-v2 reversal before matching
        "app/services/patching/models.py",  # marker_escape_invalid, proposal.marker_escape
        "app/services/patching/marker_escape.py",  # new module
    }
    changed = set(diff.stdout.split())
    assert changed <= faz8c2d1_versioned, sorted(changed - faz8c2d1_versioned)


def _arms() -> list[Arm]:
    plan = json.loads((PLAN / "plan.json").read_bytes())
    return [Arm(label, load_config(ROOT / plan["config_files"][label]),
                plan["arms"][label]["run_id"]) for label in "ABC"]  # fmt: skip


def test_frozen_ablation_plan_matches_configurations_and_benchmark() -> None:
    _checksums_hold(PLAN)
    plan = json.loads((PLAN / "plan.json").read_bytes())
    design = {k: plan[k] for k in ("design", "seed", "arms", "slots", "runs", "checks")}
    assert plan["plan_sha256"] == PLAN_SHA256 == plan_sha256(design)
    assert plan["design"] == "abc-latin-blocks-v1"
    assert plan["analysis"] == "ablation-analysis-v1"
    assert plan_checks(design) == plan["checks"]
    assert plan["checks"]["block_runs"] == 18
    assert plan["checks"]["trials"] == 630
    assert all(v is True for k, v in plan["checks"].items() if isinstance(v, bool))
    arms = _arms()
    recorded = check_arms(arms)  # components are the only difference between the arms
    benchmark = load_benchmark(ROOT / arms[0].config.benchmark)
    assert benchmark.sha256 == MANIFEST_SHA256 == plan["benchmark"]["sha256"]
    for arm in arms:
        entry = plan["arms"][arm.label]
        assert arm.config.sha256() == CONFIG_SHA256[arm.label] == entry["config_sha256"]
        assert recorded[arm.label]["system_version"] == entry["system_version"]
        assert recorded[arm.label]["components"] == entry["components"]
        rows = schedule(expand(arm.config, arm.config.cases.select(benchmark.cases), arm.run_id))
        frozen_rows = json.loads((PLAN / f"schedule_{arm.label.lower()}.json").read_bytes())
        assert rows == frozen_rows
        assert schedule_sha256(rows) == entry["schedule_sha256"]
        assert {r["case_id"] for r in rows} == {c.case_id for c in benchmark.cases}
    assert [m["digest"] for m in plan["models"]] == [m.digest for m in arms[0].config.models]
    assert len({m["digest"] for m in plan["models"]}) == 2


def test_arm_components_follow_the_design() -> None:
    a, b, c = (arm.config for arm in _arms())
    assert (a.context_builder, b.context_builder, c.context_builder) == ("v2", "v3", "v3")
    assert b.context_max_tokens == c.context_max_tokens == 3500
    assert a.prompt_budget is None
    assert b.prompt_budget is not None
    assert b.prompt_budget == c.prompt_budget
    assert a.analysis_prompt_version == b.analysis_prompt_version == "analysis-v1"
    assert c.analysis_prompt_version == "analysis-v2"
    assert (a.patch_apply_policy, b.patch_apply_policy, c.patch_apply_policy) == (
        "exact-v1", "exact-v1", "safe-v2",
    )  # fmt: skip
    assert {"context_builder", "patch_apply_policy"} <= ARM_FIELDS


def test_pilot_uses_development_cases_and_differs_only_in_components() -> None:
    pilots = [Arm(label, load_config(CONFIGS / f"shpa-v2-pilot-{label.lower()}.yaml"),
                  f"pilot-{label}") for label in "ABC"]  # fmt: skip
    base = {k: v for k, v in pilots[0].config.model_dump(mode="json").items()
            if k not in ARM_FIELDS}  # fmt: skip
    for arm, main in zip(pilots, _arms(), strict=True):
        other = {k: v for k, v in arm.config.model_dump(mode="json").items() if k not in ARM_FIELDS}
        assert other == base
        components = {k: v for k, v in arm.config.model_dump(mode="json").items()
                      if k in ARM_FIELDS - {"name", "description"}}  # fmt: skip
        reference = {k: v for k, v in main.config.model_dump(mode="json").items()
                     if k in ARM_FIELDS - {"name", "description"}}  # fmt: skip
        assert components == reference  # the pilot tests exactly the frozen arms
    config = pilots[0].config
    assert config.benchmark == "benchmark/validation-v1"  # dev data, never the new benchmark
    assert config.repetitions == 1
    cases = config.cases.select(load_benchmark(ROOT / config.benchmark).cases)
    assert len(cases) == 5
    assert sum(not c.meta.supported for c in cases) == 1
    assert not {c.case_id for c in cases} & {c.case_id for c in load_benchmark(VALIDATION).cases}


def test_cost_estimate_is_recorded_for_three_options() -> None:
    estimate = json.loads((PLAN / "cost_estimate.json").read_bytes())
    options = estimate["options"]
    trials = {name.split(" ", 1)[0]: o["trials"] for name, o in options.items()}
    assert trials == {"pilot": 30, "medium": 210, "full": 630}
    for option in options.values():
        assert option["low_hours"] <= option["central_hours"] <= option["high_hours"]
        per_model = option["central_hours_per_model"]
        assert per_model["qwen2.5-7b"] > per_model["qwen2.5-3b"]
    assert estimate["inputs"]["new_benchmark"] == {"supported": 24, "unsupported": 11}


def _load_script(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_run_ablation_refuses_without_approval_or_with_a_modified_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _load_script("run_ablation")

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("no executor may be created in this test")

    monkeypatch.setattr(module, "BenchmarkExecutor", forbidden)
    monkeypatch.setattr(module, "AblationRunner", forbidden)
    argv = ["run_ablation.py", "--plan", str(PLAN / "plan.json"), "--output", str(tmp_path)]
    monkeypatch.setattr(sys, "argv", argv)
    assert module.main() == 2
    assert "separate explicit approval" in capsys.readouterr().out
    plan = json.loads((PLAN / "plan.json").read_bytes())
    plan["runs"][0], plan["runs"][1] = plan["runs"][1], plan["runs"][0]
    tampered = tmp_path / "plan.json"
    tampered.write_text(json.dumps(plan), encoding="utf-8")
    argv = ["run_ablation.py", "--plan", str(tampered), "--output", str(tmp_path),
            "--i-have-approval"]  # fmt: skip
    monkeypatch.setattr(sys, "argv", argv)
    assert module.main() == 2
    assert "plan hash mismatch" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("nodeid", "expected"),
    [
        ("tests/test_x.py::test_plain", True),
        ("tests/test_x.py::test_async", True),
        ("tests/test_x.py::TestThing::test_method", True),
        ("tests/test_x.py::TestThing::test_async_method", True),
        ("tests/test_x.py::TestThing::test_plain", False),  # module-level, not a method
        ("tests/test_x.py::TestOther::test_method", False),
        ("tests/test_x.py::test_method", False),  # a method is not a top-level test
        ("tests/test_x.py::A::B::test_method", False),
        ("tests/test_x.py", False),
        ("tests/missing.py::test_plain", False),
        ("tests/broken.py::Klass::test_a", False),
    ],
)
def test_target_test_lookup_supports_class_based_tests(nodeid: str, expected: bool) -> None:
    files = {
        "tests/test_x.py": (
            "def test_plain():\n    pass\n\n"
            "async def test_async():\n    pass\n\n"
            "class TestThing:\n"
            "    def test_method(self):\n        pass\n\n"
            "    async def test_async_method(self):\n        pass\n"
        ),
        "tests/broken.py": "class Klass:\n    def test_a(self:\n",
    }
    assert _target_test_exists(files, nodeid) is expected
