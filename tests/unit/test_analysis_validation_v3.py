"""FAZ 8C-2D-1 P1-4: analysis-validation-v3 (recorded pilot outputs and a fake LLM only)."""

from __future__ import annotations

import csv
import io
import json
import tarfile
from pathlib import Path
from typing import Any

import pytest

from app.agents.analysis_agent import AnalysisAgent
from app.agents.output_models import (
    DECLINE_CLASSES,
    REJECTED_DECLINE_CLASSES,
    classify_decline,
)
from app.agents.prompts import load_prompts
from app.benchmark.config import ExperimentConfig
from app.domain.analysis import Classification, RepositoryContext
from app.llm.base import LLMRequest
from app.llm.mock_provider import MockLLMProvider

ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / "experiments" / "archive" / "shpa-v2-pilot-1"
TARBALL = ROOT / "experiments" / "audits" / "shpa-v2-pilot-1-rca" / "run_artifacts.tar.gz"


def _recorded(case: str) -> tuple[Classification, RepositoryContext, list[str]]:
    """C arm, 3B: classification, context and the two raw analysis outputs of the pilot."""
    with (ARCHIVE / "c" / "trials.csv").open(encoding="utf-8", newline="") as handle:
        run_id = next(
            r["run_id"] for r in csv.DictReader(handle)
            if r["case_id"] == case and r["model_key"] == "qwen2.5-3b"
        )  # fmt: skip
    base = f"shpa-v2-pilot-c-1/runs/artifacts/{run_id}/"
    with tarfile.open(fileobj=io.BytesIO(TARBALL.read_bytes())) as tar:

        def read(name: str) -> Any:
            handle = tar.extractfile(base + name)
            assert handle is not None
            return json.loads(handle.read())

        analysis, prompt = read("analysis.json"), read("analysis_prompt.json")
    return (
        Classification.model_validate(analysis["classification"]),
        RepositoryContext.model_validate(analysis["context"]),
        prompt["raw_outputs"],
    )


class Capture:
    def __init__(self, outputs: list[str]) -> None:
        self.requests: list[LLMRequest] = []
        self._outputs = list(outputs)

    def __call__(self, request: LLMRequest) -> str:
        self.requests.append(request)
        return self._outputs.pop(0)


def _agent(outputs: list[str], policy: str | None) -> tuple[AnalysisAgent, Capture]:
    capture = Capture(outputs)
    agent = AnalysisAgent(
        MockLLMProvider(capture), load_prompts("analysis-v2"), validation_policy=policy
    )
    return agent, capture


@pytest.mark.parametrize(
    ("case", "decline_class"),
    [
        ("boltons-research-shared-subtrees", "code_claimed_unmodifiable"),
        ("docstring-rest-trailing-block", "code_claimed_unmodifiable"),
        ("schema-json-null-type", "limitation_describes_defect"),
    ],
)
def test_v2_reproduces_the_pilot_and_v3_no_longer_invites_the_decline(
    case: str, decline_class: str
) -> None:
    classification, context, raws = _recorded(case)
    assert len(raws) == 2
    # v2 (unchanged, reproducible): test-only analysis -> repair text offers the escape ->
    # the model declines on the second turn and the decline is accepted
    agent, capture = _agent(raws, None)
    v2 = agent.analyze(classification, context)
    assert agent.validation_policy == "analysis-validation-v2"
    assert "is_supported=false" in capture.requests[1].messages[-1].content
    assert v2.analysis is not None
    assert v2.analysis.result.is_supported is False
    # v3: the repair text asks to re-assess the production target, without the escape ...
    agent, capture = _agent(raws, "analysis-validation-v3")
    v3 = agent.analyze(classification, context)
    repair = capture.requests[1].messages[-1].content
    assert "is_supported=false" not in repair
    assert "name the production" in repair
    # ... and the recorded decline (an invalid reason) is not accepted as a decline
    assert v3.analysis is None
    assert v3.invalid_reason is not None
    assert v3.invalid_reason.startswith(f"invalid_decline_reason:{decline_class}")


def _output(**overrides: Any) -> str:
    data = {
        "error_category": "PYTEST_ASSERTION_FAILURE",
        "root_cause": "The parser keeps the trailing block in the last field.",
        "explanation": "The regular expression only stops at the next field.",
        "affected_files": ["docstring_parser/rest.py"],
        "evidence": ["AssertionError"],
        "proposed_fix": "Stop the field at a blank line followed by unindented text.",
        "confidence": 0.8,
        "is_supported": True,
        "requires_human_review": False,
        "limitations": [],
    }
    data.update(overrides)
    return json.dumps(data)


@pytest.mark.parametrize(
    ("limitation", "decline_class"),
    [
        (
            "The definition of parse() was not shown in the provided context.",
            "insufficient_context",
        ),
        ("The failure is caused by the test environment configuration.", "outside_repository_code"),
        ("The request may involve sensitive information.", "policy_or_sensitivity"),
        ("The evidence is contradictory.", "insufficient_context"),
        ("No reason I can state precisely.", "unspecified"),
    ],
)
def test_genuine_declines_are_kept_classified_and_never_accepted_as_supported(
    limitation: str, decline_class: str
) -> None:
    classification, context, _raws = _recorded("docstring-rest-trailing-block")
    output = _output(is_supported=False, requires_human_review=True, limitations=[limitation])
    agent, _capture = _agent([output], "analysis-validation-v3")
    outcome = agent.analyze(classification, context)
    assert outcome.analysis is not None
    assert outcome.analysis.result.is_supported is False
    assert f"decline_reason:{decline_class}" in outcome.analysis.warnings


def test_test_only_analysis_is_still_rejected_and_a_production_answer_accepted() -> None:
    classification, context, _raws = _recorded("docstring-rest-trailing-block")
    test_only = _output(affected_files=["docstring_parser/tests/test_rest.py"])
    production = _output()
    agent, capture = _agent([test_only, production], "analysis-validation-v3")
    outcome = agent.analyze(classification, context)
    assert outcome.analysis is not None
    assert outcome.analysis.result.is_supported is True
    assert outcome.analysis.result.affected_files == ["docstring_parser/rest.py"]
    assert len(capture.requests) == 2


def test_classifier_of_decline_reasons() -> None:
    assert set(REJECTED_DECLINE_CLASSES) < set(DECLINE_CLASSES)
    assert classify_decline(["part of a third-party library and cannot be modified"]) == (
        "code_claimed_unmodifiable"
    )
    assert classify_decline(["json_schema does not handle the null type correctly"]) == (
        "limitation_describes_defect"
    )
    assert classify_decline([]) == "unspecified"


def test_configuration_versions_the_new_validation() -> None:
    base: dict[str, Any] = {
        "name": "x",
        "benchmark": "benchmark/v1",
        "models": [{"key": "m", "provider": "ollama", "model": "m"}],
        "analysis_prompt_version": "analysis-v2",
    }
    v2 = ExperimentConfig.model_validate(base)
    v3 = ExperimentConfig.model_validate({**base, "analysis_validation": "analysis-validation-v3"})
    assert v2.system_version()["analysis_validation"] == "analysis-validation-v2"
    assert v3.system_version()["analysis_validation"] == "analysis-validation-v3"
    assert v2.sha256() != v3.sha256()
    with pytest.raises(ValueError, match="requires analysis_prompt_version analysis-v2"):
        ExperimentConfig.model_validate(
            {
                **base,
                "analysis_prompt_version": "analysis-v1",
                "analysis_validation": "analysis-validation-v3",
            }
        )
    with pytest.raises(ValueError, match="not available for prompt"):
        AnalysisAgent(
            MockLLMProvider(["{}"]), load_prompts("analysis-v1"),
            validation_policy="analysis-validation-v3",
        )  # fmt: skip
