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


def test_validation_configuration_differs_from_model_comparison_only_where_intended() -> None:
    def load(name: str) -> dict:  # type: ignore[type-arg]
        return yaml.safe_load((ROOT / "experiments" / "configs" / name).read_bytes())

    base, validation = load("model-comparison-v1.yaml"), load("validation-v1.yaml")
    changed = {k for k in base.keys() | validation.keys() if base.get(k) != validation.get(k)}
    assert changed == {"name", "description", "benchmark", "order_seed"}
