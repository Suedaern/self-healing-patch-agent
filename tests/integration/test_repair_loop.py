"""Repair loop end to end (real pipeline, git workspace and DB; fake test runner, mock LLM)."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.domain.enums import AttemptOutcome, PatchOutcome, RepairOutcomeKind, RunStatus
from app.domain.testing import TestKind, TestRunResult, TestRunStatus
from app.experiments.runner import run_scenario, scripted_provider
from app.experiments.scenarios import NAME_FIX, SCENARIOS, Scenario
from app.infrastructure.database.engine import Database
from app.infrastructure.database.migrator import upgrade_database
from app.infrastructure.database.repositories import (
    PatchRecordRepository,
    RepairOutcomeRepository,
    TestRecordRepository,
)
from app.services.run_service import RunService
from app.services.testing.fake_runner import FakeTestRunner
from app.services.testing.results import compare, decide

K = RepairOutcomeKind


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Database]:
    database = Database(f"sqlite:///{(tmp_path / 'loop.db').as_posix()}")
    upgrade_database(database.engine)
    yield database
    database.dispose()


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_scenario_outcomes(name: str, tmp_path: Path, db: Database) -> None:
    scenario = SCENARIOS[name]
    runner = FakeTestRunner(scenario.rules)
    result = run_scenario(
        scenario, workdir=tmp_path, database=db, test_runner=runner, experiment_id="t"
    )
    assert result.outcome_kind is scenario.expected_outcome, result.failure_reason
    outcome = result.outcome
    assert outcome is not None
    assert outcome.attempts_used == scenario.expected_attempts
    assert outcome.experiment_id == "t"
    assert outcome.patch_prompt_version == "patch-v2"
    assert outcome.patch_format == "block_replacement"

    # Run / Attempt consistency
    attempts = result.attempt_outcomes
    assert len(attempts) == max(1, scenario.expected_attempts) <= 3
    assert AttemptOutcome.PENDING not in attempts
    expected_status = {
        K.VERIFIED: RunStatus.VERIFIED,
        K.FAILED_MAX_ATTEMPTS: RunStatus.FAILED,
        K.NOT_REPRODUCED: RunStatus.UNSUPPORTED,
    }[scenario.expected_outcome]
    assert result.status is expected_status
    if result.status is RunStatus.VERIFIED:
        assert attempts[-1] is AttemptOutcome.TESTS_PASSED
        assert outcome.verified_commit_sha
        assert outcome.attempts_to_success == scenario.expected_attempts
    else:
        assert outcome.verified_commit_sha is None
        assert outcome.attempts_to_success is None

    # baseline first, then one test run per applied patch
    assert runner.calls[0][0].endswith("-baseline")
    with db.session() as session:
        tests = TestRecordRepository(session).list_records(run_id=result.run_id)
        patches = PatchRecordRepository(session).list_records(run_id=result.run_id)
    assert [t.kind for t in tests][:1] == [TestKind.BASELINE]
    applied = [p for p in patches if p.outcome is PatchOutcome.APPLIED]
    assert len(tests) == 1 + len(applied) == len(runner.calls)
    assert all(t.baseline_record_id == tests[0].id for t in tests[1:])
    assert sorted(p.attempt_number or 0 for p in patches) == list(range(1, len(patches) + 1))


def test_not_reproduced_stops_before_any_llm_patch_call(tmp_path: Path, db: Database) -> None:
    result = run_scenario(SCENARIOS["not_reproduced"], workdir=tmp_path, database=db)
    assert result.status is RunStatus.UNSUPPORTED
    assert result.failure_reason
    assert result.failure_reason.startswith("failure_not_reproduced")
    assert result.attempt_outcomes == [AttemptOutcome.NOT_FIXABLE]
    with db.session() as session:
        assert PatchRecordRepository(session).list_records(run_id=result.run_id) == []


def test_three_failures_stop_at_budget(tmp_path: Path, db: Database) -> None:
    result = run_scenario(SCENARIOS["three_failures"], workdir=tmp_path, database=db)
    assert result.status is RunStatus.FAILED
    assert result.failure_reason
    assert "repair_failed: max_attempts_exceeded (3)" in result.failure_reason
    assert result.attempt_outcomes == [AttemptOutcome.TESTS_FAILED] * 3


def test_budget_is_configurable(tmp_path: Path, db: Database) -> None:
    result = run_scenario(
        SCENARIOS["three_failures"], workdir=tmp_path, database=db, max_attempts=2
    )
    assert result.outcome is not None
    assert result.outcome.attempts_used == 2
    assert len(result.attempt_outcomes) == 2


def test_every_attempt_starts_from_a_clean_base(tmp_path: Path, db: Database) -> None:
    scenario = SCENARIOS["second_attempt_success"]
    runner = FakeTestRunner(scenario.rules)
    run_scenario(scenario, workdir=tmp_path, database=db, test_runner=runner)
    baseline, first, second = runner.archives
    assert "return a + c" in baseline["calc.py"]
    assert "c = 0" in first["calc.py"]
    assert "c = 0" not in second["calc.py"]  # attempt 1 discarded, not accumulated
    assert "return a + b" in second["calc.py"]
    assert ".git" not in {p.split("/")[0] for p in second}
    assert set(baseline) == set(second)


def test_feedback_reaches_the_next_prompt(tmp_path: Path, db: Database) -> None:
    scenario = SCENARIOS["second_attempt_success"]
    provider = scripted_provider(scenario)
    run_scenario(scenario, workdir=tmp_path, database=db, provider_factory=lambda: provider)
    patch_prompts = [
        r.messages[-1].content
        for r in provider.requests
        if "patch-generation component" in r.messages[0].content
    ]
    assert len(patch_prompts) == 2
    assert "PREVIOUS ATTEMPTS" not in patch_prompts[0]
    second = patch_prompts[1]
    assert "PREVIOUS ATTEMPTS (attempt 2 of 3; 1 remaining after this one)" in second
    assert "AssertionError: assert 1 == 3" in second
    assert "c = 0" in second  # the discarded diff is shown as feedback
    with db.session() as session:
        patches = PatchRecordRepository(session).list_records(run_id=None)
    assert [p.feedback_chars > 0 for p in sorted(patches, key=lambda p: p.attempt_number or 0)] == [
        False,
        True,
    ]


def test_duplicate_patch_is_rejected_and_consumes_an_attempt(tmp_path: Path, db: Database) -> None:
    base = SCENARIOS["second_attempt_success"]
    wrong = base.patches[0]
    scenario = dataclasses.replace(base, patches=[wrong, wrong, NAME_FIX])
    runner = FakeTestRunner(scenario.rules)
    result = run_scenario(scenario, workdir=tmp_path, database=db, test_runner=runner)
    assert result.outcome_kind is K.VERIFIED
    assert result.attempt_outcomes == [
        AttemptOutcome.TESTS_FAILED,
        AttemptOutcome.DUPLICATE_PATCH,
        AttemptOutcome.TESTS_PASSED,
    ]
    assert len(runner.calls) == 3  # baseline + attempts 1 and 3; the duplicate is never tested
    with db.session() as session:
        patches = sorted(
            PatchRecordRepository(session).list_records(run_id=result.run_id),
            key=lambda p: p.attempt_number or 0,
        )
    assert patches[1].outcome is PatchOutcome.REJECTED
    assert patches[1].rejection_code == "duplicate_patch"


def _runner_with_patched_result(scenario: Scenario, status: TestRunStatus) -> FakeTestRunner:
    """Baseline per the scenario oracle; every patched run returns ``status``."""
    from app.services.testing.fake_runner import OracleRule

    seen = {"n": 0}
    rules = scenario.rules

    def pick(files: dict[str, str]) -> OracleRule:
        seen["n"] += 1
        if seen["n"] == 1:
            return next(r for r in rules if r.matches(files))
        return OracleRule(status)

    return FakeTestRunner(pick)


def test_test_infrastructure_error_stops_without_blaming_the_patch(
    tmp_path: Path, db: Database
) -> None:
    scenario = SCENARIOS["name_error"]
    runner = _runner_with_patched_result(scenario, TestRunStatus.INFRA_ERROR)
    result = run_scenario(scenario, workdir=tmp_path, database=db, test_runner=runner)
    assert result.status is RunStatus.FAILED
    assert result.outcome_kind is K.INFRA_ERROR
    assert result.failure_reason
    assert result.failure_reason.startswith("test_infra_error: fake_infra")
    assert result.attempt_outcomes == [AttemptOutcome.ERROR]
    assert result.outcome is not None
    assert result.outcome.infra_error_code == "fake_infra"


def test_baseline_infra_error_fails_closed(tmp_path: Path, db: Database) -> None:
    """FAZ 8C-1A (``fail-closed-v1``): before, this ended VERIFIED/PASSED_UNVERIFIED_BASELINE."""
    scenario = SCENARIOS["name_error"]
    seen = {"n": 0}
    from app.services.testing.fake_runner import OracleRule

    def pick(files: dict[str, str]) -> OracleRule:
        seen["n"] += 1
        if seen["n"] == 1:
            return OracleRule(TestRunStatus.INFRA_ERROR)
        return next(r for r in scenario.rules if r.matches(files))

    runner = FakeTestRunner(pick)
    result = run_scenario(scenario, workdir=tmp_path, database=db, test_runner=runner)
    assert result.status is RunStatus.FAILED
    assert result.outcome_kind is K.INFRA_ERROR
    assert result.outcome is not None
    assert result.outcome.baseline_reproduced is None
    assert result.outcome.infra_error_code == "baseline_infra_error"
    assert result.outcome.verification_policy == "fail-closed-v1"
    assert len(runner.calls) == 1  # baseline only: no patch was generated or tested


class _CancellingRunner(FakeTestRunner):
    """Cancels the run (like a user would) while the given test run is in progress."""

    def __init__(self, scenario: Scenario, db: Database, *, at_call: int) -> None:
        super().__init__(scenario.rules)
        self._runs = RunService(db)
        self._at = at_call

    def run(self, archive: bytes, *, ref: str, label: str, cancel_check=None) -> TestRunResult:  # type: ignore[no-untyped-def]
        if len(self.calls) + 1 == self._at:
            self._runs.cancel(label.rsplit("-", 1)[0])
        return super().run(archive, ref=ref, label=label, cancel_check=cancel_check)


@pytest.mark.parametrize("at_call", [1, 2])
def test_cancellation_during_tests(at_call: int, tmp_path: Path, db: Database) -> None:
    scenario = SCENARIOS["second_attempt_success"]
    runner = _CancellingRunner(scenario, db, at_call=at_call)
    result = run_scenario(scenario, workdir=tmp_path, database=db, test_runner=runner)
    assert result.status is RunStatus.CANCELLED
    assert result.outcome_kind is K.CANCELLED
    assert len(runner.calls) == at_call  # nothing runs after the cancel
    assert result.attempt_outcomes[-1] in (
        AttemptOutcome.INCOMPLETE,
        AttemptOutcome.READY_FOR_TESTING,
    )
    assert AttemptOutcome.PENDING not in result.attempt_outcomes


def test_one_outcome_row_per_run_and_summary(tmp_path: Path, db: Database) -> None:
    for name in ("name_error", "three_failures", "not_reproduced"):
        run_scenario(SCENARIOS[name], workdir=tmp_path, database=db, experiment_id="exp")
    with db.session() as session:
        outcomes = RepairOutcomeRepository(session).list_records(experiment_id="exp")
    assert sorted(o.outcome.value for o in outcomes) == [
        "FAILED_MAX_ATTEMPTS",
        "NOT_REPRODUCED",
        "VERIFIED",
    ]
    assert len({o.run_id for o in outcomes}) == 3
    verified = next(o for o in outcomes if o.outcome is K.VERIFIED)
    assert verified.total_llm_calls == 2  # analysis + one patch
    assert verified.token_source == "unavailable" or verified.total_input_tokens is not None
    assert verified.attempt_summaries
    assert verified.attempt_summaries[0]["verdict"] == "VERIFIED"


def test_decide_matches_fake_oracle_for_cheating_patch() -> None:
    """Sanity: a patch that deletes a test is a regression even if everything is green."""
    from app.domain.testing import TestCaseResult

    base = TestRunResult(
        status=TestRunStatus.FAILED,
        source_ref="a",
        tests=[
            TestCaseResult(nodeid="t::a", outcome="failed"),
            TestCaseResult(nodeid="t::b", outcome="passed"),
        ],
    )
    patched = TestRunResult(
        status=TestRunStatus.PASSED,
        source_ref="b",
        tests=[TestCaseResult(nodeid="t::b", outcome="passed")],
        total=1,
        passed=1,
    )
    assert decide(patched, compare(base, patched)).value == "REGRESSION"


def test_relative_workdir_is_supported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    result = run_scenario(SCENARIOS["name_error"], workdir=Path("relative/work"))
    assert result.status is RunStatus.VERIFIED, result.failure_reason


def test_model_decline_on_second_attempt(tmp_path: Path, db: Database) -> None:
    base = SCENARIOS["second_attempt_success"]
    decline = {
        "patch_format": "block_replacement",
        "target_files": [],
        "changes": [],
        "rationale": "cannot fix safely",
        "related_error_category": "NAME_ERROR",
        "declined": True,
        "decline_reason": "needs a design decision",
    }
    scenario = dataclasses.replace(base, patches=[base.patches[0], decline])
    result = run_scenario(scenario, workdir=tmp_path, database=db)
    assert result.status is RunStatus.UNSUPPORTED
    assert result.outcome_kind is K.MODEL_DECLINED
    assert result.failure_reason
    assert result.failure_reason.startswith("model_declined_patch")
    assert len(result.attempt_outcomes) == 2
    assert result.outcome is not None
    assert result.outcome.attempts_used == 2


def test_provider_error_during_repair_is_not_a_repair_failure(tmp_path: Path, db: Database) -> None:
    from app.llm.base import LLMRequest, LLMTimeoutError
    from app.llm.mock_provider import MockLLMProvider

    scenario = SCENARIOS["second_attempt_success"]
    scripted = scripted_provider(scenario)
    calls = {"patch": 0}

    def respond(request: LLMRequest) -> str:
        if "patch-generation component" in request.messages[0].content:
            calls["patch"] += 1
            if calls["patch"] == 2:
                raise LLMTimeoutError("model timed out")
        return scripted.generate(request).text

    provider = MockLLMProvider(respond)
    result = run_scenario(
        scenario, workdir=tmp_path, database=db, provider_factory=lambda: provider
    )
    assert result.status is RunStatus.FAILED
    assert result.outcome_kind is K.PROVIDER_ERROR
    assert result.attempt_outcomes == [AttemptOutcome.TESTS_FAILED, AttemptOutcome.ERROR]


def test_existing_snapshot_directories_are_never_reused(
    tmp_path: Path, db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A resumed experiment restarts the process-local counter while sharing the workdir: a
    repository left by the earlier session must not be reused (git commit would fail)."""
    import itertools

    import app.experiments.runner as runner_module

    scenario = SCENARIOS["name_error"]
    first = run_scenario(
        scenario, workdir=tmp_path, database=db, test_runner=FakeTestRunner(scenario.rules)
    )
    assert first.status is RunStatus.VERIFIED
    [existing] = list((tmp_path / "repos").iterdir())
    number = int(existing.name.rsplit("-", 1)[1])
    monkeypatch.setattr(runner_module, "_RUN_IDS", itertools.count(number))  # "new process"
    second = run_scenario(
        scenario, workdir=tmp_path, database=db, test_runner=FakeTestRunner(scenario.rules)
    )
    assert second.status is RunStatus.VERIFIED
    assert len(list((tmp_path / "repos").iterdir())) == 2
