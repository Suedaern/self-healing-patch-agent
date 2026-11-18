"""PR stage: publishes a VERIFIED repair as a repair branch + (draft) pull request.

The stage is **idempotent** and safe to re-run at any time (after a crash, a lost response,
a transient GitHub error or by an operator): GitHub and the database share no transaction,
so the stage keeps a persistent ``pull_request_operations`` record and **always reads the
remote state before writing**:

1. Preconditions: run is ``VERIFIED``; the verified commit recorded by the repair loop equals
   the commit of the successful test record; branch is ``self-healing/<run-id>``; repository is
   the allowlisted one; the run's commit is on the default branch.
2. Lease: a conditional UPDATE gives one worker exclusive access (concurrent calls return).
3. Branch: if the remote branch exists it must point to the verified commit (adopted, never
   overwritten); otherwise the exact commit is pushed without force and re-read to confirm.
4. Pull request: an existing PR for the branch is adopted; otherwise one is created (draft if
   configured). A timeout/5xx during creation is never blindly retried: the PR is looked up;
   if still unknown the operation waits for reconciliation (next execution looks up first;
   GitHub itself also refuses a second open PR for the same head/base).
5. Run ``VERIFIED -> PR_CREATED``. If the run was cancelled meanwhile the PR is recorded but
   left open on GitHub (cancellation never closes or deletes remote objects).

Failure classes: permanent (auth, permissions, conflicts, policy refusals) -> operation
``FAILED`` and run ``FAILED (pr_failed: ...)``; transient/ambiguous -> ``NEEDS_RECONCILIATION``
and the run stays ``VERIFIED``. The repair outcome (Repair Success Rate) is never changed here.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal, TypeVar

from sqlalchemy.exc import IntegrityError

from app.core.exceptions import ConflictError
from app.core.security import redact_secrets
from app.domain.branches import is_repair_branch, is_safe_branch_name, repair_branch_name
from app.domain.ci import GitHubCallStats, PullRequestInfo
from app.domain.enums import PullRequestState, RepairOutcomeKind, RunStatus
from app.domain.interfaces import BranchPublisher, PullRequestGateway
from app.domain.models import PullRequestOperation, RepairOutcome, Run, RunUpdate, TestRecord
from app.domain.testing import SUCCESS_VERDICTS, TestKind
from app.infrastructure.database.engine import Database
from app.infrastructure.database.repositories import (
    AnalysisRecordRepository,
    PatchRecordRepository,
    PullRequestOperationRepository,
    RepairOutcomeRepository,
    TestRecordRepository,
)
from app.infrastructure.git.publisher import GitPushError, PushRefusedError, PushRejectedError
from app.infrastructure.github.errors import (
    GitHubConflictError,
    GitHubError,
    GitHubNotFoundError,
)
from app.infrastructure.storage.artifacts import ArtifactStore
from app.services.pull_requests.content import (
    PullRequestContentError,
    PullRequestFacts,
    render_body,
    render_title,
    validate_content,
)
from app.services.run_service import RunService
from app.services.stage_support import finish
from app.services.verification import check_outcome_evidence

logger = logging.getLogger(__name__)

S = PullRequestState
ResultT = TypeVar("ResultT")
GatewayFactory = Callable[[], PullRequestGateway]
WorkspaceLocator = Callable[[Run], str]


@dataclass(frozen=True, slots=True)
class PullRequestSettings:
    repository: str
    draft: bool = True
    draft_fallback: Literal["ready", "fail"] = "ready"
    lease_seconds: int = 600
    experiment_id: str | None = None


@dataclass(frozen=True, slots=True)
class PullRequestResult:
    state: PullRequestState | None
    pr_url: str | None = None
    code: str | None = None
    detail: str | None = None


class PullRequestRefused(Exception):  # noqa: N818 - domain signal
    """The run is not eligible for a PR (raised before anything is recorded)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class _Permanent(Exception):  # noqa: N818 - internal control flow
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


class _Transient(_Permanent):
    pass


class _Stop(Exception):  # noqa: N818 - cancelled or lease lost
    pass


_TRANSIENT_GITHUB = ("github_rate_limited", "github_server_error", "github_timeout")
_TRANSIENT_GITHUB_CODES = (*_TRANSIENT_GITHUB, "github_connection_error")


class PullRequestStage:
    def __init__(
        self,
        *,
        run_service: RunService,
        database: Database,
        artifacts: ArtifactStore,
        gateway_factory: GatewayFactory,
        publisher: BranchPublisher,
        workspace_locator: WorkspaceLocator,
        settings: PullRequestSettings,
        clock: Callable[[], float] = time.perf_counter,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        owner: str | None = None,
    ) -> None:
        self._runs = run_service
        self._db = database
        self._artifacts = artifacts
        self._gateway_factory = gateway_factory
        self._publisher = publisher
        self._locate = workspace_locator
        self._settings = settings
        self._clock = clock
        self._now = now
        self._owner = owner or f"worker-{uuid.uuid4().hex[:12]}"

    # ------------------------------------------------------------------ entry point
    def __call__(self, run_id: str) -> PullRequestResult:
        run = self._runs.get_run(run_id)
        op = self._get_op(run_id)
        if run.status is RunStatus.PR_CREATED and op is not None:
            return self._result(op)
        if run.status is not RunStatus.VERIFIED:
            raise PullRequestRefused(
                "run_not_verified", f"run is {run.status.value}; only VERIFIED runs get a PR"
            )
        if op is not None and op.state is S.PR_CREATED:
            self._mark_run_pr_created(run, op)  # "PR created, DB update failed" recovery
            return self._result(self._get_op(run_id) or op)
        if op is not None and op.state in (S.FAILED, S.CANCELLED):
            return self._result(op)

        op = op or self._create_op(run)
        now = self._now()
        with self._db.session() as session:
            claimed = PullRequestOperationRepository(session).claim(
                run_id,
                owner=self._owner,
                now=now,
                until=now + timedelta(seconds=self._settings.lease_seconds),
            )
        if not claimed:
            current = self._get_op(run_id) or op
            logger.info("pull request operation busy or final", extra={"run_id": run_id})
            return PullRequestResult(current.state, current.pr_url, code="busy_or_final")

        gateway: PullRequestGateway | None = None
        try:
            # Preconditions first: a refused run never contacts GitHub.
            outcome, final = self._verified_commit(run)
            gateway = self._github(self._gateway_factory)
            self._publish(run, outcome, final, gateway)
        except _Stop:
            pass
        except _Transient as exc:
            self._save(
                run_id,
                state=S.NEEDS_RECONCILIATION,
                failure_code=exc.code,
                failure_detail=redact_secrets(exc.detail)[:1000],
            )
            logger.warning(
                "pull request needs reconciliation", extra={"run_id": run_id, "code": exc.code}
            )
        except _Permanent as exc:
            self._fail(run, exc)
        finally:
            stats = gateway.stats if gateway is not None else GitHubCallStats()
            self._save(
                run_id,
                github_api_calls=self._get_op_field(run_id, "github_api_calls") + stats.calls,
                github_errors=self._get_op_field(run_id, "github_errors") + stats.errors,
                github_retries=self._get_op_field(run_id, "github_retries") + stats.retries,
                lease_owner=None,
                lease_expires_at=None,
                release=True,
            )
            if gateway is not None:
                gateway.close()
        final_op = self._get_op(run_id)
        assert final_op is not None  # noqa: S101 - created above
        return self._result(final_op)

    # ------------------------------------------------------------------ publication
    def _publish(
        self, run: Run, outcome: RepairOutcome, final: TestRecord, gateway: PullRequestGateway
    ) -> None:
        sha = outcome.verified_commit_sha or ""
        branch = repair_branch_name(run.id)
        self._check_cancel(run.id)
        base_branch, behind = self._check_repository(run, gateway)
        self._save(run.id, base_branch=base_branch, base_behind_by=behind)

        op = self._get_op(run.id)
        assert op is not None  # noqa: S101
        if op.branch_pushed_at is None:
            self._push(run, sha, branch, gateway)

        self._check_cancel(run.id)
        pr_started = self._clock()
        pull = self._github(lambda: gateway.find_pull_request(branch, base_branch))
        if pull is None:
            facts = self._facts(run, outcome, final, base_branch, behind)
            title, body = render_title(facts), render_body(facts)
            try:
                validate_content(title, body)
            except PullRequestContentError as exc:
                raise _Permanent("pr_content_rejected", str(exc)) from exc
            self._artifacts.write_json(
                run.id, "pull_request_content.json", {"title": title, "body": body}
            )
            self._check_cancel(run.id)
            pull = self._create(gateway, title, body, branch, base_branch)
        if pull.head_sha != sha:
            raise _Permanent(
                "pr_head_mismatch", "pull request head differs from the verified commit"
            )
        self._save(
            run.id,
            state=S.PR_CREATED,
            pr_number=pull.number,
            pr_url=pull.html_url[:500],
            pr_draft=pull.draft,
            pr_state="merged" if pull.merged else pull.state,
            pr_ms=max(0, round((self._clock() - pr_started) * 1000)),
            pr_created_at=self._now(),
            failure_code=None,
            failure_detail=None,
        )
        self._artifacts.write_json(
            run.id,
            "pull_request.json",
            {
                "number": pull.number,
                "url": pull.html_url,
                "draft": pull.draft,
                "head": branch,
                "base": base_branch,
                "commit": sha,
            },
        )
        op = self._get_op(run.id)
        assert op is not None  # noqa: S101
        self._mark_run_pr_created(run, op)

    def _check_repository(self, run: Run, gateway: PullRequestGateway) -> tuple[str, int]:
        repo = self._github(gateway.get_repository)
        if repo.full_name.lower() != self._settings.repository.lower() or (
            run.repository.lower() != self._settings.repository.lower()
        ):
            raise _Permanent("repository_not_allowed", "run repository is not the configured one")
        if repo.archived:
            raise _Permanent("repository_archived", "repository is archived")
        if repo.permissions is not None and not repo.permissions.get("push", False):
            raise _Permanent("insufficient_permissions", "token cannot push to the repository")
        base_branch = repo.default_branch
        if is_repair_branch(base_branch) or not is_safe_branch_name(base_branch):
            raise _Permanent("unsafe_default_branch", f"unexpected default branch {base_branch!r}")
        if run.head_branch and run.head_branch != base_branch:
            raise _Permanent(
                "run_not_on_default_branch",
                f"failing run was on {run.head_branch!r}, not on {base_branch!r}",
            )
        base_head = self._github(lambda: gateway.get_branch_sha(base_branch))
        if base_head is None:
            raise _Permanent("default_branch_missing", f"{base_branch!r} not found")
        self._save(run.id, base_branch_sha=base_head)
        compare = self._github(lambda: gateway.compare_commits(base_head, run.head_sha or ""))
        if compare.status not in ("behind", "identical"):
            raise _Permanent(
                "base_not_on_default_branch",
                f"failing commit is not contained in {base_branch!r} (status {compare.status})",
            )
        return base_branch, compare.behind_by

    def _push(self, run: Run, sha: str, branch: str, gateway: PullRequestGateway) -> None:
        started = self._clock()
        remote = self._github(lambda: gateway.get_branch_sha(branch))
        if remote is None:
            self._check_cancel(run.id)
            try:
                path = self._locate(run)
            except Exception as exc:
                raise _Permanent(
                    "verified_commit_unavailable", f"workspace not available: {exc}"
                ) from exc
            try:
                self._publisher.push(path, sha, branch)
            except PushRefusedError as exc:
                raise _Permanent("verified_commit_mismatch", exc.message) from exc
            except GitPushError as exc:
                # The push may have succeeded even if the client saw an error: look first.
                remote = self._github(lambda: gateway.get_branch_sha(branch))
                if remote != sha:
                    if isinstance(exc, PushRejectedError):
                        raise _Permanent("remote_branch_conflict", exc.message) from exc
                    if exc.transient:
                        raise _Transient(exc.code, exc.message) from exc
                    raise _Permanent(exc.code, exc.message) from exc
            remote = self._github(lambda: gateway.get_branch_sha(branch))
        if remote != sha:
            raise _Permanent(
                "remote_branch_conflict",
                "remote repair branch exists with a different commit (never overwritten)",
            )
        self._save(
            run.id,
            state=S.BRANCH_PUSHED,
            push_ms=max(0, round((self._clock() - started) * 1000)),
            branch_pushed_at=self._now(),
        )
        self._runs.annotate(run.id, RunUpdate(branch_name=branch))
        logger.info("repair branch published", extra={"run_id": run.id, "branch": branch})

    def _create(
        self, gateway: PullRequestGateway, title: str, body: str, branch: str, base: str
    ) -> PullRequestInfo:
        draft = self._settings.draft
        for _ in range(2):
            try:
                return gateway.create_pull_request(
                    title=title, body=body, head_branch=branch, base_branch=base, draft=draft
                )
            except GitHubConflictError as exc:
                existing = self._github(lambda: gateway.find_pull_request(branch, base))
                if existing is not None:
                    return existing
                if draft and "draft" in exc.message.lower():
                    if self._settings.draft_fallback == "fail":
                        raise _Permanent("draft_not_supported", exc.message) from exc
                    draft = False
                    continue
                raise _Permanent(exc.code, exc.message) from exc
            except GitHubError as exc:
                if exc.code not in _TRANSIENT_GITHUB_CODES:
                    raise _Permanent(exc.code, exc.message) from exc
                # Outcome unknown (timeout / 5xx after send): look, never blindly re-create.
                existing = self._github(lambda: gateway.find_pull_request(branch, base))
                if existing is not None:
                    return existing
                raise _Transient(
                    exc.code, f"pull request creation unconfirmed: {exc.message}"
                ) from exc
        raise _Permanent("pr_creation_failed", "could not create the pull request")

    # ------------------------------------------------------------------ preconditions
    def _verified_commit(self, run: Run) -> tuple[RepairOutcome, TestRecord]:
        with self._db.session() as session:
            outcome = RepairOutcomeRepository(session).get_for_run(run.id)
            tests = TestRecordRepository(session).list_records(run_id=run.id)
            patches = PatchRecordRepository(session).list_records(run_id=run.id)
        # Fail-closed (FAZ 8C-1A): only a VERIFIED outcome whose stored evidence still proves
        # the repair may be pushed; PASSED_UNVERIFIED_BASELINE is never published.
        if outcome is None or outcome.outcome is not RepairOutcomeKind.VERIFIED:
            raise _Permanent("repair_not_verified", "no verified repair outcome recorded")
        check = check_outcome_evidence(run, outcome, patches, tests)
        if not check.ok:
            raise _Permanent("verification_evidence_invalid", f"{check.code}: {check.detail}"[:500])
        sha = outcome.verified_commit_sha
        if not sha or len(sha) != 40:
            raise _Permanent("verified_commit_missing", "no verified commit recorded")
        passing = [t for t in tests if t.kind is TestKind.PATCHED and t.verdict in SUCCESS_VERDICTS]
        if not passing or passing[-1].source_ref != sha:
            raise _Permanent(
                "verified_commit_mismatch",
                "the commit to publish is not the commit whose tests passed",
            )
        expected_branch = repair_branch_name(run.id)
        if run.branch_name not in (None, expected_branch):
            raise _Permanent("unexpected_branch", f"run branch {run.branch_name!r} is not allowed")
        if run.repository.lower() != self._settings.repository.lower():
            raise _Permanent("repository_not_allowed", "run repository is not the configured one")
        return outcome, passing[-1]

    def _facts(
        self, run: Run, outcome: RepairOutcome, final: TestRecord, base_branch: str, behind: int
    ) -> PullRequestFacts:
        with self._db.session() as session:
            analyses = AnalysisRecordRepository(session).list_records(run_id=run.id)
            patches = PatchRecordRepository(session).list_records(run_id=run.id)
            tests = TestRecordRepository(session).list_records(run_id=run.id)
        stored = analyses[-1].result if analyses and analyses[-1].result else {}
        # ValidatedAnalysis dump: the model's answer is nested under "result".
        nested = stored.get("result")
        analysis = nested if isinstance(nested, dict) else stored
        patch = next(
            (p for p in reversed(patches) if p.result_commit_sha == final.source_ref), None
        )
        proposal = (patch.proposal if patch else None) or {}
        baseline = next((t for t in tests if t.kind is TestKind.BASELINE), None)
        return PullRequestFacts(
            run_id=run.id,
            repository=run.repository,
            workflow_name=run.workflow_name,
            workflow_run_id=run.workflow_run_id,
            base_branch=base_branch,
            base_commit_sha=run.head_sha or "",
            verified_commit_sha=outcome.verified_commit_sha or "",
            base_behind_by=behind,
            error_category=outcome.error_category.value if outcome.error_category else None,
            root_cause=str(analysis.get("root_cause") or ""),
            explanation=str(analysis.get("explanation") or ""),
            evidence=[str(e) for e in analysis.get("evidence") or []],
            rationale=str(proposal.get("rationale") or ""),
            changed_files=[str(f) for f in proposal.get("target_files") or []],
            lines_added=patch.lines_added if patch else None,
            lines_removed=patch.lines_removed if patch else None,
            patch_sha256=patch.patch_sha256 if patch else None,
            baseline=baseline,
            final=final,
            attempts_used=outcome.attempts_used,
            max_attempts=outcome.max_attempts,
            retry_number=run.retry_number,
            provider=outcome.provider,
            model=outcome.model,
            analysis_prompt_version=outcome.analysis_prompt_version,
            patch_prompt_version=outcome.patch_prompt_version,
            patch_prompt_sha256=outcome.patch_prompt_sha256,
        )

    # ------------------------------------------------------------------ helpers
    def _github(self, call: Callable[[], ResultT]) -> ResultT:
        try:
            return call()
        except GitHubNotFoundError as exc:
            raise _Permanent(exc.code, exc.message) from exc
        except GitHubError as exc:
            if exc.code in _TRANSIENT_GITHUB_CODES:
                raise _Transient(exc.code, exc.message) from exc
            raise _Permanent(exc.code, exc.message) from exc

    def _check_cancel(self, run_id: str) -> None:
        if self._runs.get_run(run_id).status is RunStatus.CANCELLED:
            self._save(
                run_id,
                state=S.CANCELLED,
                run_cancelled=True,
                failure_code="run_cancelled",
                failure_detail="run cancelled before the pull request was confirmed",
            )
            logger.info("pull request publication stopped: run cancelled", extra={"run_id": run_id})
            raise _Stop

    def _mark_run_pr_created(self, run: Run, op: PullRequestOperation) -> None:
        try:
            self._runs.transition(
                run.id,
                RunStatus.PR_CREATED,
                changes=RunUpdate(pr_url=op.pr_url, branch_name=op.branch_name),
            )
        except ConflictError:
            if self._runs.get_run(run.id).status is RunStatus.CANCELLED:
                # The PR exists on GitHub; cancellation never closes or deletes it.
                self._save(run.id, run_cancelled=True, release=True)
                logger.warning(
                    "run cancelled while the pull request was created; PR left open",
                    extra={"run_id": run.id, "pr": op.pr_number},
                )
            else:
                raise

    def _fail(self, run: Run, exc: _Permanent) -> None:
        detail = redact_secrets(exc.detail)[:1000]
        self._save(run.id, state=S.FAILED, failure_code=exc.code, failure_detail=detail)
        finish(self._runs, run.id, RunStatus.FAILED, f"pr_failed: {exc.code}: {detail}")
        logger.warning(
            "pull request publication failed", extra={"run_id": run.id, "code": exc.code}
        )

    def _create_op(self, run: Run) -> PullRequestOperation:
        now = self._now()
        with self._db.session() as session:
            outcome = RepairOutcomeRepository(session).get_for_run(run.id)
        record = PullRequestOperation(
            id=uuid.uuid4().hex,
            run_id=run.id,
            experiment_id=self._settings.experiment_id,
            repository=run.repository,
            state=S.PENDING,
            branch_name=repair_branch_name(run.id),
            base_commit_sha=run.head_sha,
            verified_commit_sha=(outcome.verified_commit_sha if outcome else None) or "",
            model=outcome.model if outcome else None,
            created_at=now,
            updated_at=now,
        )
        try:
            with self._db.session() as session:
                return PullRequestOperationRepository(session).add(record)
        except IntegrityError:
            existing = self._get_op(run.id)  # created concurrently by another worker
            assert existing is not None  # noqa: S101
            return existing

    def _get_op(self, run_id: str) -> PullRequestOperation | None:
        with self._db.session() as session:
            return PullRequestOperationRepository(session).get_for_run(run_id)

    def _get_op_field(self, run_id: str, name: str) -> int:
        op = self._get_op(run_id)
        return int(getattr(op, name) or 0) if op else 0

    def _save(self, run_id: str, *, release: bool = False, **values: object) -> None:
        with self._db.session() as session:
            ok = PullRequestOperationRepository(session).update(
                run_id, owner=self._owner, now=self._now(), **values
            )
        if not ok and not release:
            logger.warning("pull request lease lost; stopping", extra={"run_id": run_id})
            raise _Stop

    @staticmethod
    def _result(op: PullRequestOperation) -> PullRequestResult:
        return PullRequestResult(op.state, op.pr_url, op.failure_code, op.failure_detail)
