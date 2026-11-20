"""FAZ 8C-2D-1 P0-2: prompt-diag-v1, measurement-only detection of silent prompt truncation."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.benchmark.config import ExperimentConfig
from app.benchmark.llm_recording import (
    CallLog,
    CallSequence,
    PromptDiagnostics,
    RecordingProvider,
)
from app.llm.base import ChatMessage, LLMRequest, LLMTimeoutError
from app.llm.mock_provider import MockLLMProvider

ROOT = Path(__file__).resolve().parents[2]


class Words:
    """Deterministic stand-in tokenizer: one token per whitespace-separated word."""

    name = "words"

    def count(self, text: str) -> int:
        return len(text.split())


def _diag(num_ctx: int = 100, reserve: int = 20) -> PromptDiagnostics:
    return PromptDiagnostics(Words(), num_ctx=num_ctx, reserve_output=reserve)


@pytest.mark.parametrize(
    ("exact", "provider", "cache", "diagnosis", "suspected"),
    [
        (50, 50, False, "consistent", False),
        (50, None, False, "provider_count_missing", False),  # missing is never evidence
        (50, 30, True, "provider_count_lower_prompt_cache_possible", False),
        (50, 30, False, "provider_count_lower_without_cache", True),
        (50, 60, False, "provider_count_higher", False),
        (150, 50, False, "exceeds_context_window", True),
        (150, None, False, "exceeds_context_window", True),
        (150, 150, True, "exceeds_context_window", True),
    ],
)
def test_diagnosis_rules(
    exact: int, provider: int | None, cache: bool, diagnosis: str, suspected: bool
) -> None:
    result = _diag().diagnose(exact, provider, cache_possible=cache)
    assert result["diagnosis"] == diagnosis
    assert result["prompt_truncation_suspected"] is suspected
    assert result["exceeds_context_window"] is (exact > 100)
    assert result["output_reserve_violated"] is (exact > 80)
    assert result["provider_prompt_tokens"] == provider
    assert result["num_ctx"] == 100
    assert result["reserve_output"] == 20
    # a diagnosis is never a model decline or an analysis verdict
    assert not {"declined", "analysis", "outcome"} & set(result)


def _request(words: int) -> LLMRequest:
    return LLMRequest(messages=[ChatMessage(role="user", content=" ".join(["w"] * words))])


def test_recorder_measures_every_call_and_handles_the_prompt_cache() -> None:
    log, sequence = CallLog(), CallSequence()
    inner = MockLLMProvider(["{}", "{}", "{}"], input_tokens=3, output_tokens=1)
    recorder = RecordingProvider(inner, log, sequence, diagnostics=_diag(num_ctx=100))
    recorder.generate(_request(40))  # first call after a reset: no cache possible
    recorder.generate(_request(41))  # repair turn: the provider may count only the new suffix
    first, second = (c.prompt_diagnostics for c in log.calls)
    assert first is not None
    assert second is not None
    assert first["prompt_cache_possible"] is False
    assert first["diagnosis"] == "provider_count_lower_without_cache"
    assert first["prompt_truncation_suspected"] is True
    assert second["prompt_cache_possible"] is True
    assert second["prompt_truncation_suspected"] is False
    summary = log.summary()
    assert summary["prompt_diagnostics_version"] == "prompt-diag-v1"
    assert summary["prompt_truncation_suspected_calls"] == 1
    assert summary["per_call"][0]["prompt_diagnostics"]["exact_prompt_tokens"] > 0
    sequence.reset()  # a model unload clears the cache
    recorder.generate(_request(40))
    assert log.calls[-1].prompt_diagnostics["prompt_cache_possible"] is False  # type: ignore[index]


def test_failed_calls_are_diagnosed_too() -> None:
    log = CallLog()
    inner = MockLLMProvider([LLMTimeoutError("slow")])
    recorder = RecordingProvider(inner, log, CallSequence(), diagnostics=_diag(num_ctx=10))
    with pytest.raises(LLMTimeoutError):
        recorder.generate(_request(20))
    diag = log.calls[0].prompt_diagnostics
    assert diag is not None
    assert diag["diagnosis"] == "exceeds_context_window"
    assert diag["provider_prompt_tokens"] is None


def test_without_diagnostics_the_record_is_unchanged() -> None:
    log = CallLog()
    RecordingProvider(MockLLMProvider(["{}"], input_tokens=3, output_tokens=1), log).generate(
        _request(5)
    )
    summary = log.summary()
    assert "prompt_diagnostics" not in summary["per_call"][0]
    new_keys = {
        "prompt_diagnostics_version",
        "prompt_truncation_suspected_calls",
        "prompt_exceeds_context_window_calls",
        "max_exact_prompt_tokens",
    }
    assert not new_keys & set(summary)


def test_archived_pilot_calls_are_diagnosed_as_reported_by_the_audit() -> None:
    """Exact counts (FAZ 8C-2C audit, local tokenizer) vs the provider's first-call counts."""
    rows = json.loads(
        (ROOT / "experiments/audits/shpa-v2-pilot-1-rca/prompt_token_counts.json").read_bytes()
    )["rows"]
    diag = PromptDiagnostics(Words(), num_ctx=8192, reserve_output=2048)
    verdicts = {
        (r["arm"], r["model"], r["case"]): diag.diagnose(
            r["exact_prompt_tokens"], r["provider_first_call_prompt_tokens"], cache_possible=False
        )
        for r in rows
    }
    suspected = sorted(k for k, v in verdicts.items() if v["prompt_truncation_suspected"])
    assert suspected == [
        ("A", "qwen2.5-3b", "boltons-research-shared-subtrees"),
        ("A", "qwen2.5-7b", "boltons-research-shared-subtrees"),
    ]
    for key in suspected:
        assert verdicts[key]["diagnosis"] == "exceeds_context_window"
        assert verdicts[key]["provider_prompt_tokens"] == 4098
    schema_a = verdicts[("A", "qwen2.5-3b", "schema-json-null-type")]
    assert schema_a["prompt_truncation_suspected"] is False
    assert schema_a["output_reserve_violated"] is True  # 8012 > 8192 - 2048
    assert all(v["diagnosis"] == "consistent" for k, v in verdicts.items() if k[0] in ("B", "C"))


def _config(**extra: object) -> dict[str, object]:
    return {
        "name": "d",
        "benchmark": "benchmark/v1",
        "models": [
            {
                "key": "m",
                "provider": "ollama",
                "model": "qwen2.5:3b-instruct-q4_K_M",
                "num_ctx": 8192,
                "digest": "0" * 64,
            }
        ],
        **extra,
    }


def test_configuration_rules_and_hash() -> None:
    plain = ExperimentConfig.model_validate(_config())
    explicit = ExperimentConfig.model_validate(_config(prompt_diagnostics=False))
    assert plain.sha256() == explicit.sha256()  # default keeps earlier hashes
    on = ExperimentConfig.model_validate(_config(prompt_diagnostics=True))
    assert on.sha256() != plain.sha256()
    assert on.system_version()["prompt_diagnostics"] == "prompt-diag-v1"
    assert "prompt_diagnostics" not in plain.system_version()
    bad = _config(prompt_diagnostics=True)
    bad["models"] = [{"key": "m", "provider": "ollama", "model": "x"}]
    with pytest.raises(ValueError, match="prompt_diagnostics needs"):
        ExperimentConfig.model_validate(bad)
