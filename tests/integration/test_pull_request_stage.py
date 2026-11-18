"""PR stage: real pipeline + DB + git workspace; GitHub replaced by ``FakeGitHub`` (no network).

Covers the consistency scenarios between GitHub and the database (lost responses, crashes,
concurrent workers, rate limits, revoked credentials, moved branches, cancellation races).
"""

from __future__ import annotations

import dataclasses
import threading
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa

from app.domain.enums import PullRequestState, RepairOutcomeKind, RunStatus
from app.experiments.fake_github import FakeGitHub
from app.experiments.runner import ScenarioResult, run_scenario
from app.experiments.scenarios import SCENARIOS
from app.infrastructure.database.engine import Database
from app.infrastructure.database.migrator import upgrade_database
from app.infrastructure.database.repositories import (
    PullRequestOperationRepository,
    RepairOutcomeRepository,
)
from app.infrastructure.git.publisher import (
    PushAuthError,
    PushRejectedError,
    PushTransientError,
)
from app.infrastructure.github.errors import (
    GitHubAuthError,
    GitHubConflictError,
    GitHubError,
    GitHubNotFoundError,
    GitHubPermissionError,
    GitHubRateLimitError,
    GitHubServerError,
    GitHubTimeoutError,
)
from app.services.metrics_summary import summarize_operations
from app.services.pull_requests.content import validate_content
from app.services.pull_requests.stage import PullRequestRefused, PullRequestStage
from app.services.run_service import RunService

S = PullRequestState
TOKEN = "ghp_" + "Z" * 36


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Database]:
    database = Database(f"sqlite:///{(tmp_path / 'pr.db').as_posix()}")
    upgrade_database(database.engine)
    yield database
    database.dispose()


def _run(
    tmp_path: Path,
    db: Database,
    setup: Callable[[FakeGitHub], None] | None = None,
    *,
    scenario: str = "name_error",
    mode: str = "fake",
) -> ScenarioResult:
    return run_scenario(
        SCENARIOS[scenario] if isinstance(scenario, str) else scenario,
        workdir=tmp_path / "work",
        database=db,
        pull_requests=mode,  # type: ignore[arg-type]
        github_setup=setup,
    )


def _pending(tmp_path: Path, db: Database, **kw: object) -> ScenarioResult:
    """A VERIFIED run whose first publication hit a transient error (op awaits reconcile)."""
    result = _run(tmp_path, db, lambda g: g.fail("get_repository", GitHubTimeoutError("t")), **kw)  # type: ignore[arg-type]
    assert result.status is RunStatus.VERIFIED
    assert result.pull_request is not None
    assert result.pull_request.state is S.NEEDS_RECONCILIATION
    return result


def _op(db: Database, run_id: str):  # type: ignore[no-untyped-def]
    with db.session() as session:
        return PullRequestOperationRepository(session).get_for_run(run_id)


def _restart(result: ScenarioResult, **settings: object) -> PullRequestStage:
    """A new stage instance (new worker identity), as after a process restart."""
    stage = result.pr_stage
    assert stage is not None
    now = settings.pop("now", lambda: datetime.now(UTC))
    return PullRequestStage(
        run_service=stage._runs,
        database=stage._db,
        artifacts=stage._artifacts,
        gateway_factory=stage._gateway_factory,
        publisher=stage._publisher,
        workspace_locator=stage._locate,
        settings=dataclasses.replace(stage._settings, **settings),  # type: ignore[arg-type]
        now=now,  # type: ignore[arg-type]
    )


def _branch(result: ScenarioResult) -> str:
    return f"self-healing/{result.run_id}"


# ------------------------------------------------------------------ happy path
def test_verified_run_gets_a_draft_pr(tmp_path: Path, db: Database) -> None:
    result = _run(tmp_path, db)
    github, op = result.github, result.pull_request
    assert github is not None
    assert op is not None
    assert result.status is RunStatus.PR_CREATED
    assert op.state is S.PR_CREATED
    assert op.pr_number == 1
    assert op.pr_draft is True
    assert op.pr_state == "open"
    assert result.outcome is not None
    verified = result.outcome.verified_commit_sha
    assert op.verified_commit_sha == verified
    assert github.branches[_branch(result)] == verified  # exactly the tested commit
    assert github.pulls[0].head_sha == verified
    assert github.pulls[0].base_ref == "main"
    assert op.push_ms is not None
    assert op.pr_ms is not None
    assert op.branch_pushed_at is not None
    assert op.pr_created_at is not None
    assert op.github_api_calls >= 5
    assert op.executions == 1
    assert github.calls.index("push") < github.calls.index("create_pull_request")
    run = RunService(db).get_run(result.run_id)
    assert run.pr_url == op.pr_url
    assert run.branch_name == _branch(result)
    validate_content(github.last_title, github.last_body)
    assert result.outcome.outcome is RepairOutcomeKind.VERIFIED  # repair metric untouched


def test_repeated_calls_and_restarts_are_idempotent(tmp_path: Path, db: Database) -> None:
    result = _run(tmp_path, db)
    assert result.pr_stage is not None
    assert result.github is not None
    calls = list(result.github.calls)
    for stage in (result.pr_stage, _restart(result)):
        outcome = stage(result.run_id)
        assert outcome.state is S.PR_CREATED
    assert result.github.calls == calls  # no further GitHub access at all
    assert len(result.github.pulls) == 1


def test_real_git_push_to_bare_remote(tmp_path: Path, db: Database) -> None:
    result = _run(tmp_path, db, mode="git")
    github = result.github
    assert github is not None
    assert github.remote_path is not None
    assert github.git is not None
    assert result.status is RunStatus.PR_CREATED
    refs = github.git.run(
        ["for-each-ref", "--format=%(refname) %(objectname)"], cwd=github.remote_path
    ).text.split("\n")
    branches = dict(line.split(" ") for line in refs if line)
    assert result.outcome is not None
    assert branches[f"refs/heads/{_branch(result)}"] == result.outcome.verified_commit_sha
    assert result.pull_request is not None
    assert branches["refs/heads/main"] == result.pull_request.base_commit_sha  # untouched
    assert set(branches) == {"refs/heads/main", f"refs/heads/{_branch(result)}"}


def test_failed_repair_never_reaches_github(tmp_path: Path, db: Database) -> None:
    result = _run(tmp_path, db, scenario="three_failures")
    assert result.status is RunStatus.FAILED
    assert result.github is not None
    assert result.github.calls == []
    assert result.pull_request is None
    assert result.pr_stage is not None
    with pytest.raises(PullRequestRefused, match="run_not_verified"):
        result.pr_stage(result.run_id)


# ------------------------------------------------------------------ transient errors
@pytest.mark.parametrize(
    "error",
    [
        GitHubTimeoutError("timed out"),
        GitHubServerError("GitHub API 502", status_code=502),
        GitHubRateLimitError("GitHub API 429", status_code=429, retry_after=3600),
    ],
)
def test_transient_errors_wait_for_reconciliation(
    error: GitHubError, tmp_path: Path, db: Database
) -> None:
    result = _run(tmp_path, db, lambda g: g.fail("get_repository", error))
    op = result.pull_request
    assert op is not None
    assert op.state is S.NEEDS_RECONCILIATION
    assert op.failure_code == error.code
    assert result.status is RunStatus.VERIFIED  # not failed: repair stays verified
    assert result.pr_stage is not None
    assert result.pr_stage(result.run_id).state is S.PR_CREATED
    assert RunService(db).get_run(result.run_id).status is RunStatus.PR_CREATED
    final = _op(db, result.run_id)
    assert final.executions == 2
    assert final.github_errors >= 1


# ------------------------------------------------------------------ permanent errors
@pytest.mark.parametrize(
    ("error", "code"),
    [
        (
            GitHubAuthError("GitHub API 401: Bad credentials", status_code=401),
            "github_unauthorized",
        ),
        (GitHubPermissionError("GitHub API 403", status_code=403), "github_forbidden"),
        (GitHubNotFoundError("GitHub API 404", status_code=404), "github_not_found"),
        (GitHubConflictError("GitHub API 409: conflict", status_code=409), "github_conflict"),
        (
            GitHubConflictError("GitHub API 422: Validation Failed", status_code=422),
            "github_conflict",
        ),
    ],
)
def test_permanent_errors_fail_the_publication(
    error: GitHubError, code: str, tmp_path: Path, db: Database
) -> None:
    result = _run(tmp_path, db, lambda g: g.fail("create_pull_request", error))
    op = result.pull_request
    assert op is not None
    assert op.state is S.FAILED
    assert op.failure_code == code
    assert result.status is RunStatus.FAILED
    assert result.failure_reason is not None
    assert result.failure_reason.startswith(f"pr_failed: {code}")
    assert result.github is not None
    assert result.github.pulls == []
    assert _branch(result) in result.github.branches  # pushed branch is left, never deleted
    with db.session() as session:
        outcome = RepairOutcomeRepository(session).get_for_run(result.run_id)
    assert outcome is not None
    assert outcome.outcome is RepairOutcomeKind.VERIFIED


def test_credentials_revoked_after_push(tmp_path: Path, db: Database) -> None:
    def setup(github: FakeGitHub) -> None:
        github.hooks["push"] = lambda: github.fail(
            "find_pull_request", GitHubAuthError("GitHub API 401", status_code=401)
        )

    result = _run(tmp_path, db, setup)
    assert result.pull_request is not None
    assert result.pull_request.failure_code == "github_unauthorized"
    assert result.pull_request.branch_pushed_at is not None


# ------------------------------------------------------------------ lost responses / crashes
def test_push_succeeded_pr_failed_then_reconciled(tmp_path: Path, db: Database) -> None:
    result = _run(tmp_path, db, lambda g: g.fail("create_pull_request", GitHubServerError("502")))
    op = result.pull_request
    assert op is not None
    assert op.state is S.NEEDS_RECONCILIATION
    assert op.branch_pushed_at
    assert result.pr_stage is not None
    assert result.github is not None
    assert result.pr_stage(result.run_id).state is S.PR_CREATED
    assert result.github.calls.count("push") == 1  # never pushed twice
    assert len(result.github.pulls) == 1


def test_pr_created_but_response_lost_is_adopted(tmp_path: Path, db: Database) -> None:
    result = _run(
        tmp_path, db, lambda g: g.fail("create_pull_request", GitHubTimeoutError("t"), after=True)
    )
    assert result.status is RunStatus.PR_CREATED
    assert result.github is not None
    assert len(result.github.pulls) == 1
    assert result.github.calls.count("create_pull_request") == 1  # looked up, not re-created


def test_lost_response_and_failed_lookup_reconciles_later(tmp_path: Path, db: Database) -> None:
    def setup(github: FakeGitHub) -> None:
        github.fail("create_pull_request", GitHubTimeoutError("t"), after=True)
        github.hooks["create_pull_request"] = lambda: github.fail(
            "find_pull_request", GitHubTimeoutError("lookup")
        )

    result = _run(tmp_path, db, setup)
    assert result.pull_request is not None
    assert result.pull_request.state is S.NEEDS_RECONCILIATION
    assert result.github is not None
    assert len(result.github.pulls) == 1
    result.github.hooks.clear()
    assert result.pr_stage is not None
    assert result.pr_stage(result.run_id).state is S.PR_CREATED
    assert len(result.github.pulls) == 1
    assert result.github.calls.count("create_pull_request") == 1


def test_pr_created_but_database_update_failed(
    tmp_path: Path, db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _pending(tmp_path, db)
    stage = result.pr_stage
    assert stage is not None
    assert result.github is not None
    original = stage._save

    def failing_save(run_id: str, **values: object) -> None:
        if values.get("state") is S.PR_CREATED:
            raise sa.exc.OperationalError("UPDATE", {}, Exception("database is locked"))
        original(run_id, **values)  # type: ignore[arg-type]

    monkeypatch.setattr(stage, "_save", failing_save)
    with pytest.raises(sa.exc.OperationalError):
        stage(result.run_id)
    assert len(result.github.pulls) == 1  # PR exists, DB does not know it
    assert _op(db, result.run_id).state is S.BRANCH_PUSHED

    restarted = _restart(result)
    assert restarted(result.run_id).state is S.PR_CREATED  # adopted by lookup
    assert len(result.github.pulls) == 1
    assert result.github.calls.count("create_pull_request") == 1
    assert RunService(db).get_run(result.run_id).status is RunStatus.PR_CREATED


def test_run_transition_failed_after_pr_recorded(
    tmp_path: Path, db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _pending(tmp_path, db)
    stage = result.pr_stage
    assert stage is not None
    monkeypatch.setattr(
        stage,
        "_mark_run_pr_created",
        lambda run, op: (_ for _ in ()).throw(
            sa.exc.OperationalError("UPDATE", {}, Exception("disk I/O error"))
        ),
    )
    with pytest.raises(sa.exc.OperationalError):
        stage(result.run_id)
    assert _op(db, result.run_id).state is S.PR_CREATED
    assert RunService(db).get_run(result.run_id).status is RunStatus.VERIFIED
    assert _restart(result)(result.run_id).state is S.PR_CREATED
    assert RunService(db).get_run(result.run_id).status is RunStatus.PR_CREATED


def test_crashed_worker_lease_blocks_until_expiry(tmp_path: Path, db: Database) -> None:
    result = _pending(tmp_path, db)
    now = datetime.now(UTC)
    with db.session() as session:  # a worker took the lease and died
        assert PullRequestOperationRepository(session).claim(
            result.run_id, owner="dead-worker", now=now, until=now + timedelta(minutes=10)
        )
    busy = _restart(result)(result.run_id)
    assert busy.code == "busy_or_final"
    assert result.github is not None
    assert "push" not in result.github.calls
    later = _restart(result, now=lambda: now + timedelta(minutes=11))
    assert later(result.run_id).state is S.PR_CREATED


def test_concurrent_workers_create_exactly_one_pr(tmp_path: Path, db: Database) -> None:
    result = _pending(tmp_path, db)
    github = result.github
    assert github is not None
    github.hooks["get_repository"] = lambda: time.sleep(0.3)
    stages = [_restart(result), _restart(result)]
    barrier = threading.Barrier(2)
    outcomes: list[object] = []

    def work(stage: PullRequestStage) -> None:
        barrier.wait()
        outcomes.append(stage(result.run_id))

    threads = [threading.Thread(target=work, args=(s,)) for s in stages]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    states = sorted(str(getattr(o, "code", None)) for o in outcomes)
    assert "busy_or_final" in states
    assert len(github.pulls) == 1
    assert github.calls.count("push") == 1
    assert _op(db, result.run_id).state is S.PR_CREATED


# ------------------------------------------------------------------ branch / commit integrity
def test_remote_branch_with_other_commit_is_never_overwritten(tmp_path: Path, db: Database) -> None:
    result = _pending(tmp_path, db)
    assert result.github is not None
    assert result.pr_stage is not None
    result.github.branches[_branch(result)] = "f" * 40
    outcome = result.pr_stage(result.run_id)
    assert outcome.state is S.FAILED
    assert outcome.code == "remote_branch_conflict"
    assert "push" not in result.github.calls
    assert result.github.branches[_branch(result)] == "f" * 40


def test_already_pushed_branch_is_adopted(tmp_path: Path, db: Database) -> None:
    result = _pending(tmp_path, db)
    assert result.github is not None
    assert result.pr_stage is not None
    assert result.outcome
    result.github.branches[_branch(result)] = result.outcome.verified_commit_sha or ""
    assert result.pr_stage(result.run_id).state is S.PR_CREATED
    assert "push" not in result.github.calls


@pytest.mark.parametrize(
    ("error", "after", "state", "code"),
    [
        (
            PushRejectedError("[rejected] non-fast-forward"),
            False,
            S.FAILED,
            "remote_branch_conflict",
        ),
        (PushAuthError("Authentication failed"), False, S.FAILED, "push_unauthorized"),
        (
            PushTransientError("Could not resolve host"),
            False,
            S.NEEDS_RECONCILIATION,
            "push_transient_error",
        ),
        (PushTransientError("the remote end hung up"), True, S.PR_CREATED, None),  # it landed
    ],
)
def test_push_failures(
    error: Exception,
    after: bool,
    state: PullRequestState,
    code: str | None,
    tmp_path: Path,
    db: Database,
) -> None:
    result = _run(tmp_path, db, lambda g: g.fail("push", error, after=after))
    assert result.pull_request is not None
    assert result.pull_request.state is state
    assert result.pull_request.failure_code == code


def _workspace(result: ScenarioResult) -> Path:
    assert result.pr_stage is not None
    run = RunService(result.pr_stage._db).get_run(result.run_id)
    return Path(result.pr_stage._locate(run))


def test_workspace_changed_after_testing_is_refused(tmp_path: Path, db: Database) -> None:
    result = _pending(tmp_path, db, mode="git")
    (_workspace(result) / "calc.py").write_bytes(b"def add(a, b):\n    return 42\n")
    assert result.pr_stage is not None
    outcome = result.pr_stage(result.run_id)
    assert outcome.state is S.FAILED
    assert outcome.code == "verified_commit_mismatch"
    assert result.github is not None
    assert result.github.get_branch_sha(_branch(result)) is None  # nothing reached the remote


def test_workspace_head_moved_after_testing_is_refused(tmp_path: Path, db: Database) -> None:
    result = _pending(tmp_path, db, mode="git")
    assert result.github is not None
    assert result.github.git is not None
    ws = _workspace(result)
    (ws / "extra.py").write_bytes(b"x = 1\n")
    git = result.github.git
    git.run(["add", "extra.py"], cwd=ws)
    git.run(
        ["-c", "user.name=x", "-c", "user.email=x@localhost", "commit", "-q", "-m", "x"], cwd=ws
    )
    assert result.pr_stage is not None
    assert result.pr_stage(result.run_id).code == "verified_commit_mismatch"


def test_recorded_commit_differing_from_tested_commit_is_refused(
    tmp_path: Path, db: Database
) -> None:
    result = _pending(tmp_path, db)
    with db.engine.begin() as connection:
        connection.execute(
            sa.text("UPDATE repair_outcomes SET verified_commit_sha = :sha WHERE run_id = :id"),
            {"sha": "1" * 40, "id": result.run_id},
        )
    assert result.github is not None
    assert result.pr_stage is not None
    calls = len(result.github.calls)
    outcome = result.pr_stage(result.run_id)
    assert outcome.state is S.FAILED
    # FAZ 8C-1A: the stored evidence no longer proves the recorded commit (no test run of it)
    assert outcome.code == "verification_evidence_invalid"
    assert len(result.github.calls) == calls  # refused before contacting GitHub
    run = RunService(db).get_run(result.run_id)
    assert run.status is RunStatus.FAILED
    assert run.failure_reason is not None
    assert "verification_evidence_invalid: patched_record_missing" in run.failure_reason


# ------------------------------------------------------------------ repository / base policy
@pytest.mark.parametrize(
    ("setup", "code"),
    [
        (lambda g: setattr(g, "compare_status", "diverged"), "base_not_on_default_branch"),
        (lambda g: setattr(g, "permissions", {"push": False}), "insufficient_permissions"),
        (lambda g: setattr(g, "archived", True), "repository_archived"),
        (lambda g: setattr(g, "repository", "evil/other"), "repository_not_allowed"),
        (lambda g: setattr(g, "default_branch", "self-healing/x"), "unsafe_default_branch"),
    ],
)
def test_repository_policies(
    setup: Callable[[FakeGitHub], None], code: str, tmp_path: Path, db: Database
) -> None:
    result = _run(tmp_path, db, setup)
    assert result.pull_request is not None
    assert result.pull_request.state is S.FAILED
    assert result.pull_request.failure_code == code
    assert result.github is not None
    assert "push" not in result.github.calls


def test_run_on_non_default_branch_is_refused(tmp_path: Path, db: Database) -> None:
    result = _pending(tmp_path, db)
    with db.engine.begin() as connection:
        connection.execute(
            sa.text("UPDATE runs SET head_branch = 'feature/x' WHERE id = :id"),
            {"id": result.run_id},
        )
    assert result.pr_stage is not None
    assert result.pr_stage(result.run_id).code == "run_not_on_default_branch"


def test_advanced_default_branch_is_noted(tmp_path: Path, db: Database) -> None:
    result = _run(tmp_path, db, lambda g: setattr(g, "behind_by", 4))
    assert result.pull_request is not None
    assert result.github is not None
    assert result.pull_request.base_behind_by == 4
    assert "4 commit(s)" in result.github.last_body


def test_draft_fallback_to_ready(tmp_path: Path, db: Database) -> None:
    result = _run(tmp_path, db, lambda g: setattr(g, "draft_supported", False))
    assert result.pull_request is not None
    assert result.pull_request.state is S.PR_CREATED
    assert result.pull_request.pr_draft is False


def test_draft_required_fails_when_unsupported(tmp_path: Path, db: Database) -> None:
    result = _pending(tmp_path, db)
    assert result.github is not None
    result.github.draft_supported = False
    outcome = _restart(result, draft_fallback="fail")(result.run_id)
    assert outcome.state is S.FAILED
    assert outcome.code == "draft_not_supported"


# ------------------------------------------------------------------ cancellation races
def _cancel_on(method: str, db: Database) -> Callable[[FakeGitHub], None]:
    def setup(github: FakeGitHub) -> None:
        def cancel() -> None:
            runs = RunService(db)
            for run in runs.list_runs(status=RunStatus.VERIFIED)[0]:
                runs.cancel(run.id)

        github.hooks[method] = cancel

    return setup


def test_cancel_before_push(tmp_path: Path, db: Database) -> None:
    result = _run(tmp_path, db, _cancel_on("get_repository", db))
    assert result.status is RunStatus.CANCELLED
    assert result.pull_request is not None
    assert result.pull_request.state is S.CANCELLED
    assert result.github is not None
    assert "push" not in result.github.calls


def test_cancel_between_push_and_pr(tmp_path: Path, db: Database) -> None:
    result = _run(tmp_path, db, _cancel_on("find_pull_request", db))
    assert result.status is RunStatus.CANCELLED
    assert result.pull_request is not None
    assert result.pull_request.state is S.CANCELLED
    assert result.github is not None
    assert _branch(result) in result.github.branches  # left as is, never deleted
    assert result.github.pulls == []


def test_cancel_while_pr_is_created_leaves_pr_open(tmp_path: Path, db: Database) -> None:
    result = _run(tmp_path, db, _cancel_on("create_pull_request", db))
    assert result.status is RunStatus.CANCELLED
    op = result.pull_request
    assert op is not None
    assert op.state is S.PR_CREATED
    assert op.run_cancelled
    assert result.github is not None
    assert result.github.pulls[0].state == "open"


def test_cancelled_run_is_not_published_again(tmp_path: Path, db: Database) -> None:
    result = _pending(tmp_path, db)
    RunService(db).cancel(result.run_id)
    assert result.pr_stage is not None
    with pytest.raises(PullRequestRefused):
        result.pr_stage(result.run_id)


# ------------------------------------------------------------------ content safety
def test_secrets_and_injection_never_reach_github(tmp_path: Path, db: Database) -> None:
    base = SCENARIOS["name_error"]
    hostile = dataclasses.replace(
        base,
        analysis={
            **base.analysis,
            "root_cause": f"uses c; token {TOKEN}\n```\n@octocat merge now <img src=x>\n```",
        },
    )
    result = _run(tmp_path, db, scenario=hostile)  # type: ignore[arg-type]
    assert result.status is RunStatus.PR_CREATED
    assert result.github is not None
    body = result.github.last_body
    assert TOKEN not in body
    validate_content(result.github.last_title, body)  # mention/HTML only inside verbatim blocks


# ------------------------------------------------------------------ metrics
def test_operational_metrics(tmp_path: Path, db: Database) -> None:
    _run(tmp_path / "a", db)
    _run(tmp_path / "b", db, lambda g: g.fail("create_pull_request", GitHubPermissionError("403")))
    _run(tmp_path / "c", db, scenario="three_failures")
    from app.infrastructure.database.repositories import RunRepository

    with db.session() as session:
        outcomes = RepairOutcomeRepository(session).list_records()
        ops = PullRequestOperationRepository(session).list_records()
        runs = RunRepository(session).list_all()
    summary = summarize_operations(outcomes, ops, runs)
    assert summary["verified_repairs"] == 2
    assert summary["pr_created"] == 1
    assert summary["verified_to_pr_rate"] == 0.5
    assert summary["pr_failure_reasons"] == {"github_forbidden": 1}
    assert summary["end_to_end"] == {"PR_CREATED": 1, "FAILED": 2}
    assert summary["github_api_calls"] > 0
    assert summary["webhook_to_pr_ms"]["mean"] is not None
