"""FAZ 8C-1C end to end with the fake LLM: prompt budget, analysis-v2 and apply policy safe-v2
together with the unchanged fail-closed-v1 guarantees (no real model, no network)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from app.domain.enums import RunStatus
from app.experiments.runner import ScenarioResult, run_scenario, scripted_provider
from app.experiments.scenarios import SCENARIOS, Scenario
from app.infrastructure.database.engine import Database
from app.infrastructure.database.migrator import upgrade_database
from app.infrastructure.database.repositories import (
    PatchRecordRepository,
    RepairOutcomeRepository,
    TestRecordRepository,
)
from app.services.prompt_budget import PromptBudget
from app.services.testing.fake_runner import FakeTestRunner
from app.services.token_counter import CharEstimate

COUNTER = CharEstimate(4.0)


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Database]:
    database = Database(f"sqlite:///{(tmp_path / 'reliability.db').as_posix()}")
    upgrade_database(database.engine)
    yield database
    database.dispose()


def _run(
    tmp_path: Path, db: Database, scenario: Scenario, **kw: Any
) -> tuple[ScenarioResult, Any, FakeTestRunner]:
    provider = scripted_provider(scenario)
    runner = FakeTestRunner(scenario.rules)
    kw.setdefault("pull_requests", "fake")
    result = run_scenario(
        scenario,
        workdir=tmp_path,
        database=db,
        test_runner=runner,
        provider_factory=lambda: provider,
        max_attempts=1,
        **kw,
    )
    return result, provider, runner


def _with_patch(old: str, new: str, path: str = "calc.py") -> Scenario:
    base = SCENARIOS["name_error"]
    patch = dict(base.patches[0])
    patch["changes"] = [{"path": path, "old_block": old, "new_block": new}]
    patch["target_files"] = [path]
    return replace(base, patches=[patch])


def _patch_records(db: Database, run_id: str):  # type: ignore[no-untyped-def]
    with db.session() as session:
        return PatchRecordRepository(session).list_records(run_id=run_id)


def _patched_tests(db: Database, run_id: str) -> int:
    with db.session() as session:
        records = TestRecordRepository(session).list_records(run_id=run_id)
    return sum(1 for r in records if r.kind.value == "PATCHED")


def test_prompt_over_budget_stops_before_any_model_call(tmp_path: Path, db: Database) -> None:
    result, provider, runner = _run(
        tmp_path,
        db,
        SCENARIOS["name_error"],
        prompt_budget=PromptBudget(COUNTER, num_ctx=600, reserve_output=0),
    )
    assert result.status is RunStatus.FAILED
    assert (result.failure_reason or "").startswith("prompt_budget_exceeded")
    assert provider.requests == []  # no analysis, no patch request
    assert runner.calls == []  # no baseline, no patched test
    assert result.github is not None
    assert result.github.pulls == []


def test_v2c_components_repair_and_record_the_applied_location(
    tmp_path: Path, db: Database
) -> None:
    # the model copied the line with trailing spaces: exact-v1 would say block_not_found
    scenario = _with_patch("    return a + c   ", "    return a + b")
    result, provider, _runner = _run(
        tmp_path,
        db,
        scenario,
        prompt_budget=PromptBudget(COUNTER, num_ctx=8192, reserve_output=2048),
        analysis_prompt_version="analysis-v2",
        patch_apply_policy="safe-v2",
        context_builder_version="v3",
        context_max_tokens=3500,
    )
    assert result.status is RunStatus.PR_CREATED
    with db.session() as session:
        outcome = RepairOutcomeRepository(session).get_for_run(result.run_id)
    assert outcome is not None
    assert outcome.verification_evidence  # fail-closed-v1 evidence still required
    [record] = _patch_records(db, result.run_id)
    proposal = record.proposal or {}
    assert proposal["apply_policy"] == "safe-v2"
    assert proposal["applied_changes"] == [
        {
            "path": "calc.py",
            "change": 1,
            "start_line": 2,
            "end_line": 2,
            "match": "trailing_whitespace",
        }
    ]
    for request in provider.requests:
        assert PromptBudget(COUNTER).count(request.messages) <= 6144
    prompt = json.loads(
        (tmp_path / "artifacts" / result.run_id / "analysis_prompt.json").read_text("utf-8")
    )
    assert prompt["prompt_version"] == "analysis-v2"
    assert prompt["prompt_fit"]["ok"] is True
    assert prompt["prompt_budget"]["limit"] == 6144


def test_exact_v1_default_is_unchanged(tmp_path: Path, db: Database) -> None:
    scenario = _with_patch("    return a + c   ", "    return a + b")
    result, _provider, _runner = _run(tmp_path, db, scenario)
    assert result.status is RunStatus.FAILED
    [record] = _patch_records(db, result.run_id)
    assert record.rejection_code == "block_not_found"
    assert "apply_policy" not in (record.proposal or {})


def test_syntax_breaking_patch_is_rejected_before_testing(tmp_path: Path, db: Database) -> None:
    scenario = _with_patch("return a + c", "return (a + b")
    result, _provider, _runner = _run(tmp_path, db, scenario, patch_apply_policy="safe-v2")
    assert result.status is RunStatus.FAILED
    [record] = _patch_records(db, result.run_id)
    assert record.rejection_code == "syntax_error_after_patch"
    assert _patched_tests(db, result.run_id) == 0  # no test run was spent on it
    assert result.github is not None
    assert result.github.pulls == []


def test_test_file_patch_is_still_forbidden_under_safe_v2(tmp_path: Path, db: Database) -> None:
    scenario = _with_patch("assert add(1, 2) == 3", "assert True", path="test_calc.py")
    result, _provider, _runner = _run(tmp_path, db, scenario, patch_apply_policy="safe-v2")
    assert result.status is RunStatus.FAILED
    [record] = _patch_records(db, result.run_id)
    assert record.rejection_code in ("test_file_forbidden", "file_not_in_context")


def test_test_blaming_analysis_never_reaches_the_patch_step(tmp_path: Path, db: Database) -> None:
    base = SCENARIOS["name_error"]
    analysis = dict(base.analysis)
    analysis["proposed_fix"] = "Update the test to expect the current result."
    scenario = replace(base, analysis=analysis)
    result, provider, runner = _run(tmp_path, db, scenario, analysis_prompt_version="analysis-v2")
    assert result.status is RunStatus.FAILED
    assert (result.failure_reason or "").startswith("llm_invalid_output")
    assert "failing test is the specification" in (result.failure_reason or "")
    assert len(provider.requests) == 2  # analysis + one JSON-repair turn, no patch request
    assert runner.calls == []
