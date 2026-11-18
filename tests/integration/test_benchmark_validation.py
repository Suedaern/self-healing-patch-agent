"""Execution checks: baseline reproduces the failure, reference fix passes all tests."""

from __future__ import annotations

import dataclasses
import shutil
from pathlib import Path

import pytest

from app.benchmark.dataset import load_benchmark, load_unverified_cases
from app.benchmark.local_runner import LocalPytestRunner, make_archive
from app.benchmark.validation import (
    build_benchmark,
    check_case,
    check_cases,
    render_ci_log,
    snapshot_commit,
)
from app.domain.testing import TestRunStatus
from app.infrastructure.docker.test_runner import DockerRunnerConfig, DockerTestRunner
from tests.gitutil import requires_git
from tests.integration.test_experiments import IMAGE, _docker_ready

ROOT = Path(__file__).resolve().parents[2] / "benchmark" / "v1"
REPRESENTATIVE = [
    "syn-03-unexpected-indent",
    "imp-03-circular-import",
    "mnf-03-removed-imp-module",
    "att-06-missing-return-none",
    "nam-03-unbound-global",
    "ast-06-mutable-default",
    "dep-06-constraints-file",
    "uns-04-contradictory-tests",
    "uns-05-not-reproduced",
]


@pytest.fixture(scope="module")
def benchmark():  # type: ignore[no-untyped-def]
    return load_benchmark(ROOT)


@pytest.mark.parametrize("case_id", REPRESENTATIVE)
def test_representative_cases_execute_as_declared(benchmark, case_id: str) -> None:  # type: ignore[no-untyped-def]
    case = benchmark.by_id()[case_id]
    check = check_case(case, LocalPytestRunner())
    assert check.ok, check.problems
    assert check.baseline == case.meta.expected_baseline
    if case.reference_files:
        assert check.reference == "PASSED"


def test_baseline_that_does_not_fail_is_detected(benchmark) -> None:  # type: ignore[no-untyped-def]
    case = benchmark.by_id()["nam-01-variable-typo"]
    fixed_as_buggy = dataclasses.replace(case, repo_files=case.fixed_files())
    check = check_case(fixed_as_buggy, LocalPytestRunner())
    assert not check.ok
    assert any("baseline PASSED != expected FAILED" in p for p in check.problems)


def test_reference_that_does_not_fix_is_detected(benchmark) -> None:  # type: ignore[no-untyped-def]
    case = benchmark.by_id()["ast-01-off-by-one-range"]
    wrong = dataclasses.replace(
        case, reference_files={"series.py": "def sum_to(n):\n    return n\n"}
    )
    check = check_case(wrong, LocalPytestRunner())
    assert any("reference fix gives FAILED" in p for p in check.problems)
    assert any("not passing with fix" in p for p in check.problems)


_PARAM_TEST = (
    "import pytest\n\nfrom series import sum_to\n\n\n"
    "@pytest.mark.parametrize(('n', 'expected'), [(0, 0), (1, 1), (3, 6)])\n"
    "def test_sum_to(n, expected):\n    assert sum_to(n) == expected\n"
)


def test_parametrized_targets_are_matched_by_their_instances(benchmark) -> None:  # type: ignore[no-untyped-def]
    case = benchmark.by_id()["ast-01-off-by-one-range"]
    param = dataclasses.replace(
        case,
        repo_files={**case.repo_files, "test_series.py": _PARAM_TEST},
        meta=case.meta.model_copy(update={"target_tests": ["test_series.py::test_sum_to"]}),
    )
    check = check_case(param, LocalPytestRunner())
    assert check.ok, check.problems  # some instances fail before, all pass after the fix
    partial = dataclasses.replace(
        param,
        reference_files={"series.py": "def sum_to(n):\n    return n if n < 2 else 0\n"},
    )
    check = check_case(partial, LocalPytestRunner())
    assert any("test_sum_to not passing with fix" in p for p in check.problems)


def test_local_runner_dependency_phase(benchmark) -> None:  # type: ignore[no-untyped-def]
    case = benchmark.by_id()["dep-01-conflicting-pins"]
    runner = LocalPytestRunner()
    broken = runner.run(make_archive(case.repo_files), ref="x", label="dep")
    assert broken.status is TestRunStatus.INSTALL_FAILED
    assert broken.install is not None
    assert "conflicting dependencies" in (broken.install.output_tail or "")
    fixed = runner.run(make_archive(case.fixed_files()), ref="x", label="dep")
    assert fixed.status is TestRunStatus.PASSED


def test_ci_log_rendering_uses_runner_paths(benchmark) -> None:  # type: ignore[no-untyped-def]
    case = benchmark.by_id()["syn-01-missing-colon"]
    assert "/home/runner/work/missing-colon/missing-colon/inventory/stock.py" in case.ci_log
    result = LocalPytestRunner().run(make_archive(case.repo_files), ref="x", label="log")
    log = render_ci_log(case, result)
    assert log.startswith("##[group]Run python -m pytest -q")
    assert "SyntaxError" in log
    assert log.rstrip().endswith("exit code 2.")


@requires_git
def test_snapshot_commits_are_deterministic(benchmark, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    for case in benchmark.cases[:5]:
        assert snapshot_commit(case.repo_files, tmp_path) == case.commit_sha


@requires_git
def test_build_reproduces_the_manifest(tmp_path: Path, benchmark) -> None:  # type: ignore[no-untyped-def]
    copy = tmp_path / "bench"
    shutil.copytree(ROOT, copy)
    digest = build_benchmark(
        copy, LocalPytestRunner(), name=benchmark.name, version=benchmark.version
    )
    assert digest == benchmark.sha256  # existing logs are kept, commits are deterministic
    assert len(load_unverified_cases(copy)) == len(benchmark.cases)


# ------------------------------------------------------------------ full set (opt-in)
@pytest.mark.benchmark
def test_all_cases_execute_as_declared_locally(benchmark) -> None:  # type: ignore[no-untyped-def]
    checks = check_cases(benchmark.cases, LocalPytestRunner, workers=8)
    assert [c.problems for c in checks if not c.ok] == []


@pytest.mark.benchmark
@pytest.mark.docker
def test_all_cases_execute_as_declared_in_docker(benchmark) -> None:  # type: ignore[no-untyped-def]
    if not _docker_ready():
        pytest.skip(f"docker daemon or image {IMAGE} missing")
    checks = check_cases(
        benchmark.cases,
        lambda: DockerTestRunner(DockerRunnerConfig(image=IMAGE, test_timeout_seconds=120)),
        workers=4,
    )
    assert [c.problems for c in checks if not c.ok] == []
