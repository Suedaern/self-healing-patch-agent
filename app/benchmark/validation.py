"""Execution checks for benchmark cases and the build step (CI logs, snapshot commits, manifest).

A case is valid only if, in the test environment,
* the buggy snapshot reproduces the failure with the expected status (``expected_baseline``) and
  every target test is failing/erroring there (or the run fails at collection / install), and
* the snapshot with the reference fix passes ALL tests, including every target test, without
  any test disappearing.
The reference fix is one correct solution, not the only one: experiments judge success by the
tests (``RepairVerdict``), never by similarity to the reference.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from app.benchmark.dataset import (
    BenchmarkCase,
    BenchmarkError,
    load_unverified_cases,
    validate_cases,
    write_manifest,
)
from app.benchmark.local_runner import make_archive
from app.domain.testing import ProjectTestRunner, TestRunResult, TestRunStatus
from app.experiments.runner import create_local_repo
from app.infrastructure.git.runner import GitRunner

RUNNER_WORKSPACE = "/home/runner/work/{project}/{project}/"


@dataclass(slots=True)
class CaseCheck:
    case_id: str
    baseline: str | None = None
    reference: str | None = None
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def _outcomes(result: TestRunResult) -> dict[str, str]:
    return result.outcomes()


def _instances(outcomes: dict[str, str], nodeid: str) -> list[str]:
    """Outcomes of a target test: the test itself or its parametrized instances (``id[...]``)."""
    return [o for n, o in outcomes.items() if n == nodeid or n.startswith(nodeid + "[")]


def check_case(case: BenchmarkCase, runner: ProjectTestRunner) -> CaseCheck:
    check = CaseCheck(case.case_id)
    base = runner.run(make_archive(case.repo_files), ref="baseline", label=f"{case.case_id}-base")
    check.baseline = base.status.value
    meta = case.meta
    if base.status.value != meta.expected_baseline:
        check.problems.append(
            f"{case.case_id}: baseline {base.status.value} != expected {meta.expected_baseline}"
        )
    if base.status is TestRunStatus.FAILED:
        outcomes = _outcomes(base)
        for nodeid in meta.target_tests:
            if not any(o in ("failed", "error") for o in _instances(outcomes, nodeid)):
                check.problems.append(f"{case.case_id}: target {nodeid} not failing in baseline")
    if case.reference_files:
        fixed = runner.run(
            make_archive(case.fixed_files()), ref="reference", label=f"{case.case_id}-ref"
        )
        check.reference = fixed.status.value
        outcomes = _outcomes(fixed)
        if fixed.status is not TestRunStatus.PASSED:
            check.problems.append(f"{case.case_id}: reference fix gives {fixed.status.value}")
        for nodeid in meta.target_tests:
            instances = _instances(outcomes, nodeid)
            if not instances or any(o != "passed" for o in instances):
                check.problems.append(f"{case.case_id}: target {nodeid} not passing with fix")
        if base.status is TestRunStatus.FAILED and base.total > fixed.total:
            check.problems.append(f"{case.case_id}: tests disappear with the reference fix")
    return check


def check_cases(
    cases: Iterable[BenchmarkCase],
    runner_factory: Callable[[], ProjectTestRunner],
    *,
    workers: int = 4,
) -> list[CaseCheck]:
    cases = list(cases)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        return list(pool.map(lambda c: check_case(c, runner_factory()), cases))


# ------------------------------------------------------------------ build step
def render_ci_log(case: BenchmarkCase, result: TestRunResult) -> str:
    """GitHub-Actions-like log from a real run; container paths become runner paths."""
    project = case.meta.snapshot.repository.split("/", 1)[1]
    workspace = RUNNER_WORKSPACE.format(project=project)
    if result.status is TestRunStatus.INSTALL_FAILED:
        command = "python -m pip install -r requirements.txt"
        output = result.install.output_tail if result.install else ""
        exit_code = (result.install.exit_code if result.install else None) or 1
    else:
        command = "python -m pytest -q"
        output = result.test_phase.output_tail if result.test_phase else ""
        exit_code = result.exit_code or 1
    output = output.replace("/work/", workspace).strip("\n")
    return (
        f"##[group]Run {command}\n{command}\n##[endgroup]\n{output}\n"
        f"##[error]Process completed with exit code {exit_code}.\n"
    )


def snapshot_commit(files: dict[str, str], sandbox: Path) -> str:
    runner = GitRunner(sandbox_dir=sandbox / ".sandbox", timeout_seconds=60)
    with tempfile.TemporaryDirectory(dir=sandbox) as tmp:
        return create_local_repo(Path(tmp) / "repo", files, runner)


def build_benchmark(
    root: Path,
    runner: ProjectTestRunner,
    *,
    name: str,
    version: str,
    regenerate_logs: bool = False,
) -> str:
    """Generate missing CI logs from real runs, compute snapshot commits, write the manifest."""
    cases = load_unverified_cases(root)
    problems = validate_cases(cases, require_log=False)
    if problems:
        raise BenchmarkError(problems)
    for case in cases:
        if case.meta.ci_log == "generated" and (regenerate_logs or not case.ci_log):
            result = runner.run(make_archive(case.repo_files), ref="baseline", label=case.case_id)
            if result.status.value != case.meta.expected_baseline:
                raise BenchmarkError(
                    [f"{case.case_id}: baseline {result.status.value} while generating the log"]
                )
            (case.directory / "ci.log").write_bytes(render_ci_log(case, result).encode())
    cases = load_unverified_cases(root)
    problems = validate_cases(cases)
    if problems:
        raise BenchmarkError(problems)
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        commits = {c.case_id: snapshot_commit(c.repo_files, Path(tmp)) for c in cases}
    return write_manifest(root, name, version, cases, commits)
