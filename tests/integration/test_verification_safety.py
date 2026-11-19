"""FAZ 8C-1A: fail-closed verification (no real LLM, no real GitHub; fake runner, mock LLM).

Each test drives the real pipeline (git workspace, DB, state machine, repair controller, PR
stage backed by the in-memory GitHub double) through one infrastructure or evidence scenario
of the FAZ 8C-1A safety matrix and checks the state transitions and the safety outcome:
no VERIFIED without evidence, no push / pull request without VERIFIED, no LLM patch call on
an unhealthy baseline, infrastructure errors never reported as test failures.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa

from app.core.exceptions import ConflictError
from app.domain.enums import AttemptOutcome, PullRequestState, RepairOutcomeKind, RunStatus
from app.domain.testing import (
    InfraHealth,
    RepairVerdict,
    TestKind,
    TestRunResult,
    TestRunStatus,
    check_runner_health,
)
from app.experiments.runner import ScenarioResult, run_scenario, scripted_provider
from app.experiments.scenarios import SCENARIOS, Scenario
from app.infrastructure.database.engine import Database
from app.infrastructure.database.migrator import upgrade_database
from app.infrastructure.database.repositories import (
    AnalysisRecordRepository,
    PatchRecordRepository,
    RepairOutcomeRepository,
    RunRepository,
    TestRecordRepository,
)
from app.infrastructure.github.errors import GitHubTimeoutError
from app.services.pull_requests.stage import PullRequestRefused
from app.services.run_service import RunService
from app.services.testing.fake_runner import FakeTestRunner, OracleRule
from app.services.verification import (
    VERIFICATION_POLICY,
    assess_baseline,
    check_outcome_evidence,
)

K = RepairOutcomeKind
S = PullRequestState
SHA = "f" * 40


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Database]:
    database = Database(f"sqlite:///{(tmp_path / 'safety.db').as_posix()}")
    upgrade_database(database.engine)
    yield database
    database.dispose()


class _Tamper(FakeTestRunner):
    """Scenario oracle whose n-th test run result (1 = baseline) is altered by ``change``."""

    def __init__(
        self,
        scenario: Scenario,
        change: Callable[[TestRunResult], TestRunResult],
        *,
        when: Callable[[int], bool] = lambda n: n == 1,
        health: InfraHealth | None = None,
    ) -> None:
        super().__init__(scenario.rules, health=health)
        self._change = change
        self._when = when

    def run(self, archive: bytes, *, ref: str, label: str, cancel_check=None) -> TestRunResult:  # type: ignore[no-untyped-def]
        result = super().run(archive, ref=ref, label=label, cancel_check=cancel_check)
        return self._change(result) if self._when(len(self.calls)) else result


def _infra(code: str) -> Callable[[TestRunResult], TestRunResult]:
    return lambda r: r.model_copy(
        update={"status": TestRunStatus.INFRA_ERROR, "infra_error_code": code, "tests": []}
    )


def _status(status: TestRunStatus) -> Callable[[TestRunResult], TestRunResult]:
    return lambda r: r.model_copy(
        update={"status": status, "timed_out": status is TestRunStatus.TIMEOUT, "tests": []}
    )


def _patch_calls(provider) -> int:  # type: ignore[no-untyped-def]
    return sum(
        1 for r in provider.requests if "patch-generation component" in r.messages[0].content
    )


def _run(
    tmp_path: Path,
    db: Database,
    runner: FakeTestRunner,
    name: str = "name_error",
    **kw: object,
) -> tuple[ScenarioResult, object]:
    scenario = SCENARIOS[name]
    provider = scripted_provider(scenario)
    kw.setdefault("pull_requests", "fake")
    result = run_scenario(
        scenario,
        workdir=tmp_path,
        database=db,
        test_runner=runner,
        provider_factory=lambda: provider,
        **kw,  # type: ignore[arg-type]
    )
    return result, provider


def _records(db: Database, run_id: str):  # type: ignore[no-untyped-def]
    with db.session() as session:
        return (
            RunRepository(session).get(run_id),
            RepairOutcomeRepository(session).get_for_run(run_id),
            PatchRecordRepository(session).list_records(run_id=run_id),
            TestRecordRepository(session).list_records(run_id=run_id),
        )


def _transitions(db: Database, run_id: str) -> list[str]:
    return [t.to_status.value for t in RunService(db).list_transitions(run_id)]


def _assert_not_published(result: ScenarioResult) -> None:
    assert result.status not in (RunStatus.VERIFIED, RunStatus.PR_CREATED)
    assert result.pull_request is None
    assert result.github is not None
    assert result.github.pulls == []
    assert result.github.branches == {}


# ------------------------------------------------------------------ 0. reproduction (FAZ 8C-0)
def test_reproduction_baseline_infra_error_never_reaches_verified_or_pr(
    tmp_path: Path, db: Database
) -> None:
    """Under ``verify-v1`` this run reached PR_CREATED (draft PR for an unverified patch)."""
    scenario = SCENARIOS["name_error"]
    seen = {"n": 0}

    def pick(files: dict[str, str]) -> OracleRule:
        seen["n"] += 1
        if seen["n"] == 1:
            return OracleRule(TestRunStatus.INFRA_ERROR)
        return next(r for r in scenario.rules if r.matches(files))

    result, provider = _run(tmp_path, db, FakeTestRunner(pick))
    assert result.status is RunStatus.FAILED
    assert result.failure_reason is not None
    assert result.failure_reason.startswith("baseline_infra_error")
    assert result.outcome_kind is K.INFRA_ERROR
    _assert_not_published(result)
    assert _patch_calls(provider) == 0  # no repair attempt started
    with db.session() as session:
        assert PatchRecordRepository(session).list_records(run_id=result.run_id) == []


# ------------------------------------------------------------------ 1. Docker service down
def test_1_docker_down_stops_before_any_llm_call(tmp_path: Path, db: Database) -> None:
    down = InfraHealth(ok=False, code="docker_unavailable", detail="daemon not reachable")
    runner = FakeTestRunner(SCENARIOS["name_error"].rules, health=down)
    result, provider = _run(tmp_path, db, runner)
    assert result.status is RunStatus.FAILED
    assert (
        result.failure_reason == "infra_preflight_failed: docker_unavailable: daemon not reachable"
    )
    assert provider.requests == []  # type: ignore[attr-defined]  # no model reached
    assert runner.calls == []  # no test run either
    assert runner.health_checks == 1
    assert result.outcome is None  # the repair loop was never entered
    with db.session() as session:
        assert AnalysisRecordRepository(session).list_records(run_id=result.run_id) == []
    assert "ANALYZING" not in _transitions(db, result.run_id)
    _assert_not_published(result)


def test_1_crashing_or_invalid_health_probe_is_unhealthy() -> None:
    class Crashes:
        def health_check(self) -> InfraHealth:
            raise RuntimeError("boom")

    class Lies:
        def health_check(self) -> object:
            return True

    assert check_runner_health(Crashes()) == InfraHealth(
        ok=False, code="health_check_failed", detail="RuntimeError"
    )
    assert check_runner_health(Lies()).code == "health_check_invalid"
    assert check_runner_health(object()).ok  # pure in-memory runner: nothing to check


# ------------------------------------------------------------------ 2. container cannot start
def test_2_container_start_failure_on_baseline(tmp_path: Path, db: Database) -> None:
    runner = _Tamper(SCENARIOS["name_error"], _infra("container_failed"))
    result, provider = _run(tmp_path, db, runner)
    assert result.status is RunStatus.FAILED
    assert result.failure_reason == "baseline_infra_error: container_failed"
    assert result.outcome is not None
    assert result.outcome.outcome is K.INFRA_ERROR
    assert result.outcome.infra_error_code == "baseline_infra_error"
    assert result.attempt_outcomes == [AttemptOutcome.ERROR]
    assert _patch_calls(provider) == 0
    assert len(runner.calls) == 1
    _assert_not_published(result)


# ------------------------------------------------------------------ 3. baseline timeout
def test_3_baseline_timeout_is_not_a_test_failure(tmp_path: Path, db: Database) -> None:
    runner = _Tamper(SCENARIOS["name_error"], _status(TestRunStatus.TIMEOUT))
    result, provider = _run(tmp_path, db, runner)
    assert result.status is RunStatus.FAILED
    assert result.failure_reason is not None
    assert result.failure_reason.startswith("baseline_timeout")
    assert result.outcome is not None
    assert result.outcome.outcome is K.INFRA_ERROR  # never FAILED_MAX_ATTEMPTS / test failure
    assert result.outcome.infra_error_code == "baseline_timeout"
    assert result.outcome.baseline_reproduced is None
    assert _patch_calls(provider) == 0
    _assert_not_published(result)


# ------------------------------------------------------------ 4. baseline result missing/corrupt
@pytest.mark.parametrize(
    ("change", "code"),
    [
        # FAILED without any reported failing test (e.g. the report was never written)
        (
            lambda r: r.model_copy(update={"tests": [], "total": 0, "failed": 0}),
            "baseline_result_incomplete",
        ),
        # a result that belongs to another commit
        (lambda r: r.model_copy(update={"source_ref": SHA}), "baseline_identity_mismatch"),
        # the runner could not read the report (infrastructure)
        (_infra("report_missing"), "baseline_infra_error"),
    ],
)
def test_4_missing_or_corrupt_baseline_result(
    change: Callable[[TestRunResult], TestRunResult], code: str, tmp_path: Path, db: Database
) -> None:
    result, provider = _run(tmp_path, db, _Tamper(SCENARIOS["name_error"], change))
    assert result.status is RunStatus.FAILED
    assert result.failure_reason is not None
    assert result.failure_reason.startswith(code)
    assert result.outcome is not None
    assert result.outcome.infra_error_code == code
    assert _patch_calls(provider) == 0
    _assert_not_published(result)


def test_4_assess_baseline_rules() -> None:
    ok = TestRunResult(status=TestRunStatus.FAILED, source_ref="a", total=1, failed=1, tests=[])
    assert assess_baseline(None, expected_ref="a").code == "baseline_missing"
    assert assess_baseline(ok, expected_ref="a").code == "baseline_result_incomplete"
    for status, decision in (
        (TestRunStatus.PASSED, "not_reproduced"),
        (TestRunStatus.NO_TESTS, "not_reproduced"),
        (TestRunStatus.COLLECTION_ERROR, "reproduced"),
        (TestRunStatus.INSTALL_FAILED, "reproduced"),
        (TestRunStatus.INFRA_ERROR, "unverifiable"),
        (TestRunStatus.TIMEOUT, "unverifiable"),
        (TestRunStatus.CANCELLED, "unverifiable"),
    ):
        result = TestRunResult(status=status, source_ref="a")
        assert assess_baseline(result, expected_ref="a").decision == decision, status


# ------------------------------------------------------------------ 5. baseline collection error
def test_5_baseline_collection_error_is_a_reproduced_failure(tmp_path: Path, db: Database) -> None:
    result, _ = _run(tmp_path, db, FakeTestRunner(SCENARIOS["syntax_error"].rules), "syntax_error")
    assert result.outcome_kind is K.VERIFIED, result.failure_reason
    assert result.status is RunStatus.PR_CREATED
    _, outcome, _, tests = _records(db, result.run_id)
    baseline = next(t for t in tests if t.kind is TestKind.BASELINE)
    assert baseline.status is TestRunStatus.COLLECTION_ERROR
    assert outcome is not None
    assert outcome.verification_policy == VERIFICATION_POLICY
    assert outcome.verification_evidence is not None
    assert outcome.verification_evidence["baseline_record_id"] == baseline.id


# ------------------------------------------------------------------ 6. baseline assertion failure
def test_6_assertion_failure_baseline_verifies_with_stored_evidence(
    tmp_path: Path, db: Database
) -> None:
    result, provider = _run(tmp_path, db, FakeTestRunner(SCENARIOS["name_error"].rules))
    assert result.outcome_kind is K.VERIFIED
    assert result.status is RunStatus.PR_CREATED
    assert _transitions(db, result.run_id)[-3:] == ["TESTING", "VERIFIED", "PR_CREATED"]
    run, outcome, patches, tests = _records(db, result.run_id)
    assert outcome is not None
    evidence = outcome.verification_evidence
    assert evidence is not None
    patched = next(t for t in tests if t.kind is TestKind.PATCHED)
    applied = next(p for p in patches if p.result_commit_sha)
    assert evidence == {
        "policy": "fail-closed-v1",
        "commit_sha": outcome.verified_commit_sha,
        "baseline_record_id": next(t.id for t in tests if t.kind is TestKind.BASELINE),
        "base_commit_sha": run.head_sha,
        "patched_record_id": patched.id,
        "patch_record_id": applied.id,
        "patch_sha256": outcome.final_patch_sha256,
    }
    assert patched.source_ref == applied.result_commit_sha == outcome.verified_commit_sha
    assert check_outcome_evidence(run, outcome, patches, tests).ok
    assert _patch_calls(provider) == 1


# ------------------------------------------------------------------ 7. patched timeout
def test_7_patched_timeout_never_verifies(tmp_path: Path, db: Database) -> None:
    runner = _Tamper(SCENARIOS["name_error"], _status(TestRunStatus.TIMEOUT), when=lambda n: n >= 2)
    result, _ = _run(tmp_path, db, runner)
    assert result.status is RunStatus.FAILED
    _, outcome, _, tests = _records(db, result.run_id)
    assert outcome is not None
    assert outcome.outcome is not K.VERIFIED
    assert outcome.verified_commit_sha is None
    patched = [t for t in tests if t.kind is TestKind.PATCHED]
    assert patched
    assert {t.verdict for t in patched} == {RepairVerdict.TIMEOUT}
    _assert_not_published(result)


# ------------------------------------------------------------------ 8. patched infrastructure error
def test_8_patched_infra_error_is_not_blamed_on_the_patch(tmp_path: Path, db: Database) -> None:
    runner = _Tamper(SCENARIOS["name_error"], _infra("container_failed"), when=lambda n: n == 2)
    result, provider = _run(tmp_path, db, runner)
    assert result.status is RunStatus.FAILED
    assert result.failure_reason is not None
    assert result.failure_reason.startswith("test_infra_error: container_failed")
    assert result.outcome is not None
    assert result.outcome.outcome is K.INFRA_ERROR  # not FAILED_MAX_ATTEMPTS / TESTS_FAILED
    assert result.attempt_outcomes == [AttemptOutcome.ERROR]
    assert _patch_calls(provider) == 1  # the run stopped; no further attempt
    _assert_not_published(result)


# ------------------------------------------------------------------ 9. patched collection error
def test_9_patched_collection_error_is_a_test_failure(tmp_path: Path, db: Database) -> None:
    def collection(r: TestRunResult) -> TestRunResult:
        return r.model_copy(update={"status": TestRunStatus.COLLECTION_ERROR, "exit_code": 2})

    runner = _Tamper(SCENARIOS["name_error"], collection, when=lambda n: n >= 2)
    result, _ = _run(tmp_path, db, runner)
    assert result.status is RunStatus.FAILED
    _, outcome, _, tests = _records(db, result.run_id)
    assert outcome is not None
    assert outcome.outcome is not K.VERIFIED
    patched = [t for t in tests if t.kind is TestKind.PATCHED]
    assert patched
    assert all(t.verdict is not RepairVerdict.VERIFIED for t in patched)
    assert AttemptOutcome.TESTS_FAILED in result.attempt_outcomes
    _assert_not_published(result)


# ----------------------------------------------------------- 10. pass without verified baseline
def test_10_passing_patch_without_verified_baseline_is_not_verified(
    tmp_path: Path, db: Database
) -> None:
    runner = FakeTestRunner(SCENARIOS["name_error"].rules)
    result, _ = _run(tmp_path, db, runner, run_baseline=False)
    assert result.status is RunStatus.FAILED
    assert result.failure_reason is not None
    assert result.failure_reason.startswith("verification_unavailable")
    assert result.outcome is not None
    assert result.outcome.outcome is K.PASSED_UNVERIFIED_BASELINE  # recorded, never VERIFIED
    assert result.outcome.verified_commit_sha is None
    assert "VERIFIED" not in _transitions(db, result.run_id)
    _assert_not_published(result)


# ------------------------------------------------------------------ 11. foreign commit identity
def test_11_passing_result_for_another_commit_is_rejected(tmp_path: Path, db: Database) -> None:
    runner = _Tamper(
        SCENARIOS["name_error"],
        lambda r: r.model_copy(update={"source_ref": SHA}),
        when=lambda n: n == 2,
    )
    result, _ = _run(tmp_path, db, runner)
    assert result.status is RunStatus.FAILED
    assert result.failure_reason is not None
    assert result.failure_reason.startswith("test_infra_error: test_result_identity_mismatch")
    assert result.outcome is not None
    assert result.outcome.outcome is K.INFRA_ERROR
    _assert_not_published(result)


@pytest.mark.parametrize(
    ("sql", "code"),
    [
        (
            "UPDATE patch_records SET patch_sha256 = 'x' WHERE applied = 1",
            "patch_identity_mismatch",
        ),
        (
            "UPDATE patch_records SET base_commit_sha = :sha WHERE applied = 1",
            "patch_identity_mismatch",
        ),
        (
            "UPDATE test_records SET source_ref = :sha WHERE kind = 'PATCHED'",
            "patched_record_missing",
        ),
        (
            "UPDATE test_records SET verdict = 'TESTS_FAILED' WHERE kind = 'PATCHED'",
            "patched_result_invalid",
        ),
        (
            "UPDATE test_records SET infra_error_code = 'x' WHERE kind = 'PATCHED'",
            "patched_result_invalid",
        ),
        (
            "UPDATE test_records SET status = 'INFRA_ERROR' WHERE kind = 'BASELINE'",
            "baseline_not_reproduced",
        ),
        (
            "UPDATE test_records SET source_ref = :sha WHERE kind = 'BASELINE'",
            "baseline_identity_mismatch",
        ),
        ("DELETE FROM test_records WHERE kind = 'BASELINE'", "baseline_record_count"),
        (
            "UPDATE repair_outcomes SET outcome = 'PASSED_UNVERIFIED_BASELINE'",
            "outcome_not_verified",
        ),
        ("UPDATE repair_outcomes SET verified_commit_sha = NULL", "verified_commit_missing"),
        ("DELETE FROM repair_outcomes", "outcome_missing"),
    ],
)
def test_11_every_evidence_mismatch_is_detected(
    sql: str, code: str, tmp_path: Path, db: Database
) -> None:
    result, _ = _run(
        tmp_path, db, FakeTestRunner(SCENARIOS["name_error"].rules), pull_requests="off"
    )
    assert result.status is RunStatus.VERIFIED
    with db.engine.begin() as connection:
        connection.execute(sa.text("PRAGMA foreign_keys=OFF"))
        connection.execute(sa.text(sql), {"sha": SHA})
    check = check_outcome_evidence(*_records(db, result.run_id))
    assert (check.ok, check.code) == (False, code)


def test_11_workspace_head_differing_from_patch_commit_is_not_tested(
    tmp_path: Path, db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys

    from app.infrastructure.git.workspace import GitWorkspace

    real = GitWorkspace.head_sha

    def head_sha(self: GitWorkspace) -> str:
        # Only the controller's pre-test identity check sees a foreign HEAD.
        return SHA if sys._getframe(1).f_code.co_name == "_test" else real(self)

    monkeypatch.setattr(GitWorkspace, "head_sha", head_sha)
    runner = FakeTestRunner(SCENARIOS["name_error"].rules)
    result, _ = _run(tmp_path, db, runner)
    assert result.status is RunStatus.FAILED
    assert result.failure_reason is not None
    assert result.failure_reason.startswith("workspace_identity_mismatch")
    assert result.outcome is not None
    assert result.outcome.outcome is K.INFRA_ERROR
    assert [label.rsplit("-", 1)[-1] for label, _ in runner.calls] == ["baseline"]  # untested
    _assert_not_published(result)


def test_11_inconsistent_evidence_at_the_verified_decision_fails_closed(
    tmp_path: Path, db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The last gate before TESTING -> VERIFIED: whatever the tests said, no evidence, no
    VERIFIED (simulated with an evidence check that reports a broken patch identity)."""
    import app.services.repair_controller as controller
    from app.services.verification import EvidenceCheck

    monkeypatch.setattr(
        controller,
        "check_evidence",
        lambda *a, **k: EvidenceCheck(False, "patch_identity_mismatch", "patch_hash"),
    )
    result, _ = _run(tmp_path, db, FakeTestRunner(SCENARIOS["name_error"].rules))
    assert result.status is RunStatus.FAILED
    assert result.failure_reason == (
        "verification_evidence_invalid:patch_identity_mismatch: patch_hash"
    )
    assert result.outcome is not None
    assert result.outcome.outcome is K.INFRA_ERROR
    assert result.outcome.verified_commit_sha is None
    assert "VERIFIED" not in _transitions(db, result.run_id)
    _assert_not_published(result)


# ------------------------------------------------------------------ 12. crash after verification
def test_12_crash_between_verified_and_outcome_is_failed_on_restart(
    tmp_path: Path, db: Database
) -> None:
    result, _ = _run(
        tmp_path, db, FakeTestRunner(SCENARIOS["name_error"].rules), pull_requests="off"
    )
    keep, _ = _run(tmp_path, db, FakeTestRunner(SCENARIOS["name_error"].rules), pull_requests="off")
    assert result.status is keep.status is RunStatus.VERIFIED
    # Simulated crash: the status became VERIFIED but the outcome row was never written.
    with db.engine.begin() as connection:
        connection.execute(
            sa.text("DELETE FROM repair_outcomes WHERE run_id = :id"), {"id": result.run_id}
        )
    runs = RunService(db)
    assert runs.recover_interrupted_runs() == 1
    crashed = runs.get_run(result.run_id)
    assert crashed.status is RunStatus.FAILED
    assert crashed.failure_reason is not None
    assert crashed.failure_reason.startswith("verification_evidence_missing: outcome_missing")
    # a VERIFIED run with complete evidence is restored unchanged (and may be published)
    assert runs.get_run(keep.run_id).status is RunStatus.VERIFIED
    assert runs.recover_interrupted_runs() == 0  # idempotent


def test_12_restart_with_tampered_evidence_is_failed(tmp_path: Path, db: Database) -> None:
    result, _ = _run(
        tmp_path, db, FakeTestRunner(SCENARIOS["name_error"].rules), pull_requests="off"
    )
    with db.engine.begin() as connection:
        connection.execute(
            sa.text(
                "UPDATE test_records SET verdict = 'PASSED_UNVERIFIED_BASELINE'"
                " WHERE kind = 'PATCHED'"
            )
        )
    runs = RunService(db)
    assert runs.recover_interrupted_runs() == 1
    run = runs.get_run(result.run_id)
    assert run.status is RunStatus.FAILED
    assert run.failure_reason is not None
    assert "patched_result_invalid" in run.failure_reason


# ------------------------------------------------------------------ 13. repeated or late events
def test_13_repeated_and_late_events_cannot_publish_or_verify(tmp_path: Path, db: Database) -> None:
    # (a) a verified run published once; the PR job delivered again is idempotent
    good, _ = _run(tmp_path, db, FakeTestRunner(SCENARIOS["name_error"].rules))
    assert good.status is RunStatus.PR_CREATED
    assert good.pr_stage is not None
    assert good.github is not None
    calls = list(good.github.calls)
    again = good.pr_stage(good.run_id)
    assert again.state is S.PR_CREATED
    assert len(good.github.pulls) == 1
    assert "create_pull_request" not in good.github.calls[len(calls) :]

    # (b) a late PR job for a run that failed closed is refused before GitHub is contacted
    bad, _ = _run(tmp_path, db, _Tamper(SCENARIOS["name_error"], _infra("container_failed")))
    assert bad.status is RunStatus.FAILED
    assert bad.pr_stage is not None
    with pytest.raises(PullRequestRefused) as refused:
        bad.pr_stage(bad.run_id)
    assert refused.value.code == "run_not_verified"
    assert bad.github is not None
    assert bad.github.calls == []

    # (c) a late "verified" transition on a terminal run is illegal (state machine)
    with pytest.raises(ConflictError):
        RunService(db).transition(bad.run_id, RunStatus.VERIFIED)
    assert RunService(db).get_run(bad.run_id).status is RunStatus.FAILED


# ------------------------------------------------------------------ 14. PR evidence gate
@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE test_records SET verdict = 'TESTS_FAILED' WHERE kind = 'PATCHED'",
        "UPDATE test_records SET status = 'INFRA_ERROR' WHERE kind = 'BASELINE'",
        "UPDATE patch_records SET patch_sha256 = 'x' WHERE applied = 1",
        "UPDATE repair_outcomes SET outcome = 'PASSED_UNVERIFIED_BASELINE'",
    ],
)
def test_14_pr_stage_checks_evidence_before_any_push(
    sql: str, tmp_path: Path, db: Database
) -> None:
    # A VERIFIED run whose first publication hit a transient GitHub error: it waits for the
    # (idempotent) PR job to run again, which re-checks the evidence before contacting GitHub.
    result, _ = _run(
        tmp_path,
        db,
        FakeTestRunner(SCENARIOS["name_error"].rules),
        github_setup=lambda g: g.fail("get_repository", GitHubTimeoutError("t")),
    )
    assert result.status is RunStatus.VERIFIED
    assert result.pull_request is not None
    assert result.pull_request.state is S.NEEDS_RECONCILIATION
    with db.engine.begin() as connection:
        connection.execute(sa.text(sql))
    assert result.github is not None
    assert result.pr_stage is not None
    calls = len(result.github.calls)
    outcome = result.pr_stage(result.run_id)
    assert outcome.state is S.FAILED
    assert outcome.code in ("verification_evidence_invalid", "repair_not_verified")
    assert len(result.github.calls) == calls  # nothing was pushed or created
    assert result.github.branches == {}
    assert result.github.pulls == []
    assert RunService(db).get_run(result.run_id).status is RunStatus.FAILED
