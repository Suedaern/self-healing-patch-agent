"""FAZ 7C-0: retry strategies, feedback isolation and patch-attempt diagnostics.

Real pipeline (git workspace, DB, patch validation) with the scripted mock LLM and the fake
test runner. The scripted provider records every request, so the exact patch prompts of each
strategy can be compared.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.agents.retry_notice import load_retry_notice
from app.domain.enums import AttemptOutcome, PatchOutcome, RepairOutcomeKind
from app.experiments.runner import run_scenario, scripted_provider
from app.experiments.scenarios import SCENARIOS, Scenario
from app.infrastructure.database.engine import Database
from app.infrastructure.database.migrator import upgrade_database
from app.infrastructure.database.repositories import (
    PatchAttemptDiagnosticRepository,
    PatchRecordRepository,
)
from app.llm.mock_provider import MockLLMProvider
from app.services.patch_diagnostics import MAX_RAW_CHARS
from app.services.repair_controller import RetryFeedback
from app.services.testing.fake_runner import FakeTestRunner

SECRET = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Database]:
    database = Database(f"sqlite:///{(tmp_path / 'strategies.db').as_posix()}")
    upgrade_database(database.engine)
    yield database
    database.dispose()


def _patch_prompts(provider: MockLLMProvider) -> list[str]:
    return [
        r.messages[-1].content
        for r in provider.requests
        if "patch-generation component" in r.messages[0].content
    ]


def _run(
    scenario: Scenario, workdir: Path, db: Database, mode: RetryFeedback, **kwargs: object
) -> tuple[list[str], object]:
    provider = scripted_provider(scenario)
    result = run_scenario(
        scenario,
        workdir=workdir,
        database=db,
        test_runner=FakeTestRunner(scenario.rules),
        provider_factory=lambda: provider,
        retry_feedback=mode,
        experiment_id="exp",
        **kwargs,  # type: ignore[arg-type]
    )
    return _patch_prompts(provider), result


def test_retry_no_feedback_withholds_everything_about_earlier_attempts(
    tmp_path: Path, db: Database
) -> None:
    scenario = SCENARIOS["three_failures"]
    prompts, result = _run(scenario, tmp_path, db, "neutral_notice")
    assert result.outcome_kind is RepairOutcomeKind.FAILED_MAX_ATTEMPTS  # type: ignore[attr-defined]
    assert len(prompts) == 3
    notice = load_retry_notice()
    for number, prompt in enumerate(prompts, start=1):
        assert "PREVIOUS ATTEMPTS" not in prompt
        assert "UNTRUSTED_TEST_FEEDBACK" not in prompt
        # nothing of the failing test output or of the discarded patch leaks (the feedback
        # condition shows both: see the next test)
        assert "AssertionError" not in prompt
        assert "c = 0" not in prompt
        assert "Rejected before testing" not in prompt
        if number == 1:
            assert "# RETRY" not in prompt
        else:
            text = notice.render(attempt_number=number, max_attempts=3)
            assert text in prompt
    # attempts 2 and 3 differ only in the notice's attempt counters
    assert prompts[1].replace("attempt 2 of 3; 1 remaining", "X") == prompts[2].replace(
        "attempt 3 of 3; 0 remaining", "X"
    )


def test_feedback_condition_still_receives_test_feedback(tmp_path: Path, db: Database) -> None:
    prompts, _ = _run(SCENARIOS["three_failures"], tmp_path, db, "test_feedback")
    assert "PREVIOUS ATTEMPTS (attempt 2 of 3" in prompts[1]
    assert "# RETRY" not in "".join(prompts)
    assert "c = 0" in prompts[1]  # the discarded patch is shown as feedback
    assert "AssertionError" in prompts[1]  # and the failing test output


def test_attempt_one_prompt_is_identical_across_strategies(tmp_path: Path, db: Database) -> None:
    scenario = SCENARIOS["second_attempt_success"]
    first: dict[str, str] = {}
    for mode in ("test_feedback", "neutral_notice", "none"):
        prompts, _ = _run(scenario, tmp_path / mode, db, mode)  # type: ignore[arg-type]
        first[mode] = prompts[0]
    assert len(set(first.values())) == 1


def test_none_mode_repeats_the_attempt_one_prompt(tmp_path: Path, db: Database) -> None:
    prompts, _ = _run(SCENARIOS["three_failures"], tmp_path, db, "none")
    assert prompts[0] == prompts[1] == prompts[2]


def test_repeated_patch_is_rejected_and_never_counted(tmp_path: Path, db: Database) -> None:
    base = SCENARIOS["three_failures"]
    scenario = dataclasses.replace(base, patches=[base.patches[0]] * 3)
    _, result = _run(scenario, tmp_path, db, "neutral_notice")
    assert result.outcome_kind is RepairOutcomeKind.FAILED_MAX_ATTEMPTS  # type: ignore[attr-defined]
    assert result.attempt_outcomes == [  # type: ignore[attr-defined]
        AttemptOutcome.TESTS_FAILED,
        AttemptOutcome.DUPLICATE_PATCH,
        AttemptOutcome.DUPLICATE_PATCH,
    ]
    with db.session() as session:
        diags = PatchAttemptDiagnosticRepository(session).list_records(experiment_id="exp")
    assert [d.rejection_code for d in diags] == [None, "duplicate_patch", "duplicate_patch"]
    assert len({d.patch_sha256 for d in diags}) == 1  # same hash recorded for the repeats
    assert len({d.raw_output_sha256 for d in diags}) == 1


def test_rejected_patch_diagnostics(tmp_path: Path, db: Database) -> None:
    _, result = _run(SCENARIOS["security_rejected"], tmp_path, db, "test_feedback")
    run_id = result.run_id  # type: ignore[attr-defined]
    with db.session() as session:
        patches = PatchRecordRepository(session).list_records(run_id=run_id)
        diags = PatchAttemptDiagnosticRepository(session).list_records(run_id=run_id)
    assert [p.outcome for p in patches] == [PatchOutcome.REJECTED, PatchOutcome.APPLIED]
    rejected, applied = diags
    assert rejected.patch_record_id == patches[0].id
    assert rejected.rejection_code == "test_file_forbidden"
    assert rejected.diagnostics_version == "patch-diag-v1"
    assert rejected.raw_output
    assert "assert True" in rejected.raw_output
    assert rejected.parsed_output is not None
    assert rejected.parsed_output["changes"][0]["path"] == "test_calc.py"
    assert rejected.parsed_output_sha256
    assert rejected.raw_output_sha256
    assert rejected.base_file_sha256
    assert all(len(h) == 64 for h in rejected.base_file_sha256.values())
    assert rejected.model_feedback_kind == "none"
    assert rejected.model_feedback_chars == 0
    assert applied.model_feedback_kind == "test_feedback"
    assert applied.model_feedback_version == "attempt-feedback-v1"
    assert applied.model_feedback_text
    assert "test_file_forbidden" in applied.model_feedback_text
    assert applied.model_feedback_chars == patches[1].feedback_chars > 0


def test_neutral_notice_is_recorded_as_such(tmp_path: Path, db: Database) -> None:
    _, result = _run(SCENARIOS["second_attempt_success"], tmp_path, db, "neutral_notice")
    with db.session() as session:
        diags = PatchAttemptDiagnosticRepository(session).list_records(
            run_id=result.run_id  # type: ignore[attr-defined]
        )
        patches = PatchRecordRepository(session).list_records(
            run_id=result.run_id  # type: ignore[attr-defined]
        )
    assert [d.model_feedback_kind for d in diags] == ["none", "neutral_notice"]
    assert diags[1].model_feedback_version == "retry-neutral-v1"
    assert diags[1].model_feedback_text
    assert "# RETRY (attempt 2 of 3" in diags[1].model_feedback_text
    assert [p.feedback_chars for p in patches] == [0, 0]  # no test feedback was given


def test_diagnostics_redact_secrets(tmp_path: Path, db: Database) -> None:
    base = SCENARIOS["security_rejected"]
    leaky = {**base.patches[0], "rationale": f"Relax it, token={SECRET} works."}
    scenario = dataclasses.replace(base, patches=[leaky, base.patches[1]])
    _, result = _run(scenario, tmp_path, db, "test_feedback")
    with db.session() as session:
        diags = PatchAttemptDiagnosticRepository(session).list_records(
            run_id=result.run_id  # type: ignore[attr-defined]
        )
    first, second = diags
    assert first.secrets_redacted
    assert first.raw_output
    assert SECRET not in first.raw_output
    assert "***REDACTED***" in first.raw_output
    assert SECRET not in str(first.parsed_output)
    assert SECRET not in (second.model_feedback_text or "")


def test_diagnostics_size_limits_and_hashes_of_originals() -> None:
    from datetime import UTC, datetime

    from app.services.patch_diagnostics import (
        MAX_FEEDBACK_CHARS,
        MAX_PARSED_CHARS,
        AttemptDiagnostics,
        build_record,
        canonical_json,
        sha256_text,
    )

    raw = "y" * (MAX_RAW_CHARS + 500)
    parsed = {"changes": [{"new_block": "z" * (MAX_PARSED_CHARS + 10)}]}
    feedback = "f" * (MAX_FEEDBACK_CHARS + 10)
    record = build_record(
        AttemptDiagnostics(
            feedback_kind="test_feedback",
            feedback_text=feedback,
            raw_outputs=["first", raw],
            parsed_output=parsed,
        ),
        patch_record_id="p",
        run_id="r",
        experiment_id=None,
        attempt_number=1,
        outcome="REJECTED",
        rejection_code="limit_exceeded",
        now=datetime.now(UTC),
    )
    assert record.raw_outputs_count == 2
    assert record.raw_output_truncated
    assert record.raw_output
    assert len(record.raw_output) < MAX_RAW_CHARS + 100
    assert record.raw_output.startswith("----- raw output 1 of 2 -----\nfirst")
    assert record.raw_output_sha256 == sha256_text(raw)  # hash of the original final output
    assert record.raw_output_chars == len(raw)
    assert record.parsed_output_truncated
    assert record.parsed_output
    assert set(record.parsed_output) == {"_clipped_json"}
    assert record.parsed_output_sha256 == sha256_text(canonical_json(parsed))
    assert record.model_feedback_chars == len(feedback)
    assert record.model_feedback_text
    assert record.model_feedback_text.startswith("f" * MAX_FEEDBACK_CHARS + "\n... [clipped")
    assert not record.secrets_redacted
