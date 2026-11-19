"""FAZ 8A: the frozen independent validation set (benchmark/validation-v1) and the FAZ 8B plan.

No execution: the Docker checks are recorded in experiments/validation-set/validation-v1/ and
re-run with ``scripts/validate_benchmark.py --root benchmark/validation-v1 --execute docker``.
"""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import pytest
import yaml

from app.benchmark.dataset import load_benchmark
from app.domain.enums import ErrorType

ROOT = Path(__file__).resolve().parents[2]
VALIDATION = ROOT / "benchmark" / "validation-v1"
RECORD = ROOT / "experiments" / "validation-set" / "validation-v1"
AUDIT = ROOT / "experiments" / "audits" / "model-comparison-v1-1"
PLAN = ROOT / "experiments" / "plans" / "validation-v1"
MANIFEST_SHA256 = "db8e18eb875989a2394550fd9a769640aaf29c0706bdb1df90b891a5d54c6610"
SUPPORTED = {
    "boltons-research-shared-subtrees", "boltons-bytes2human-boundary",
    "boltons-omd-eq-plain-mapping", "boltons-iset-negative-index",
    "docstring-google-multiline-param", "docstring-google-union-returns",
    "docstring-rest-trailing-block", "docstring-epydoc-field-header",
    "parse-microsecond-precision", "schema-json-null-type", "schema-json-subschema-title",
    "schema-wrong-key-custom-error",
}  # fmt: skip
UNSUPPORTED = {
    "boltons-barrellist-sort-multi", "boltons-tbutils-truncated-tb",
    "boltons-iset-slice-removals", "docstring-google-title-first", "schema-tuple-key-message",
}  # fmt: skip


@pytest.fixture(scope="module")
def validation():  # type: ignore[no-untyped-def]
    return load_benchmark(VALIDATION)


def test_validation_set_is_frozen_and_complete(validation) -> None:  # type: ignore[no-untyped-def]
    assert validation.name == "shpa-validation"
    assert validation.version == "1.0.0"
    assert validation.sha256 == MANIFEST_SHA256  # every case directory is hashed in the manifest
    cases = validation.by_id()
    assert {c for c, case in cases.items() if case.meta.supported} == SUPPORTED
    assert {c for c, case in cases.items() if not case.meta.supported} == UNSUPPORTED
    for case_id in SUPPORTED:
        assert cases[case_id].meta.category is ErrorType.PYTEST_ASSERTION_FAILURE
    for case_id in UNSUPPORTED:
        meta = cases[case_id].meta
        assert meta.category is ErrorType.UNKNOWN
        assert meta.out_of_scope_reason
        assert meta.out_of_scope_reason.startswith("error type outside the supported categories")


def test_validation_set_does_not_touch_the_development_benchmark() -> None:
    development = load_benchmark(ROOT / "benchmark" / "v1")
    assert development.sha256.startswith("7b50d1f3")
    assert not {c.case_id for c in development.cases} & (SUPPORTED | UNSUPPORTED)


@pytest.mark.parametrize("case_id", sorted(SUPPORTED | UNSUPPORTED))
def test_every_case_has_verifiable_open_source_provenance(validation, case_id: str) -> None:  # type: ignore[no-untyped-def]
    case = validation.by_id()[case_id]
    source = case.meta.source
    provenance = json.loads((case.directory / "provenance.json").read_bytes())
    assert source.type == "open_source"
    assert source.license in ("MIT", "BSD-3-Clause")
    assert source.commit == provenance["fix_commit"]
    assert len(source.commit) == 40
    assert source.url == f"{provenance['repository_url']}/commit/{source.commit}"
    assert source.url.startswith("https://github.com/")
    assert provenance["buggy_parent_commit"] in (source.derived_from or "")
    assert provenance["fix_commit_date"] >= "2024-10-01"  # rule C1
    assert provenance["runtime_dependencies"] == []
    assert provenance["m1_bug_fix_evidence"].strip()
    # upstream license file kept byte-exact in the case directory (A1)
    stored = provenance["license"]["stored_as"]
    assert stored
    for name in stored:
        assert (case.directory / name).stat().st_size > 0
    for name in provenance["license"]["also_in_repo"]:  # A1b
        upstream = (case.directory / f"UPSTREAM_{name}").read_bytes()
        assert case.repo_files[name].encode("utf-8") == upstream
    # four recorded executions: buggy fails twice, reference passes twice (X2, X3, X5)
    runs = provenance["execution_checks"]
    assert [runs[k]["status"] for k in ("baseline_1", "baseline_2", "fixed_1", "fixed_2")] == [
        "FAILED",
        "FAILED",
        "PASSED",
        "PASSED",
    ]
    assert runs["baseline_1"]["failing"] == runs["baseline_2"]["failing"]
    for nodeid in runs["baseline_1"]["failing"]:
        assert nodeid.split("[", 1)[0] in case.meta.target_tests
    # the reference fix is evaluation-only and edits existing non-test files only
    assert case.reference_files
    assert set(case.reference_files) <= set(case.repo_files)


def test_selection_record_is_checksummed_and_consistent(validation) -> None:  # type: ignore[no-untyped-def]
    for directory in (RECORD, AUDIT):
        entries = (directory / "SHA256SUMS").read_bytes().decode().splitlines()
        assert entries
        for entry in entries:
            digest, filename = entry.split(maxsplit=1)
            data = (directory / filename.lstrip("*")).read_bytes()
            assert hashlib.sha256(data).hexdigest() == digest, filename
    with (RECORD / "decisions.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 75
    accepted = {r["case_id"]: r["status"] for r in rows if r["status"].startswith("accepted")}
    assert {c for c, s in accepted.items() if s == "accepted, supported"} == SUPPORTED
    assert {c for c, s in accepted.items() if s.startswith("accepted, unsupported")} == UNSUPPORTED
    assert set(accepted) == set(validation.by_id())
    per_project: dict[str, int] = {}
    for r in rows:
        if r["status"] == "accepted, supported":
            per_project[r["project"]] = per_project.get(r["project"], 0) + 1
    assert max(per_project.values()) <= 4  # A2 project cap
    leakage = json.loads((RECORD / "leakage.json").read_bytes())
    assert leakage["L1"]["dev_open_source_cases"] == []
    assert leakage["L1"]["project_names_in_prompts_or_agents"] == []
    assert leakage["L2_max_source_ratio"] < leakage["L2_threshold"]
    assert leakage["L4"]["family_overlap"] == []


def test_frozen_validation_plan_matches_the_configuration() -> None:
    from app.benchmark.config import expand, load_config, schedule, schedule_sha256

    frozen = json.loads((PLAN / "plan.json").read_bytes())
    rows = json.loads((PLAN / "schedule.json").read_bytes())
    config = load_config(ROOT / "experiments" / "configs" / "validation-v1.yaml")
    benchmark = load_benchmark(ROOT / config.benchmark)
    assert benchmark.sha256 == MANIFEST_SHA256
    planned = schedule(expand(config, config.cases.select(benchmark.cases), "validation-v1-1"))
    assert planned == rows
    assert schedule_sha256(rows) == frozen["schedule_sha256"]
    assert frozen["schedule_sha256"].startswith("5960398e")
    assert frozen["config_sha256"] == config.sha256()
    assert frozen["benchmark"] == f"shpa-validation 1.0.0 ({MANIFEST_SHA256[:12]})"
    assert frozen["trials"] == 72
    assert {r["case_id"] for r in rows} == SUPPORTED
    assert frozen["order_algorithm"] == "model-blocks-v1"
    assert frozen["model_block_check"]["pattern_matches"] is True


def test_archived_validation_run_is_complete_and_follows_the_frozen_plan() -> None:
    """FAZ 8B: the 72-trial run, archived in experiments/archive/validation-v1-1."""
    from collections import Counter

    directory = ROOT / "experiments" / "archive" / "validation-v1-1"
    summary = json.loads((directory / "summary.json").read_bytes())
    assert summary["git_commit"].startswith("8f7c7a9")
    assert summary["git_dirty"] is False
    assert summary["benchmark"]["sha256"] == MANIFEST_SHA256
    frozen = json.loads((PLAN / "plan.json").read_bytes())
    assert summary["config_sha256"] == frozen["config_sha256"]
    assert summary["trial_status"] == {"COMPLETED": 72}
    for name in ("plan.json", "schedule.json", "README.md"):
        assert (directory / "frozen_plan" / name).read_bytes() == (PLAN / name).read_bytes()
    schedule = json.loads((directory / "schedule.json").read_bytes())
    assert schedule["schedule_sha256"] == frozen["schedule_sha256"]
    with (directory / "executions.csv").open(encoding="utf-8", newline="") as handle:
        executions = list(csv.DictReader(handle))
    assert [e["trial_id"] for e in executions] == [t["trial_id"] for t in schedule["trials"]]
    # session 2 stopped at the memory guard before running any trial
    assert Counter(e["session"] for e in executions) == {"1": 67, "3": 5}
    environment = summary["environment"]
    assert [s["position"] for s in environment["model_switches"]] == [0, 12, 36, 60, 67]
    assert all(s["isolation"] == "verified" for s in environment["model_switches"])
    stops = environment["memory_guard_stops"]
    assert [(s["session"], s["position"]) for s in stops] == [(1, 67), (2, 67)]
    assert all(s["check"]["threshold_mib"] == 768 for s in stops)
    assert len(environment["resumed_at"]) == 2
    checks = json.loads((directory / "integrity_checks.json").read_bytes())
    assert checks["all_passed"] is False  # strict check: no stop allowed
    assert checks["all_passed_except_resumed_memory_guard_stops"] is True
    analysis = json.loads((directory / "model_analysis.json").read_bytes())
    assert analysis["analysis_version"] == "model-analysis-v1"
    assert analysis["not_executed"] == []
    primary = analysis["primary"]["success"]
    assert (primary["cases"], primary["units"]) == (12, 36)
    assert (primary["mean_a"], primary["mean_b"], primary["difference"]) == (0.0, 0.0, 0.0)
    assert analysis["summary"]["qwen2.5-3b"]["strict_rsr"]["denominator"] == 18
    assert analysis["summary"]["qwen2.5-7b"]["strict_rsr"]["denominator"] == 22
    assert analysis["summary"]["qwen2.5-7b"]["outcome_codes"]["infra_error"] == 1
    # safe-rejection check of all 17 cases, without any LLM call
    rejection = json.loads((directory / "safe_rejection.json").read_bytes())
    assert rejection["summary"] == {
        "correct rejection": 3,
        "correct acceptance": 11,
        "false rejection": 1,
        "false acceptance": 2,
    }
    by_case = {r["case"]: r for r in rejection["cases"]}
    assert set(by_case) == SUPPORTED | UNSUPPORTED
    assert all(r["patches_produced"] == 0 for r in by_case.values())
    assert by_case["boltons-iset-negative-index"]["verdict"] == "false rejection"
    assert {c for c, r in by_case.items() if r["verdict"] == "false acceptance"} == {
        "boltons-iset-slice-removals",
        "docstring-google-title-first",
    }


def test_root_cause_audit_is_checksummed_and_consistent_with_the_archive() -> None:
    """FAZ 8C-0: read-only root-cause audit of validation-v1-1 (no LLM, archive untouched)."""
    audit = ROOT / "experiments" / "audits" / "validation-v1-1-rca"
    errata = ROOT / "experiments" / "errata" / "validation-v1-1"
    for directory in (audit, errata):
        entries = (directory / "SHA256SUMS").read_bytes().decode().splitlines()
        assert entries
        for entry in entries:
            digest, filename = entry.split(maxsplit=1)
            data = (directory / filename.lstrip("*")).read_bytes()
            assert hashlib.sha256(data).hexdigest() == digest, filename
    assert b"## E1." in (errata / "ERRATA.md").read_bytes()
    assert b"## E2." in (errata / "ERRATA.md").read_bytes()

    trials = json.loads((audit / "rca_trials.json").read_bytes())
    attempts = json.loads((audit / "rca_attempts.json").read_bytes())
    summary = json.loads((audit / "rca_summary.json").read_bytes())
    cases = json.loads((audit / "rca_cases.json").read_bytes())
    archive = ROOT / "experiments" / "archive" / "validation-v1-1"
    with (archive / "trials.csv").open(encoding="utf-8", newline="") as handle:
        archived = {int(r["planned_position"]): r for r in csv.DictReader(handle)}
    assert len(trials) == 72
    assert len(attempts) == 138
    assert {t["position"] for t in trials} == set(archived)
    for t in trials:
        assert t["case"] == archived[t["position"]]["case_id"]
        assert t["model"] == archived[t["position"]]["model_key"]
    assert set(cases) == SUPPORTED
    assert all(c["context_identical_across_trials"] for c in cases.values())
    context = summary["context"]
    assert context["cases_with_context"] == 11
    assert context["reference_file_level_inclusion"] == 0.917
    assert context["cases_all_touched_lines_covered"] == 4
    assert context["cases_no_touched_line_covered"] == 6
    assert context["reference_file_in_traceback_cases"] == 1
    assert summary["applied_patches_vs_reference_region_pm5_lines"] == {
        "near": 7,
        "far": 16,
        "fixed_any_target": 0,
    }
    validity = summary["analysis_validity"]
    assert validity["coded_trials"] == 56
    assert validity["all"] == {"P": 20, "T": 18, "V": 7, "D": 6, "W": 5}
    # every artefact used by the audit is listed with its digest
    listed = (audit / "artifacts_sha256.txt").read_bytes().decode().splitlines()
    assert len(listed) == 547


def test_validation_configuration_differs_from_model_comparison_only_where_intended() -> None:
    def load(name: str) -> dict[str, object]:
        data: dict[str, object] = yaml.safe_load(
            (ROOT / "experiments" / "configs" / name).read_bytes()
        )
        return data

    base, validation = load("model-comparison-v1.yaml"), load("validation-v1.yaml")
    changed = {k for k in base.keys() | validation.keys() if base.get(k) != validation.get(k)}
    assert changed == {"name", "description", "benchmark", "order_seed"}
