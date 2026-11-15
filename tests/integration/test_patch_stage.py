from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from app.agents.output_models import AnalysisResult, ValidatedAnalysis
from app.domain.analysis import Classification, ContextSnippet, ErrorFinding, RepositoryContext
from app.domain.enums import (
    AnalysisOutcome,
    AttemptOutcome,
    ErrorType,
    PatchFormat,
    PatchOutcome,
    RunStatus,
)
from app.domain.models import AnalysisRecord, AttemptUpdate, NewRun, PatchRecord, Run
from app.infrastructure.database.engine import Database
from app.infrastructure.database.repositories import AnalysisRecordRepository, PatchRecordRepository
from app.infrastructure.git.runner import GitRunner, GitTimeoutError
from app.infrastructure.git.workspace import CloneSource, GitWorkspace, WorkspaceManager
from app.infrastructure.storage.artifacts import ArtifactStore
from app.llm.base import LLMRequest, LLMTimeoutError
from app.llm.mock_provider import MockLLMProvider
from app.services.analysis_service import AnalysisHandoff
from app.services.patch_service import (
    PATCH_ARTIFACT,
    PATCH_DIFF_ARTIFACT,
    PATCH_PROMPT_ARTIFACT,
    PatchHandoff,
    PatchSettings,
    PatchStage,
)
from app.services.patching.validator import PatchPolicy
from app.services.run_service import RunService
from app.services.stage_support import PipelineStageError, RunNoLongerActive
from tests.gitutil import git, make_git_repo, requires_git

pytestmark = requires_git
S = RunStatus

CALC = "import math\n\n\ndef add(a, b):\n    return a + c\n\n\ndef sub(a, b):\n    return a + b\n"
UTIL = "def double(x):\n    return x * 3\n"
REPO_FILES: dict[str, str | bytes] = {
    "src/calc.py": CALC,
    "src/util.py": UTIL,
    "tests/test_calc.py": (
        "from src.calc import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n"
    ),
    ".github/workflows/ci.yml": "on: push\n",
    ".env": "SECRET=1\n",
    "assets/logo.bin": b"\x89PNG\x00\x00binary",
}
ADD_DIFF = (
    "--- a/src/calc.py\n+++ b/src/calc.py\n"
    "@@ -4,2 +4,2 @@\n def add(a, b):\n-    return a + c\n+    return a + b\n"
)


def patch_json(fmt: str = "block_replacement", **overrides: Any) -> str:
    if fmt == "block_replacement":
        data: dict[str, Any] = {
            "patch_format": fmt,
            "target_files": ["src/calc.py"],
            "changes": [
                {"path": "src/calc.py", "old_block": "return a + c", "new_block": "return a + b"}
            ],
        }
    else:
        data = {
            "patch_format": fmt,
            "target_files": ["src/calc.py"],
            "changes": [{"path": "src/calc.py", "diff": ADD_DIFF}],
        }
    data.update(
        {
            "rationale": "Use parameter b instead of undefined c.",
            "related_error_category": "NAME_ERROR",
        }
    )
    data.update(overrides)
    return json.dumps(data)


class Env:
    def __init__(self, tmp_path: Path, run_service: RunService, database: Database) -> None:
        self.tmp_path = tmp_path
        self.runs = run_service
        self.db = database
        self.source, self.sha = make_git_repo(tmp_path / "source", REPO_FILES)
        self.artifacts = ArtifactStore(tmp_path / "artifacts")
        self.manager = WorkspaceManager(
            root=tmp_path / "ws",
            runner_factory=lambda: GitRunner(sandbox_dir=tmp_path / "sandbox", timeout_seconds=60),
            source_for=lambda _repo: CloneSource(url=str(self.source)),
        )

    def handoff(
        self,
        *,
        affected: list[str] | None = None,
        context_files: list[str] | None = None,
        finding_file: str = "src/calc.py",
    ) -> AnalysisHandoff:
        run = self.runs.register_run(
            NewRun(
                repository="octo/demo",
                workflow_run_id=int(uuid.uuid4().int % 10**9) + 1,
                head_sha=self.sha,
            )
        )
        for status in (S.VALIDATING, S.FETCHING_CONTEXT, S.ANALYZING):
            run = self.runs.transition(run.id, status)
        attempt = self.runs.start_attempt(run.id, patch_format=PatchFormat.BLOCK_REPLACEMENT)
        affected = affected if affected is not None else ["src/calc.py"]
        files = context_files if context_files is not None else ["src/calc.py", "src/util.py"]
        snippets = [
            ContextSnippet(path=p, start_line=1, end_line=5, content="...", reason="test")
            for p in files
        ]
        finding = ErrorFinding(
            category=ErrorType.NAME_ERROR,
            message="name 'c' is not defined",
            file=finding_file,
            line=5,
        )
        classification = Classification(
            category=ErrorType.NAME_ERROR, primary=finding, findings=[finding], reason="t"
        )
        context = RepositoryContext(
            snippets=snippets, omitted=[], total_chars=3, estimated_tokens=1, budget_tokens=1000
        )
        analysis = ValidatedAnalysis(
            result=AnalysisResult(
                error_category=ErrorType.NAME_ERROR,
                root_cause="add() uses undefined name c",
                explanation="NameError in add",
                affected_files=affected,
                evidence=["NameError: name 'c' is not defined"],
                proposed_fix="return a + b",
                confidence=0.9,
                is_supported=True,
                requires_human_review=False,
            ),
            classifier_category=ErrorType.NAME_ERROR,
            final_category=ErrorType.NAME_ERROR,
        )
        record_id = uuid.uuid4().hex
        with self.db.session() as session:
            AnalysisRecordRepository(session).add(
                AnalysisRecord(
                    id=record_id,
                    run_id=run.id,
                    attempt_id=attempt.id,
                    created_at=datetime.now(UTC),
                    outcome=AnalysisOutcome.SUCCESS,
                    classifier_category=ErrorType.NAME_ERROR,
                )
            )
        return AnalysisHandoff(
            run=run,
            attempt=attempt,
            analysis=analysis,
            analysis_record_id=record_id,
            classification=classification,
            context=context,
        )

    def stage(
        self,
        provider: MockLLMProvider | Callable[[], MockLLMProvider],
        *,
        fmt: PatchFormat = PatchFormat.BLOCK_REPLACEMENT,
        workspace_provider: Callable[[Run], GitWorkspace] | None = None,
        **policy: Any,
    ) -> PatchStage:
        factory = (
            provider
            if callable(provider) and not isinstance(provider, MockLLMProvider)
            else (lambda: provider)
        )
        test_stage = policy.pop("test_stage", None)
        return PatchStage(
            run_service=self.runs,
            database=self.db,
            artifacts=self.artifacts,
            workspace_provider=workspace_provider
            or (lambda run: self.manager.prepare(run.id, run.head_sha or "", run.repository)),
            provider_factory=factory,
            settings=PatchSettings(
                patch_format=fmt, policy=PatchPolicy(**policy), experiment_id="exp"
            ),
            test_stage=test_stage,
        )

    def records(self) -> list[PatchRecord]:
        with self.db.session() as session:
            return PatchRecordRepository(session).list_records()

    def workspace(self, run_id: str) -> GitWorkspace:
        ws = self.manager.get(run_id)
        assert ws is not None
        return ws


@pytest.fixture
def env(tmp_path: Path, run_service: RunService, database: Database) -> Env:
    return Env(tmp_path, run_service, database)


def _assert_untouched(env: Env, run_id: str) -> None:
    ws = env.workspace(run_id)
    assert ws.status() == []
    assert ws.head_sha() == env.sha
    assert ws.read_bytes("src/calc.py") == CALC.encode()


# ------------------------------------------------------------------ success
@pytest.mark.parametrize("fmt", [PatchFormat.BLOCK_REPLACEMENT, PatchFormat.UNIFIED_DIFF])
def test_patch_applied_on_isolated_branch(env: Env, fmt: PatchFormat) -> None:
    handoff = env.handoff()
    provider = MockLLMProvider([patch_json(fmt.value)], input_tokens=500, output_tokens=60)
    env.stage(provider, fmt=fmt)(handoff)

    run = env.runs.get_run(handoff.run.id)
    assert run.status is S.FAILED  # applied but untested -> never a successful repair
    assert run.failure_reason.startswith("test_stage_unavailable")  # type: ignore[union-attr]
    assert run.branch_name == f"self-healing/{run.id}"
    assert [t.to_status for t in env.runs.list_transitions(run.id)][-3:] == [
        S.PATCH_GENERATED,
        S.PATCH_APPLIED,
        S.FAILED,
    ]
    [attempt] = env.runs.list_attempts(run.id)
    assert attempt.outcome is AttemptOutcome.READY_FOR_TESTING
    assert attempt.changed_files == ["src/calc.py"]
    assert attempt.patch is not None
    assert "+    return a + b" in attempt.patch

    ws = env.workspace(run.id)
    assert ws.current_branch() == f"self-healing/{run.id}"
    assert ws.status() == []
    assert ws.read_bytes("src/calc.py") == CALC.replace("a + c", "a + b").encode()
    assert git(ws.path, "rev-parse", "refs/heads/main") == env.sha  # default branch untouched
    assert git(ws.path, "diff", "--name-only", env.sha, "HEAD") == "src/calc.py"
    assert git(env.source, "rev-parse", "HEAD") == env.sha  # source repo untouched

    [record] = env.records()
    assert record.outcome is PatchOutcome.APPLIED
    assert record.patch_format is fmt
    assert record.analysis_record_id == handoff.analysis_record_id
    assert record.experiment_id == "exp"
    assert (record.schema_valid, record.security_valid, record.applied) == (True, True, True)
    assert (record.files_changed, record.lines_added, record.lines_removed) == (1, 1, 1)
    assert record.base_commit_sha == env.sha
    assert record.result_commit_sha == ws.head_sha()
    assert record.patch_sha256 == attempt.patch_sha256
    assert (record.input_tokens, record.output_tokens, record.token_source) == (500, 60, "provider")
    assert record.estimated_input_tokens is not None
    assert record.estimated_input_tokens > 0
    assert record.prompt_version == "patch-v1"
    for field in ("generation_ms", "validation_ms", "workspace_ms", "apply_ms", "total_ms"):
        assert getattr(record, field) is not None

    proposal = env.artifacts.read_json(run.id, PATCH_ARTIFACT)
    assert proposal["analysis_record_id"] == handoff.analysis_record_id
    assert env.artifacts.path_for(run.id, PATCH_DIFF_ARTIFACT).read_text() == attempt.patch
    prompt = env.artifacts.read_json(run.id, PATCH_PROMPT_ARTIFACT)
    assert "return a + c" in prompt["user"]
    assert "SECRET" not in prompt["user"]  # .env never shown


def test_formats_produce_identical_patch_hash(env: Env) -> None:
    hashes = []
    for fmt in (PatchFormat.BLOCK_REPLACEMENT, PatchFormat.UNIFIED_DIFF):
        handoff = env.handoff()
        env.stage(MockLLMProvider([patch_json(fmt.value)]), fmt=fmt)(handoff)
        hashes.append(env.runs.list_attempts(handoff.run.id)[0].patch_sha256)
    assert hashes[0] == hashes[1]


def test_multi_file_patch(env: Env) -> None:
    handoff = env.handoff(affected=["src/calc.py", "src/util.py"])
    output = patch_json(
        target_files=["src/calc.py", "src/util.py"],
        changes=[
            {"path": "src/calc.py", "old_block": "return a + c", "new_block": "return a + b"},
            {"path": "src/util.py", "old_block": "x * 3", "new_block": "x * 2"},
        ],
    )
    env.stage(MockLLMProvider([output]))(handoff)
    ws = env.workspace(handoff.run.id)
    assert ws.read_bytes("src/util.py") == b"def double(x):\n    return x * 2\n"
    assert env.records()[0].files_changed == 2


def test_diff_mode_prompt_shows_line_numbers(env: Env) -> None:
    handoff = env.handoff()
    provider = MockLLMProvider([patch_json("unified_diff")])
    env.stage(provider, fmt=PatchFormat.UNIFIED_DIFF)(handoff)
    user = provider.requests[0].messages[1].content
    assert "    5|     return a + c" in user


def test_test_stage_receives_handoff(env: Env) -> None:
    received: list[PatchHandoff] = []
    handoff = env.handoff()
    env.stage(MockLLMProvider([patch_json()]), test_stage=received.append)(handoff)
    [result] = received
    assert result.commit_sha == result.workspace.head_sha()
    assert result.attempt.id == handoff.attempt.id
    assert env.runs.get_run(handoff.run.id).status is S.PATCH_APPLIED
    assert env.runs.list_attempts(handoff.run.id)[0].outcome is AttemptOutcome.PENDING


# ------------------------------------------------------------------ rejections
@pytest.mark.parametrize(
    ("output", "code"),
    [
        (
            patch_json(
                changes=[{"path": "src/calc.py", "old_block": "return a * c", "new_block": "x"}]
            ),
            "block_not_found",
        ),
        (
            patch_json(
                changes=[{"path": "src/calc.py", "old_block": "(a, b):", "new_block": "(a, b, c):"}]
            ),
            "block_ambiguous",
        ),
        (
            patch_json(
                target_files=["../outside.py"],
                changes=[{"path": "../outside.py", "old_block": "a", "new_block": "b"}],
            ),
            "path_unsafe",
        ),
        (
            patch_json(
                target_files=[".env"],
                changes=[{"path": ".env", "old_block": "SECRET=1", "new_block": "x"}],
            ),
            "sensitive_file",
        ),
        (
            patch_json(
                target_files=[".github/workflows/ci.yml"],
                changes=[
                    {
                        "path": ".github/workflows/ci.yml",
                        "old_block": "on: push",
                        "new_block": "on: []",
                    }
                ],
            ),
            "workflow_file",
        ),
        (
            patch_json(
                target_files=["tests/test_calc.py"],
                changes=[{"path": "tests/test_calc.py", "old_block": "== 3", "new_block": "== 4"}],
            ),
            "test_file_forbidden",
        ),
        (
            patch_json(
                target_files=["README.md"],
                changes=[{"path": "README.md", "old_block": "x", "new_block": "y"}],
            ),
            "file_not_in_context",
        ),
        (patch_json(target_files=["src/calc.py", "src/util.py"]), "target_mismatch"),
    ],
)
def test_policy_rejections(env: Env, output: str, code: str) -> None:
    handoff = env.handoff()
    env.stage(MockLLMProvider([output]))(handoff)
    run = env.runs.get_run(handoff.run.id)
    assert run.status is S.FAILED
    assert run.failure_reason.startswith(f"patch_rejected: {code}")  # type: ignore[union-attr]
    [attempt] = env.runs.list_attempts(run.id)
    assert attempt.outcome is AttemptOutcome.PATCH_REJECTED
    [record] = env.records()
    assert record.outcome is PatchOutcome.REJECTED
    assert record.rejection_code == code
    assert record.schema_valid is True
    assert record.security_valid is False
    assert record.applied is False
    _assert_untouched(env, run.id)


@pytest.mark.parametrize(
    ("diff", "code"),
    [
        (
            ADD_DIFF.replace("@@ -4,2 +4,2 @@", "@@ -3,2 +3,2 @@"),
            "diff_context_mismatch",
        ),  # shifted
        (ADD_DIFF.replace(" def add(a, b):", " def add(x, y):"), "diff_context_mismatch"),
        ("this is not a diff", "diff_malformed"),
        (
            "--- a/src/calc.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-import math\n",
            "unsupported_operation",
        ),
        (
            "--- a/src/calc.py\n+++ b/src/other.py\n@@ -1 +1 @@\n-import math\n+import os\n",
            "unsupported_operation",
        ),
        (
            ADD_DIFF.replace("a/src/calc.py", "a/src/util.py").replace(
                "b/src/calc.py", "b/src/util.py"
            ),
            "diff_header_mismatch",
        ),
    ],
)
def test_unified_diff_rejections(env: Env, diff: str, code: str) -> None:
    handoff = env.handoff()
    output = patch_json("unified_diff", changes=[{"path": "src/calc.py", "diff": diff}])
    env.stage(MockLLMProvider([output]), fmt=PatchFormat.UNIFIED_DIFF)(handoff)
    record = env.records()[0]
    assert record.rejection_code == code
    _assert_untouched(env, handoff.run.id)


def test_binary_and_sensitive_context_files_are_never_editable(env: Env) -> None:
    handoff = env.handoff(
        affected=["assets/logo.bin"],
        context_files=["assets/logo.bin", ".env"],
        finding_file="assets/logo.bin",
    )
    provider = MockLLMProvider([])
    env.stage(provider)(handoff)
    assert provider.requests == []  # no LLM call without editable files
    record = env.records()[0]
    assert record.rejection_code == "no_editable_files"
    assert record.llm_calls == 0


def test_size_limits(env: Env) -> None:
    handoff = env.handoff()
    big = "\n".join(f"    x{i} = {i}" for i in range(30))
    output = patch_json(
        changes=[{"path": "src/calc.py", "old_block": "return a + c", "new_block": big}]
    )
    env.stage(MockLLMProvider([output]), max_changed_lines=10)(handoff)
    assert env.records()[0].rejection_code == "limit_exceeded"


def test_duplicate_patch_rejected(env: Env) -> None:
    first = env.handoff()
    env.stage(MockLLMProvider([patch_json()]))(first)
    sha = env.runs.list_attempts(first.run.id)[0].patch_sha256
    # Simulate an earlier attempt of the same run that already tried this exact patch
    # (the phase 5 retry loop scenario).
    second = env.handoff()
    env.runs.update_attempt(second.attempt.id, AttemptUpdate(patch_sha256=sha))
    env.stage(MockLLMProvider([patch_json()]))(second)
    assert env.records()[-1].rejection_code == "duplicate_patch"
    _assert_untouched(env, second.run.id)


def test_model_declines(env: Env) -> None:
    handoff = env.handoff()
    output = json.dumps(
        {
            "patch_format": "block_replacement",
            "target_files": [],
            "changes": [],
            "rationale": "fix requires a config change",
            "related_error_category": "NAME_ERROR",
            "declined": True,
            "decline_reason": "the fix is outside the provided files",
        }
    )
    env.stage(MockLLMProvider([output]))(handoff)
    run = env.runs.get_run(handoff.run.id)
    assert run.status is S.UNSUPPORTED
    assert run.failure_reason == "model_declined_patch: the fix is outside the provided files"
    assert env.runs.list_attempts(run.id)[0].outcome is AttemptOutcome.NOT_FIXABLE
    assert env.records()[0].declined is True


# ------------------------------------------------------------------ LLM failures
def test_invalid_json_then_repaired(env: Env) -> None:
    handoff = env.handoff()
    env.stage(MockLLMProvider(["{oops", patch_json()]))(handoff)
    assert env.records()[0].json_attempts == 2
    assert env.records()[0].outcome is PatchOutcome.APPLIED


@pytest.mark.parametrize(
    "bad",
    [
        "not json",
        json.dumps(
            {
                "patch_format": "block_replacement",
                "rationale": "x",
                "related_error_category": "NAME_ERROR",
            }
        ),
        patch_json("unified_diff"),  # wrong format for block mode
        patch_json(related_error_category="WHATEVER"),
    ],
)
def test_schema_invalid_output(env: Env, bad: str) -> None:
    handoff = env.handoff()
    with pytest.raises(PipelineStageError, match="llm_invalid_patch_output"):
        env.stage(MockLLMProvider([bad, bad]))(handoff)
    record = env.records()[0]
    assert record.outcome is PatchOutcome.SCHEMA_INVALID
    assert record.schema_valid is False
    assert env.runs.list_attempts(handoff.run.id)[0].outcome is AttemptOutcome.INVALID_RESPONSE


def test_llm_timeout(env: Env) -> None:
    handoff = env.handoff()
    with pytest.raises(PipelineStageError) as excinfo:
        env.stage(MockLLMProvider([LLMTimeoutError("slow")]))(handoff)
    assert excinfo.value.code == "llm_timeout"
    assert env.records()[0].outcome is PatchOutcome.PROVIDER_ERROR
    assert env.runs.list_attempts(handoff.run.id)[0].outcome is AttemptOutcome.ERROR


# ------------------------------------------------------------------ workspace / git failures
def test_commit_sha_mismatch_is_workspace_error(env: Env) -> None:
    handoff = env.handoff()
    bad = handoff.run.model_copy(update={"head_sha": "e" * 40})
    stage = env.stage(MockLLMProvider([patch_json()]))
    with pytest.raises(PipelineStageError) as excinfo:
        stage(_with_run(handoff, bad))
    assert excinfo.value.code == "commit_not_found"
    assert env.records()[0].outcome is PatchOutcome.WORKSPACE_ERROR


def _with_run(handoff: AnalysisHandoff, run: Run) -> AnalysisHandoff:
    return AnalysisHandoff(
        run=run,
        attempt=handoff.attempt,
        analysis=handoff.analysis,
        analysis_record_id=handoff.analysis_record_id,
        classification=handoff.classification,
        context=handoff.context,
    )


def test_concurrent_base_change_detected(env: Env) -> None:
    handoff = env.handoff()

    def respond(_request: LLMRequest) -> str:
        ws = env.workspace(handoff.run.id)
        (ws.path / "src" / "calc.py").write_bytes(CALC.replace("import math", "import os").encode())
        return patch_json()

    env.stage(MockLLMProvider(respond))(handoff)
    record = env.records()[0]
    assert record.outcome is PatchOutcome.APPLY_FAILED
    assert record.rejection_code == "base_changed"
    run = env.runs.get_run(handoff.run.id)
    assert run.status is S.FAILED
    assert run.failure_reason.startswith("patch_apply_failed: base_changed")  # type: ignore[union-attr]
    _assert_untouched(env, run.id)  # concurrent change discarded, nothing applied


def test_unexpected_new_file_in_workspace_stops_application(env: Env) -> None:
    handoff = env.handoff()

    def respond(_request: LLMRequest) -> str:
        (env.workspace(handoff.run.id).path / "dropped.py").write_text("x = 1\n")
        return patch_json()

    env.stage(MockLLMProvider(respond))(handoff)
    record = env.records()[0]
    assert record.outcome is PatchOutcome.APPLY_FAILED
    assert record.rejection_code == "workspace_dirty"
    assert not (env.workspace(handoff.run.id).path / "dropped.py").exists()


def test_post_apply_violation_rolls_back(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    handoff = env.handoff()
    original_apply = GitWorkspace.apply_diff

    def sneaky_apply(self: GitWorkspace, diff: str) -> None:
        original_apply(self, diff)
        (self.path / "src" / "util.py").write_bytes(
            b"def double(x):\n    return 0\n"
        )  # unexpected change

    monkeypatch.setattr(GitWorkspace, "apply_diff", sneaky_apply)
    env.stage(MockLLMProvider([patch_json()]))(handoff)
    record = env.records()[0]
    assert record.outcome is PatchOutcome.POST_APPLY_REJECTED
    assert record.rejection_code == "post_apply_violation"
    _assert_untouched(env, handoff.run.id)  # rolled back, nothing committed


def test_untracked_file_after_apply_is_violation(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    handoff = env.handoff()
    original_apply = GitWorkspace.apply_diff

    def creates_file(self: GitWorkspace, diff: str) -> None:
        original_apply(self, diff)
        (self.path / "src" / "backdoor.py").write_text("import os\n")

    monkeypatch.setattr(GitWorkspace, "apply_diff", creates_file)
    env.stage(MockLLMProvider([patch_json()]))(handoff)
    assert env.records()[0].rejection_code == "post_apply_violation"
    ws = env.workspace(handoff.run.id)
    assert not (ws.path / "src" / "backdoor.py").exists()


def test_multi_file_apply_failure_rolls_back_everything(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    handoff = env.handoff(affected=["src/calc.py", "src/util.py"])
    output = patch_json(
        target_files=["src/calc.py", "src/util.py"],
        changes=[
            {"path": "src/calc.py", "old_block": "return a + c", "new_block": "return a + b"},
            {"path": "src/util.py", "old_block": "x * 3", "new_block": "x * 2"},
        ],
    )

    def half_applies_then_fails(self: GitWorkspace, diff: str) -> None:
        # Simulate a crash in the middle of applying: one file written, then git fails.
        (self.path / "src" / "calc.py").write_bytes(CALC.replace("a + c", "a + b").encode())
        raise GitTimeoutError("git apply timed out after 1s")

    monkeypatch.setattr(GitWorkspace, "apply_diff", half_applies_then_fails)
    env.stage(MockLLMProvider([output]))(handoff)
    run = env.runs.get_run(handoff.run.id)
    assert run.failure_reason.startswith("patch_apply_failed: git_timeout")  # type: ignore[union-attr]
    assert env.records()[0].outcome is PatchOutcome.APPLY_FAILED
    assert env.runs.list_attempts(run.id)[0].outcome is AttemptOutcome.APPLY_FAILED
    _assert_untouched(env, run.id)
    assert env.workspace(run.id).read_bytes("src/util.py") == UTIL.encode()


# ------------------------------------------------------------------ cancellation
def test_cancelled_before_patch_stage(env: Env) -> None:
    handoff = env.handoff()
    env.runs.cancel(handoff.run.id)
    provider = MockLLMProvider([])
    with pytest.raises(RunNoLongerActive):
        env.stage(provider)(handoff)
    assert provider.requests == []
    assert env.records() == []


def test_cancelled_during_generation(env: Env) -> None:
    handoff = env.handoff()

    def respond(_request: LLMRequest) -> str:
        env.runs.cancel(handoff.run.id)
        return patch_json()

    with pytest.raises(RunNoLongerActive):
        env.stage(MockLLMProvider(respond))(handoff)
    run = env.runs.get_run(handoff.run.id)
    assert run.status is S.CANCELLED
    assert env.records()[0].outcome is PatchOutcome.CANCELLED
    assert env.runs.list_attempts(run.id)[0].outcome is AttemptOutcome.INCOMPLETE
    _assert_untouched(env, run.id)


def test_cancelled_after_apply_before_commit(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    handoff = env.handoff()
    original_apply = GitWorkspace.apply_diff

    def apply_then_cancel(self: GitWorkspace, diff: str) -> None:
        original_apply(self, diff)
        env.runs.cancel(handoff.run.id)

    monkeypatch.setattr(GitWorkspace, "apply_diff", apply_then_cancel)
    with pytest.raises(RunNoLongerActive):
        env.stage(MockLLMProvider([patch_json()]))(handoff)
    assert env.runs.get_run(handoff.run.id).status is S.CANCELLED
    _assert_untouched(env, handoff.run.id)  # rolled back, no commit
