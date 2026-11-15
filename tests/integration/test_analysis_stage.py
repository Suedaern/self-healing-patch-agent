from __future__ import annotations

import csv
import io
import json
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path

import pytest

from app.domain.ci import JobLog, WorkflowLogs
from app.domain.enums import AnalysisOutcome, AttemptOutcome, ErrorType, RunStatus
from app.domain.models import AnalysisRecord, Attempt, NewRun, Run
from app.infrastructure.database.engine import Database
from app.infrastructure.database.repositories import AnalysisRecordRepository
from app.infrastructure.source.providers import LocalRepositorySource
from app.infrastructure.storage.artifacts import ArtifactStore
from app.llm.base import (
    LLMConfigurationError,
    LLMConnectionError,
    LLMModelNotFoundError,
    LLMRequest,
    LLMTimeoutError,
)
from app.llm.mock_provider import MockLLMProvider
from app.services.analysis_service import (
    ANALYSIS_ARTIFACT,
    PROMPT_ARTIFACT,
    AnalysisSettings,
    AnalysisStage,
)
from app.services.metrics_export import CSV_COLUMNS, write_csv, write_jsonl
from app.services.repair_pipeline import RepairPipeline
from app.services.run_service import RunService
from app.services.stage_support import PipelineStageError, RunNoLongerActive
from tests.helpers import TOKEN, analysis_json, calc_repo
from tests.integration.test_repair_pipeline import FakeGateway

S = RunStatus
FIXTURES = Path(__file__).parent.parent / "fixtures" / "logs"


class TickClock:
    """perf_counter stand-in advancing 10 ms per call -> deterministic durations."""

    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        self.t += 0.010
        return self.t


def _logs(fixture: str = "name_error_pytest.log") -> WorkflowLogs:
    text = (FIXTURES / fixture).read_text(encoding="utf-8")
    return WorkflowLogs(
        workflow_run_id=42,
        jobs=[JobLog(name="test", content=text, failed=True)],
        archive_bytes=100,
        uncompressed_bytes=len(text),
        matched_failed_jobs=True,
    )


@pytest.fixture
def repo_source(tmp_path: Path) -> LocalRepositorySource:
    return LocalRepositorySource(calc_repo(tmp_path / "repo"))


@pytest.fixture
def artifacts(tmp_path: Path) -> ArtifactStore:
    return ArtifactStore(tmp_path / "artifacts")


@pytest.fixture
def active_run(run_service: RunService, make_new_run: Callable[..., NewRun]) -> Run:
    run = run_service.register_run(make_new_run(workflow_run_id=42))
    run_service.transition(run.id, S.VALIDATING)
    return run_service.transition(run.id, S.FETCHING_CONTEXT)


def _stage(
    run_service: RunService,
    database: Database,
    artifacts: ArtifactStore,
    source: LocalRepositorySource,
    provider: MockLLMProvider | Callable[[], MockLLMProvider],
    **settings: object,
) -> AnalysisStage:
    factory = (
        provider
        if callable(provider) and not isinstance(provider, MockLLMProvider)
        else (lambda: provider)
    )
    patch_stage = settings.pop("patch_stage", None)
    return AnalysisStage(
        run_service=run_service,
        database=database,
        artifacts=artifacts,
        source_factory=lambda _run: nullcontext(source),
        provider_factory=factory,
        settings=AnalysisSettings(**settings),  # type: ignore[arg-type]
        patch_stage=patch_stage,  # type: ignore[arg-type]
        clock=TickClock(),
    )


def _records(database: Database, run_id: str | None = None) -> list[AnalysisRecord]:
    with database.session() as session:
        return AnalysisRecordRepository(session).list_records(run_id=run_id)


# ------------------------------------------------------------------ success
def test_successful_analysis_is_recorded_but_not_reported_as_repair(
    run_service: RunService,
    database: Database,
    artifacts: ArtifactStore,
    repo_source: LocalRepositorySource,
    active_run: Run,
) -> None:
    provider = MockLLMProvider(
        [analysis_json()], input_tokens=1200, output_tokens=150, latency_ms=850
    )
    _stage(run_service, database, artifacts, repo_source, provider, experiment_id="exp-1")(
        active_run, _logs()
    )

    run = run_service.get_run(active_run.id)
    assert run.status is S.FAILED  # no patch stage yet -> never a "successful repair"
    assert run.failure_reason.startswith("patch_stage_unavailable")  # type: ignore[union-attr]
    assert run.error_type is ErrorType.NAME_ERROR
    assert "undefined name 'c'" in run.error_analysis  # type: ignore[operator]
    assert [t.to_status for t in run_service.list_transitions(run.id)][-2:] == [
        S.ANALYZING,
        S.FAILED,
    ]

    [attempt] = run_service.list_attempts(run.id)
    assert attempt.outcome is AttemptOutcome.INCOMPLETE
    assert attempt.proposal is not None
    assert attempt.proposal["result"]["root_cause"].startswith("add()")
    assert attempt.llm_latency_ms == 850

    [record] = _records(database)
    assert record.outcome is AnalysisOutcome.SUCCESS
    assert record.attempt_id == attempt.id
    assert record.experiment_id == "exp-1"
    assert (record.provider, record.model) == ("mock", "mock-model")
    assert record.model_config_json is not None
    assert record.model_config_json["temperature"] == 0.1
    assert record.prompt_version == "analysis-v1"
    assert record.prompt_sha256 is not None
    assert len(record.prompt_sha256) == 64
    assert record.input_sha256 is not None
    assert len(record.input_sha256) == 64
    assert (record.classifier_category, record.model_category, record.final_category) == (
        ErrorType.NAME_ERROR,
        ErrorType.NAME_ERROR,
        ErrorType.NAME_ERROR,
    )
    assert record.schema_valid
    assert record.json_attempts == 1
    assert record.is_supported is True
    assert record.confidence == 0.9
    assert (record.llm_calls, record.llm_latency_ms) == (1, 850)
    assert (record.input_tokens, record.output_tokens, record.token_source) == (
        1200,
        150,
        "provider",
    )
    assert record.estimated_input_tokens is not None
    assert record.estimated_input_tokens > 0
    # TickClock: 10 ms per reading -> exact, deterministic durations.
    assert record.classification_ms == 10
    assert record.context_build_ms == 10
    assert record.total_analysis_ms is not None
    assert record.total_analysis_ms >= 30
    assert record.context_files >= 1
    assert record.context_chars > 0
    assert record.context_estimated_tokens == -(-record.context_chars // 4)
    assert record.log_excerpt_chars > 0

    stored = artifacts.read_json(run.id, ANALYSIS_ARTIFACT)
    assert stored["outcome"] == "SUCCESS"
    assert stored["analysis"]["final_category"] == "NAME_ERROR"
    prompt = artifacts.read_json(run.id, PROMPT_ARTIFACT)
    assert prompt["input_sha256"] == record.input_sha256
    assert "return a + c" in prompt["user"]  # source context actually sent
    assert TOKEN not in json.dumps(prompt)  # .env was never read


def test_patch_stage_receives_validated_analysis(
    run_service: RunService,
    database: Database,
    artifacts: ArtifactStore,
    repo_source: LocalRepositorySource,
    active_run: Run,
) -> None:
    received: list[tuple[Run, Attempt, object]] = []

    def patch_stage(run: Run, attempt: Attempt, analysis: object) -> None:
        received.append((run, attempt, analysis))

    stage = _stage(
        run_service,
        database,
        artifacts,
        repo_source,
        MockLLMProvider([analysis_json()]),
        patch_stage=patch_stage,
    )
    stage(active_run, _logs())
    [(run, attempt, analysis)] = received
    assert run.id == active_run.id
    assert attempt.outcome is AttemptOutcome.PENDING  # left for the patch stage to finish
    assert analysis.result.affected_files == ["src/calc.py"]  # type: ignore[attr-defined]
    assert run_service.get_run(run.id).status is S.ANALYZING


# ------------------------------------------------------------------ unsupported
def test_unknown_classification_skips_llm(
    run_service: RunService,
    database: Database,
    artifacts: ArtifactStore,
    repo_source: LocalRepositorySource,
    active_run: Run,
) -> None:
    provider = MockLLMProvider([])
    logs = WorkflowLogs(
        workflow_run_id=42,
        jobs=[
            JobLog(name="t", content="Error: Process completed with exit code 137.", failed=True)
        ],
        archive_bytes=1,
        uncompressed_bytes=1,
        matched_failed_jobs=True,
    )
    _stage(run_service, database, artifacts, repo_source, provider)(active_run, logs)
    run = run_service.get_run(active_run.id)
    assert run.status is S.UNSUPPORTED
    assert run.failure_reason.startswith("unsupported_error_category")  # type: ignore[union-attr]
    assert provider.requests == []
    assert run_service.list_attempts(run.id) == []
    [record] = _records(database)
    assert record.outcome is AnalysisOutcome.UNSUPPORTED_BY_CLASSIFIER
    assert record.llm_calls == 0
    assert record.provider is None


def test_unknown_classification_analysed_when_enabled(
    run_service: RunService,
    database: Database,
    artifacts: ArtifactStore,
    repo_source: LocalRepositorySource,
    active_run: Run,
) -> None:
    provider = MockLLMProvider([analysis_json(error_category="UNKNOWN", is_supported=False)])
    logs = WorkflowLogs(
        workflow_run_id=42,
        jobs=[
            JobLog(
                name="t",
                content=(
                    "Traceback (most recent call last):\n"
                    '  File "src/calc.py", line 6, in add\n'
                    "TypeError: x\n"
                ),
                failed=True,
            )
        ],
        archive_bytes=1,
        uncompressed_bytes=1,
        matched_failed_jobs=True,
    )
    _stage(run_service, database, artifacts, repo_source, provider, analyze_unknown_errors=True)(
        active_run, logs
    )
    assert len(provider.requests) == 1
    assert run_service.get_run(active_run.id).status is S.UNSUPPORTED
    assert _records(database)[0].outcome is AnalysisOutcome.UNSUPPORTED_BY_MODEL


def test_model_declines(
    run_service: RunService,
    database: Database,
    artifacts: ArtifactStore,
    repo_source: LocalRepositorySource,
    active_run: Run,
) -> None:
    provider = MockLLMProvider(
        [
            analysis_json(
                is_supported=False, requires_human_review=True, limitations=["needs secrets in CI"]
            )
        ]
    )
    _stage(run_service, database, artifacts, repo_source, provider)(active_run, _logs())
    run = run_service.get_run(active_run.id)
    assert run.status is S.UNSUPPORTED
    assert run.failure_reason == "model_declined: needs secrets in CI"
    [attempt] = run_service.list_attempts(run.id)
    assert attempt.outcome is AttemptOutcome.NOT_FIXABLE
    assert _records(database)[0].outcome is AnalysisOutcome.UNSUPPORTED_BY_MODEL


# ------------------------------------------------------------------ invalid output
def test_invalid_json_repaired_on_second_attempt(
    run_service: RunService,
    database: Database,
    artifacts: ArtifactStore,
    repo_source: LocalRepositorySource,
    active_run: Run,
) -> None:
    provider = MockLLMProvider(["Sure! {broken", analysis_json()])
    _stage(run_service, database, artifacts, repo_source, provider)(active_run, _logs())
    [record] = _records(database)
    assert record.outcome is AnalysisOutcome.SUCCESS
    assert record.json_attempts == 2
    assert record.llm_calls == 2


def test_invalid_output_fails_with_explicit_code(
    run_service: RunService,
    database: Database,
    artifacts: ArtifactStore,
    repo_source: LocalRepositorySource,
    active_run: Run,
) -> None:
    provider = MockLLMProvider(['{"error_category": "NAME_ERROR"}', "still not valid"])
    stage = _stage(run_service, database, artifacts, repo_source, provider)
    with pytest.raises(PipelineStageError) as excinfo:
        stage(active_run, _logs())
    assert excinfo.value.code == "llm_invalid_output"
    assert "after 2 attempt(s)" in excinfo.value.message
    [attempt] = run_service.list_attempts(active_run.id)
    assert attempt.outcome is AttemptOutcome.INVALID_RESPONSE
    assert attempt.validation_errors
    [record] = _records(database)
    assert record.outcome is AnalysisOutcome.INVALID_OUTPUT
    assert record.schema_valid is False
    assert record.error_code == "llm_invalid_output"
    assert record.result is None
    assert artifacts.read_json(active_run.id, PROMPT_ARTIFACT)["raw_outputs"] == [
        '{"error_category": "NAME_ERROR"}',
        "still not valid",
    ]


def test_hallucinated_sensitive_path_is_invalid_output(
    run_service: RunService,
    database: Database,
    artifacts: ArtifactStore,
    repo_source: LocalRepositorySource,
    active_run: Run,
) -> None:
    provider = MockLLMProvider([analysis_json(affected_files=[".env"])] * 2)
    with pytest.raises(PipelineStageError, match="llm_invalid_output"):
        _stage(run_service, database, artifacts, repo_source, provider)(active_run, _logs())


# ------------------------------------------------------------------ provider errors
@pytest.mark.parametrize(
    ("error", "code"),
    [
        (LLMTimeoutError("timed out after 120s"), "llm_timeout"),
        (LLMConnectionError("cannot reach ollama endpoint"), "llm_connection_error"),
        (
            LLMModelNotFoundError("model missing. Install it with: ollama pull x"),
            "llm_model_not_found",
        ),
    ],
)
def test_provider_errors_recorded_with_codes(
    run_service: RunService,
    database: Database,
    artifacts: ArtifactStore,
    repo_source: LocalRepositorySource,
    active_run: Run,
    error: Exception,
    code: str,
) -> None:
    stage = _stage(run_service, database, artifacts, repo_source, MockLLMProvider([error]))
    with pytest.raises(PipelineStageError) as excinfo:
        stage(active_run, _logs())
    assert excinfo.value.code == code
    [attempt] = run_service.list_attempts(active_run.id)
    assert attempt.outcome is AttemptOutcome.ERROR
    assert attempt.error_message.startswith(code)  # type: ignore[union-attr]
    [record] = _records(database)
    assert record.outcome is AnalysisOutcome.PROVIDER_ERROR
    assert record.error_code == code
    assert record.llm_calls == 0
    assert record.input_tokens is None


def test_unconfigured_provider(
    run_service: RunService,
    database: Database,
    artifacts: ArtifactStore,
    repo_source: LocalRepositorySource,
    active_run: Run,
) -> None:
    def factory() -> MockLLMProvider:
        raise LLMConfigurationError("LLM_MODEL is not configured")

    with pytest.raises(PipelineStageError, match="llm_not_configured"):
        _stage(run_service, database, artifacts, repo_source, factory)(active_run, _logs())
    assert _records(database)[0].error_code == "llm_not_configured"


def test_provider_errors_fail_run_through_pipeline(
    run_service: RunService,
    database: Database,
    artifacts: ArtifactStore,
    repo_source: LocalRepositorySource,
    make_new_run: Callable[..., NewRun],
) -> None:
    from tests.helpers import make_zip

    run = run_service.register_run(make_new_run(workflow_run_id=42, head_sha="a" * 40))
    archive = make_zip({"0_test.txt": (FIXTURES / "name_error_pytest.log").read_text()})
    stage = _stage(
        run_service, database, artifacts, repo_source, MockLLMProvider([LLMTimeoutError("slow")])
    )
    pipeline = RepairPipeline(
        run_service=run_service,
        gateway_factory=lambda: FakeGateway(archive=archive),
        artifacts=artifacts,
        analysis_stage=stage,
    )
    pipeline.run(run.id)
    finished = run_service.get_run(run.id)
    assert finished.status is S.FAILED
    assert finished.failure_reason == "llm_timeout: slow"


# ------------------------------------------------------------------ cancellation
def test_cancellation_during_llm_call_is_not_overridden(
    run_service: RunService,
    database: Database,
    artifacts: ArtifactStore,
    repo_source: LocalRepositorySource,
    active_run: Run,
) -> None:
    def respond_after_cancel(_request: LLMRequest) -> str:
        run_service.cancel(active_run.id, reason="cancelled by user")
        return analysis_json()

    stage = _stage(
        run_service, database, artifacts, repo_source, MockLLMProvider(respond_after_cancel)
    )
    with pytest.raises(RunNoLongerActive):
        stage(active_run, _logs())
    run = run_service.get_run(active_run.id)
    assert run.status is S.CANCELLED
    assert run.failure_reason == "cancelled by user"
    [attempt] = run_service.list_attempts(run.id)
    assert attempt.outcome is AttemptOutcome.INCOMPLETE
    assert _records(database)[0].outcome is AnalysisOutcome.CANCELLED


def test_cancelled_before_analysis_makes_no_llm_call(
    run_service: RunService,
    database: Database,
    artifacts: ArtifactStore,
    repo_source: LocalRepositorySource,
    active_run: Run,
) -> None:
    run_service.cancel(active_run.id)
    provider = MockLLMProvider([])
    with pytest.raises(RunNoLongerActive):
        _stage(run_service, database, artifacts, repo_source, provider)(active_run, _logs())
    assert provider.requests == []
    assert run_service.list_attempts(active_run.id) == []
    assert run_service.get_run(active_run.id).status is S.CANCELLED


# ------------------------------------------------------------------ reproducibility / comparison
def test_same_input_gives_same_prompt_hash_across_models(
    run_service: RunService,
    database: Database,
    artifacts: ArtifactStore,
    repo_source: LocalRepositorySource,
    make_new_run: Callable[..., NewRun],
) -> None:
    hashes = []
    for model in ("model-a", "model-b"):
        run = run_service.register_run(make_new_run())
        run_service.transition(run.id, S.VALIDATING)
        run_service.transition(run.id, S.FETCHING_CONTEXT)
        provider = MockLLMProvider([analysis_json()], model=model)
        _stage(run_service, database, artifacts, repo_source, provider, experiment_id="cmp")(
            run, _logs()
        )
        hashes.append(_records(database, run.id)[0])
    assert hashes[0].input_sha256 == hashes[1].input_sha256
    assert hashes[0].model != hashes[1].model
    assert hashes[0].result == hashes[1].result


# ------------------------------------------------------------------ export
def test_csv_and_jsonl_export(
    run_service: RunService,
    database: Database,
    artifacts: ArtifactStore,
    repo_source: LocalRepositorySource,
    active_run: Run,
) -> None:
    _stage(run_service, database, artifacts, repo_source, MockLLMProvider([analysis_json()]))(
        active_run, _logs()
    )
    records = _records(database)

    buffer = io.StringIO()
    assert write_csv(records, buffer, include_result=True) == 1
    rows = list(csv.DictReader(io.StringIO(buffer.getvalue())))
    assert list(rows[0]) == [*CSV_COLUMNS, "result_json"]
    row = rows[0]
    assert row["outcome"] == "SUCCESS"
    assert row["classifier_category"] == "NAME_ERROR"
    assert row["schema_valid"] == "true"
    assert row["input_tokens"] == ""  # mock reported no counts: empty, never an estimate
    assert row["token_source"] == "unavailable"
    assert int(row["estimated_input_tokens"]) > 0
    assert row["cfg_temperature"] == "0.1"
    assert json.loads(row["result_json"])["final_category"] == "NAME_ERROR"

    lines = io.StringIO()
    assert write_jsonl(records, lines) == 1
    assert json.loads(lines.getvalue())["outcome"] == "SUCCESS"


def test_export_script(
    run_service: RunService,
    database: Database,
    artifacts: ArtifactStore,
    repo_source: LocalRepositorySource,
    active_run: Run,
    database_url: str,
    tmp_path: Path,
) -> None:
    from scripts.export_metrics import main

    _stage(
        run_service,
        database,
        artifacts,
        repo_source,
        MockLLMProvider([analysis_json()]),
        experiment_id="e1",
    )(active_run, _logs())
    out = tmp_path / "out" / "metrics.csv"
    assert (
        main(["--database-url", database_url, "--experiment-id", "e1", "--output", str(out)]) == 0
    )
    rows = list(csv.DictReader(out.open(encoding="utf-8")))
    assert len(rows) == 1
    assert rows[0]["experiment_id"] == "e1"
    empty = tmp_path / "none.jsonl"
    assert (
        main(
            [
                "--database-url",
                database_url,
                "--experiment-id",
                "nope",
                "--format",
                "jsonl",
                "--output",
                str(empty),
            ]
        )
        == 0
    )
    assert empty.read_text() == ""
