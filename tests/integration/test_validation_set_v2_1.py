"""FAZ 8C-2B: the extended independent benchmark (validation-v2-1), its selection record, the
r2 configurations, the frozen r2 ablation plan and the frozen pilot plan with its pre-check.

No execution and no model call: the Docker checks are recorded in
experiments/validation-set/validation-v2-1/ and re-run with
``scripts/validate_benchmark.py --root benchmark/validation-v2-1 --execute docker``.
"""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from app.benchmark.ablation import ARM_FIELDS, Arm, check_arms, plan_checks, plan_sha256
from app.benchmark.config import expand, load_config, schedule, schedule_sha256
from app.benchmark.dataset import load_benchmark
from app.domain.enums import ErrorType

ROOT = Path(__file__).resolve().parents[2]
OLD = ROOT / "benchmark" / "validation-v2"
NEW = ROOT / "benchmark" / "validation-v2-1"
RECORD = ROOT / "experiments" / "validation-set" / "validation-v2-1"
PLAN = ROOT / "experiments" / "plans" / "shpa-v2-ablation-r2"
OLD_PLAN = ROOT / "experiments" / "plans" / "shpa-v2-ablation"
PILOT = ROOT / "experiments" / "plans" / "shpa-v2-pilot"
CONFIGS = ROOT / "experiments" / "configs"
OLD_MANIFEST_SHA256 = "175277cf45d514346999382532db081d706ff78ecbf22413857c4c9c4f7b7c0e"
MANIFEST_SHA256 = "80ae73ac402c35254fae7fe1b80d8abe7aae704034081b84744cc2ece6d7ecc8"
PLAN_SHA256 = "feb238f3799b4ce8c96dfb5c3327bd5b3ef75018481cda7e82cac60eb502b7c3"
OLD_PLAN_SHA256 = "0120ae3892100c426b3b7a198f777dea8834a80cd425f3dcc721370a0e0d9ce8"
SUPPORTED_PER_PROJECT = {
    "mistune": 5, "tinydb": 5, "xmltodict": 5, "multipart": 4, "pathspec": 3, "pyasn1": 1,
    "tabulate": 1, "bracex": 1, "cachetools": 1, "itemadapter": 2, "msgpack": 3, "pyjwt": 3,
    "pyproject-metadata": 2, "simplejson": 1, "webvtt-py": 2, "wrapt": 1,
}  # fmt: skip
EARLIER_PROJECTS = {"boltons", "docstring_parser", "parse", "schema"}


@pytest.fixture(scope="module")
def validation():  # type: ignore[no-untyped-def]
    return load_benchmark(NEW)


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
    listed = {p.relative_to(directory).as_posix() for p in directory.rglob("*") if p.is_file()}
    assert set(names) == listed - {"SHA256SUMS"}  # every file is covered
    return names


def _tree(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")
        if p.is_file()
    }


def test_validation_v2_1_is_frozen_and_meets_the_floors(validation) -> None:  # type: ignore[no-untyped-def]
    assert (validation.name, validation.version) == ("shpa-validation", "2.1.0")
    assert validation.sha256 == MANIFEST_SHA256
    assert hashlib.sha256((NEW / "manifest.json").read_bytes()).hexdigest() == MANIFEST_SHA256
    supported: dict[str, int] = {}
    unsupported: dict[str, int] = {}
    categories: dict[ErrorType, int] = {}
    for case in validation.cases:
        project = _provenance(case)["project"]
        target = supported if case.meta.supported else unsupported
        target[project] = target.get(project, 0) + 1
        if case.meta.supported:
            categories[case.meta.category] = categories.get(case.meta.category, 0) + 1
        else:
            assert case.meta.category is ErrorType.UNKNOWN
            assert case.meta.out_of_scope_reason
    assert supported == SUPPORTED_PER_PROJECT
    assert sum(supported.values()) == 40 >= 30  # pre-registered floors: 30 cases, 8 projects
    assert len(supported) == 16 >= 8
    assert max(supported.values()) <= 5  # U2
    assert sum(unsupported.values()) == 12
    assert max(unsupported.values()) <= 2  # A.7
    assert categories == {ErrorType.PYTEST_ASSERTION_FAILURE: 39, ErrorType.ATTRIBUTE_ERROR: 1}
    assert not (set(supported) | set(unsupported)) & EARLIER_PROJECTS  # L1
    earlier = {c.case_id for c in load_benchmark(ROOT / "benchmark" / "validation-v1").cases}
    development = {c.case_id for c in load_benchmark(ROOT / "benchmark" / "v1").cases}
    assert not {c.case_id for c in validation.cases} & (earlier | development)


def test_version_2_0_0_is_unchanged_and_contained_byte_for_byte(validation) -> None:  # type: ignore[no-untyped-def]
    old = load_benchmark(OLD)
    assert old.sha256 == OLD_MANIFEST_SHA256
    assert hashlib.sha256((OLD / "manifest.json").read_bytes()).hexdigest() == OLD_MANIFEST_SHA256
    old_ids = {c.case_id for c in old.cases}
    assert old_ids <= {c.case_id for c in validation.cases}
    for case_id in sorted(old_ids):
        assert _tree(OLD / "cases" / case_id) == _tree(NEW / "cases" / case_id), case_id
    original = [c for c in old.cases if c.meta.supported]
    assert len(original) == 24
    assert {c.meta.category for c in original} == {ErrorType.PYTEST_ASSERTION_FAILURE}


def test_every_new_case_was_revalidated_without_forbidden_changes(validation) -> None:  # type: ignore[no-untyped-def]
    old_ids = {c.case_id for c in load_benchmark(OLD).cases}
    f1 = []
    for case in validation.cases:
        provenance = _provenance(case)
        runs = provenance["execution_checks"]
        statuses = [runs[k]["status"] for k in ("baseline_1", "baseline_2", "fixed_1", "fixed_2")]
        assert statuses == ["FAILED", "FAILED", "PASSED", "PASSED"], case.case_id
        assert runs["baseline_1"]["failing"] == runs["baseline_2"]["failing"]
        assert provenance["fix_commit_date"] >= "2024-10-01"  # C1
        assert provenance["runtime_dependencies"] == []
        assert set(case.reference_files) <= set(case.repo_files)
        if case.meta.supported:
            assert provenance["m_review"]["accepted"] is True
        for adjustment in provenance["pytest_config_adjustments"]:
            # Allowed environment fixes only: F1 pythonpath, A.4/F3 addopts trimming.
            assert adjustment.startswith(("F1:", "pytest.ini: addopts")), adjustment
            assert "skip" not in adjustment
            assert "xfail" not in adjustment
            if adjustment.startswith("F1:"):
                assert case.case_id not in old_ids
                f1.append(case.case_id)
    assert sorted(f1) == [
        "cachetools-merge-branch-gaoflow-fix-tlru",
        "wrapt-honor-the-declared-pathlike-interface",
    ]


def test_selection_record_is_checksummed_and_consistent(validation) -> None:  # type: ignore[no-untyped-def]
    names = _checksums_hold(RECORD)
    assert "README.md" in names
    assert "scripts/select_v21.py.txt" in names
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
        "rejected_x": 219,
        "rejected_m": 6,
        "selected_supported": 16,
        "supported_not_drawn": 3,
        "selected_unsupported": 1,
        "unsupported_not_drawn": 22,
    }
    selected = {d["candidate"] for d in decisions if d["status"].startswith("selected")}
    old = {_provenance(c)["candidate"] for c in load_benchmark(OLD).cases}
    assert selected | old == {_provenance(c)["candidate"] for c in validation.cases}
    assert not selected & old
    selection = json.loads((RECORD / "selection.json").read_bytes())
    assert selection["other_category_always_included"] == ["itemadapter-4983811"]  # U7


def test_leakage_checks_pass_with_exact_ratios() -> None:
    leakage = json.loads((RECORD / "leakage.json").read_bytes())
    assert set(leakage["L1"]["earlier_projects"]) == EARLIER_PROJECTS
    assert leakage["L1"]["overlap_with_earlier_projects"] == []
    assert leakage["L1"]["names_in_prompts_or_agents"] == []
    # The only name hit is the generic "pyproject" (pyproject.toml), never pyproject-metadata.
    assert {name for _case, name in leakage["L1"]["names_in_earlier_cases"]} <= {"pyproject"}
    assert leakage["L4"]["family_overlap"] == []
    assert leakage["L4"]["case_id_overlap"] == []
    assert leakage["L6_frozen_components_diff_vs_7113650"] == "(empty)"
    exact = json.loads((RECORD / "leakage_exact.json").read_bytes())
    assert exact["bound"] < exact["threshold"] == leakage["L2_threshold"] == 0.85
    assert exact["pairs"] == len(exact["rows"]) == 748
    assert exact["max_exact_L2"] < 0.85
    assert exact["max_exact_L3"] < 0.85
    official = (RECORD / "official_validation.txt").read_text("utf-8")
    assert MANIFEST_SHA256 in official
    assert "execution checks: 52/52 cases valid" in official


def _arms(plan_dir: Path) -> list[Arm]:
    plan = json.loads((plan_dir / "plan.json").read_bytes())
    return [Arm(label, load_config(ROOT / plan["config_files"][label]),
                plan["arms"][label]["run_id"]) for label in "ABC"]  # fmt: skip


def test_r2_configurations_differ_from_2_0_0_only_in_benchmark_name_and_description() -> None:
    for arm in "abc":
        old = load_config(CONFIGS / f"shpa-v2-{arm}.yaml").model_dump(mode="json")
        new = load_config(CONFIGS / f"shpa-v2-{arm}-r2.yaml").model_dump(mode="json")
        differing = sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k))
        assert differing == ["benchmark", "description", "name"]
        assert new["benchmark"] == "benchmark/validation-v2-1"


def test_frozen_r2_plan_matches_configurations_and_benchmark() -> None:
    _checksums_hold(PLAN)
    plan = json.loads((PLAN / "plan.json").read_bytes())
    design = {k: plan[k] for k in ("design", "seed", "arms", "slots", "runs", "checks")}
    assert plan["plan_sha256"] == PLAN_SHA256 == plan_sha256(design)
    assert (plan["design"], plan["analysis"], plan["seed"]) == (
        "abc-latin-blocks-v1", "ablation-analysis-v1", 20261120,
    )  # fmt: skip
    assert plan_checks(design) == plan["checks"]
    assert plan["checks"]["block_runs"] == 18
    assert plan["checks"]["trials"] == 936
    assert all(v is True for k, v in plan["checks"].items() if isinstance(v, bool))
    old = json.loads((OLD_PLAN / "plan.json").read_bytes())
    assert old["plan_sha256"] == OLD_PLAN_SHA256  # the earlier plan is kept
    assert [(s["model_key"], s["family"]) for s in plan["slots"]] == [
        (s["model_key"], s["family"]) for s in old["slots"]
    ]
    arms = _arms(PLAN)
    recorded = check_arms(arms)
    benchmark = load_benchmark(ROOT / arms[0].config.benchmark)
    assert benchmark.sha256 == MANIFEST_SHA256 == plan["benchmark"]["sha256"]
    for arm in arms:
        entry = plan["arms"][arm.label]
        assert arm.config.sha256() == entry["config_sha256"]
        assert recorded[arm.label]["components"] == entry["components"]
        assert entry["components"] == old["arms"][arm.label]["components"]
        rows = schedule(expand(arm.config, arm.config.cases.select(benchmark.cases), arm.run_id))
        frozen_rows = json.loads((PLAN / f"schedule_{arm.label.lower()}.json").read_bytes())
        assert rows == frozen_rows
        assert schedule_sha256(rows) == entry["schedule_sha256"]
    estimate = json.loads((PLAN / "cost_estimate.json").read_bytes())
    trials = {name.split(" ", 1)[0]: o["trials"] for name, o in estimate["options"].items()}
    assert trials == {"pilot": 30, "medium": 312, "full": 936}
    assert estimate["inputs"]["new_benchmark"] == {"supported": 40, "unsupported": 12}


def test_frozen_pilot_plan_and_precheck() -> None:
    _checksums_hold(PILOT)
    independent = {c.case_id for c in load_benchmark(NEW).cases}
    units = []
    total = 0
    for arm, main in zip("abc", _arms(PLAN), strict=True):
        config = load_config(CONFIGS / f"shpa-v2-pilot-{arm}.yaml")
        frozen = json.loads((PILOT / arm / "plan.json").read_bytes())
        frozen_rows = json.loads((PILOT / arm / "schedule.json").read_bytes())
        assert config.sha256() == frozen["config_sha256"]
        assert config.benchmark == "benchmark/validation-v1"
        cases = config.cases.select(load_benchmark(ROOT / config.benchmark).cases)
        rows = schedule(expand(config, cases, f"shpa-v2-pilot-{arm}-1"))
        assert rows == frozen_rows
        assert schedule_sha256(rows) == frozen["schedule_sha256"]
        assert not {r["case_id"] for r in rows} & independent
        components = {k: v for k, v in config.model_dump(mode="json").items()
                      if k in ARM_FIELDS - {"name", "description"}}  # fmt: skip
        reference = {k: v for k, v in main.config.model_dump(mode="json").items()
                     if k in ARM_FIELDS - {"name", "description"}}  # fmt: skip
        assert components == reference
        units.append({(r["case_id"], r["model_key"]) for r in rows})
        total += len(rows)
    assert units[0] == units[1] == units[2]
    assert total == 30
    precheck = json.loads((PILOT / "precheck.json").read_bytes())
    assert precheck["passed"] is True
    assert precheck["problems"] == []
    assert precheck["llm_calls_made"] == 0
    assert precheck["plans"]["total_trials"] == 30
    assert all(m["match"] for m in precheck["models"])
    assert precheck["memory_guard"]["self_test_impossible_threshold"]["ok"] is False


def test_pilot_archive_is_checksummed_complete_and_safe() -> None:
    archive = ROOT / "experiments" / "archive" / "shpa-v2-pilot-1"
    names = _checksums_hold(archive)
    assert "PROVENANCE.md" in names
    for name in names:
        if name.endswith((".md", ".json", ".jsonl", ".txt")):
            data = (archive / name).read_bytes()
            assert b"AppData" not in data
            assert b"scratchpad" not in data
    for arm in "abc":
        frozen = (PILOT / arm / "schedule.json").read_bytes()
        assert (archive / "frozen_plan" / arm / "schedule.json").read_bytes() == frozen
        with (archive / arm / "trials.csv").open(encoding="utf-8", newline="") as handle:
            trials = list(csv.DictReader(handle))
        assert len(trials) == 10
        assert {t["status"] for t in trials} == {"COMPLETED"}
        assert [t["trial_id"] for t in trials] == [r["trial_id"] for r in json.loads(frozen)]
        assert not {t["case_id"] for t in trials} & {c.case_id for c in load_benchmark(NEW).cases}
    analysis = json.loads((archive / "pilot_analysis.json").read_bytes())
    totals = analysis["totals"]
    assert (totals["trials"], totals["completed"], totals["supported_trials"]) == (30, 30, 24)
    assert totals["verified_repairs"] == 0
    assert totals["pull_request_operations"] == 0
    assert totals["applied_without_security_valid"] == 0
    for arm in ("B", "C"):
        budget = analysis["arms"][arm]["prompt_budget"]
        assert budget["configured"] is True
        assert budget["over_limit"] == 0
        assert budget["max_tokens_final"] <= 6144
        assert budget["critical_lost"] == 0
    assert analysis["arms"]["A"]["prompt_budget"]["configured"] is False
