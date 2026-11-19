"""analysis-validation-v2 and prompt analysis-v2 (FAZ 8C-1C); analysis-v1 stays unchanged."""

from __future__ import annotations

import json
from typing import Any

import pytest

from app.agents.analysis_agent import VALIDATION_POLICIES, AnalysisAgent
from app.agents.output_models import (
    OutputValidationError,
    ground_analysis,
    ground_analysis_v2,
    parse_model_output,
    parse_model_output_v2,
)
from app.agents.prompts import load_prompts
from app.domain.analysis import Classification, ContextSnippet, ErrorFinding, RepositoryContext
from app.domain.enums import ErrorType
from app.llm.mock_provider import MockLLMProvider
from tests.helpers import analysis_json

E = ErrorType
ALLOWED = {"src/calc.py", "tests/test_calc.py"}
RANGES = {"src/calc.py": [(1, 10)], "tests/test_calc.py": [(1, 8)]}


def _result(**overrides: Any):  # type: ignore[no-untyped-def]
    return parse_model_output(analysis_json(**overrides))


def _ground(**overrides: Any):  # type: ignore[no-untyped-def]
    return ground_analysis_v2(
        _result(**overrides),
        allowed_files=ALLOWED,
        classifier_category=E.NAME_ERROR,
        review_threshold=0.5,
        context_ranges=RANGES,
    )


# ------------------------------------------------------------------ explicit schema errors
def test_percentage_confidence_is_rejected_with_an_explicit_message() -> None:
    with pytest.raises(OutputValidationError) as v1:
        parse_model_output(analysis_json(confidence=95))
    assert "confidence: less_than_equal" in v1.value.reason  # analysis-v1: unchanged text
    with pytest.raises(OutputValidationError) as v2:
        parse_model_output_v2(analysis_json(confidence=95))
    assert "between 0 and 1 (got 95)" in v2.value.reason
    assert "write 0.95 instead of 95" in v2.value.reason
    with pytest.raises(OutputValidationError, match="between 0 and 1"):
        parse_model_output_v2(analysis_json(confidence="high"))


def test_missing_and_enum_errors_name_the_field() -> None:
    data = json.loads(analysis_json())
    del data["proposed_fix"]
    data["error_category"] = "WHATEVER"
    with pytest.raises(OutputValidationError) as exc:
        parse_model_output_v2(json.dumps(data))
    assert "missing required field 'proposed_fix'" in exc.value.reason
    assert "error_category must be one of" in exc.value.reason


def test_values_are_never_coerced() -> None:
    assert parse_model_output_v2(analysis_json(confidence=0.95)).confidence == 0.95
    with pytest.raises(OutputValidationError):
        parse_model_output_v2(analysis_json(confidence=1.5))


# ------------------------------------------------------------------ tests are the specification
def test_analysis_targeting_only_test_files_is_rejected() -> None:
    with pytest.raises(OutputValidationError, match="only test files"):
        _ground(affected_files=["tests/test_calc.py"])
    v1 = ground_analysis(
        _result(affected_files=["tests/test_calc.py"]),
        allowed_files=ALLOWED,
        classifier_category=E.NAME_ERROR,
        review_threshold=0.5,
    )
    assert v1.result.affected_files == ["tests/test_calc.py"]  # v1 accepted this


@pytest.mark.parametrize(
    "fix",
    [
        "Update the test to expect '1024B'.",
        "Adjust the assertion to compare keys only.",
        "Relax the expected value in test_returns.",
        "The test is wrong: the expected output should be 501901.",
        "Change the expected values in the failing test.",
        "Skip the failing test until upstream fixes it.",
    ],
)
def test_test_blaming_fixes_are_rejected(fix: str) -> None:
    with pytest.raises(OutputValidationError, match="failing test is the specification"):
        _ground(proposed_fix=fix)


@pytest.mark.parametrize(
    "fix",
    [
        "In add(), return a + b instead of a + c so that the test passes.",
        "Fix the comparison in __eq__ so values are compared, as the test expects.",
        "Change the regular expression MULTIPLE_PATTERN to accept 'int | str:'.",
    ],
)
def test_production_fixes_that_mention_tests_are_accepted(fix: str) -> None:
    assert _ground(proposed_fix=fix).result.is_supported


def test_mixed_test_and_production_files_drop_the_test_file() -> None:
    validated = _ground(affected_files=["src/calc.py", "tests/test_calc.py"])
    assert validated.result.affected_files == ["src/calc.py"]
    assert "dropped_test_file:tests/test_calc.py" in validated.warnings
    assert validated.result.requires_human_review


def test_reasoned_decline_required() -> None:
    with pytest.raises(OutputValidationError, match="limitations"):
        _ground(is_supported=False, limitations=[])
    declined = _ground(
        is_supported=False,
        limitations=["The test contradicts the documented behaviour; a human must decide."],
        proposed_fix="Ask a maintainer whether the expected value is intended.",
    )
    assert not declined.result.is_supported


def test_ungrounded_references_are_recorded_and_force_review() -> None:
    validated = _ground(
        evidence=["src/calc.py:6 returns a + c", "src/calc.py:250 also wrong"],
        root_cause="See src/other.py:12 for the helper.",
    )
    assert "ungrounded_line_reference:src/calc.py:250" in validated.warnings
    assert "ungrounded_file_reference:src/other.py" in validated.warnings
    assert not any("src/calc.py:6" in w for w in validated.warnings)
    assert validated.result.requires_human_review


def test_affected_file_known_only_from_the_log_is_flagged() -> None:
    validated = ground_analysis_v2(
        _result(affected_files=["src/calc.py"]),
        allowed_files=ALLOWED,
        classifier_category=E.NAME_ERROR,
        review_threshold=0.5,
        context_ranges={"tests/test_calc.py": [(1, 8)]},
    )
    assert "ungrounded_file_not_shown:src/calc.py" in validated.warnings


def test_allow_test_modification_keeps_the_v1_freedom() -> None:
    validated = ground_analysis_v2(
        _result(affected_files=["tests/test_calc.py"], proposed_fix="Update the test."),
        allowed_files=ALLOWED,
        classifier_category=E.NAME_ERROR,
        review_threshold=0.5,
        context_ranges=RANGES,
        allow_test_modification=True,
    )
    assert validated.result.affected_files == ["tests/test_calc.py"]


# ------------------------------------------------------------------ prompt versions
def test_analysis_v2_prompt_is_versioned_and_v1_unchanged() -> None:
    v1, v2 = load_prompts("analysis-v1"), load_prompts("analysis-v2")
    assert v1.sha256 != v2.sha256
    assert "Failing tests are the specification" in v2.system.template
    assert "Failing tests are the specification" not in v1.system.template
    assert "Percentages such as 70 are invalid" in v2.system.template
    assert v1.user.template == v2.user.template
    assert VALIDATION_POLICIES == {"analysis-v2": "analysis-validation-v2"}


def _classification() -> Classification:
    finding = ErrorFinding(
        category=E.NAME_ERROR, message="m", file="src/calc.py", line=6, exception_type="NameError"
    )
    return Classification(category=E.NAME_ERROR, primary=finding, findings=[finding], reason="r")


def _context() -> RepositoryContext:
    snippet = ContextSnippet(
        path="src/calc.py", start_line=1, end_line=10, content="def add(a, b):\n", reason="r"
    )
    return RepositoryContext(
        snippets=[snippet], omitted=[], total_chars=15, estimated_tokens=4, budget_tokens=6000
    )


def test_agent_uses_the_repair_turn_with_the_explicit_reason() -> None:
    provider = MockLLMProvider(
        [
            analysis_json(affected_files=["src/calc.py"], proposed_fix="Update the test."),
            analysis_json(),
        ]
    )
    agent = AnalysisAgent(provider, load_prompts("analysis-v2"))
    assert agent.validation_policy == "analysis-validation-v2"
    outcome = agent.analyze(_classification(), _context())
    assert outcome.analysis is not None
    assert len(provider.requests) == 2
    assert "failing test is the specification" in provider.requests[1].messages[-1].content


def test_agent_with_analysis_v1_keeps_the_old_validation() -> None:
    provider = MockLLMProvider([analysis_json(proposed_fix="Update the test.")])
    agent = AnalysisAgent(provider, load_prompts("analysis-v1"))
    assert agent.validation_policy == "analysis-validation-v1"
    assert agent.analyze(_classification(), _context()).analysis is not None
