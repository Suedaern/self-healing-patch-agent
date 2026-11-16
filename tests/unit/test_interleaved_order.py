"""FAZ 7C-1.5: interleaved order, plan checks, call sequence, unload helper, new analyses."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.benchmark.config import (
    ExperimentConfig,
    case_gaps,
    expand,
    load_config,
    plan_check,
    position_balance,
    schedule,
    schedule_sha256,
    segment_of,
)
from app.benchmark.connection_probe import unload_model
from app.benchmark.dataset import load_benchmark
from app.benchmark.llm_recording import CallLog, CallSequence, RecordingProvider, warm_up
from app.benchmark.metrics import TrialRow
from app.benchmark.strategy_analysis import (
    analyse_strategies,
    cache_covariates,
    first_attempt_consistency,
    repetition_variation,
    sensitivity,
)
from app.llm.base import ChatMessage, GenerationConfig, LLMRequest, LLMResponse

ROOT = Path(__file__).resolve().parents[2]
CONFIGS = ROOT / "experiments" / "configs"
MODEL = {"key": "m", "provider": "ollama", "model": "qwen2.5:3b-instruct-q4_K_M"}


@pytest.fixture(scope="module")
def cases() -> list[Any]:
    return [c for c in load_benchmark(ROOT / "benchmark" / "v1").cases if c.meta.supported]


def _config(**overrides: Any) -> ExperimentConfig:
    data: dict[str, Any] = {
        "name": "i",
        "models": [MODEL],
        "feedback": ["single", "retry_no_feedback", "retry_with_feedback"],
        "repetitions": 3,
        "order": "interleaved",
    }
    data.update(overrides)
    return ExperimentConfig.model_validate(data)


# ------------------------------------------------------------------ interleaved order
def test_main_configuration_plans_441_unique_balanced_trials(cases: list[Any]) -> None:
    config = load_config(CONFIGS / "strategy-ablation-v1.yaml")
    assert config.order == "interleaved"
    plan = expand(config, cases, "strategy-ablation-v1-1")
    check = plan_check(plan, config, len(cases))
    assert check == {
        "planned": 441,
        "expected": 441,
        "unique_combinations": 441,
        "unique_trial_ids": 441,
        "positions_contiguous": True,
        "min_case_gap": check["min_case_gap"],
        "adjacent_same_case": 0,
    }
    assert check["min_case_gap"] >= 3
    balance = position_balance(plan)
    assert all(v == {"early": 49, "middle": 49, "late": 49} for v in balance.values())
    per_rep = Counter((segment_of(t.position, len(plan)), t.repetition) for t in plan)
    assert set(per_rep.values()) == {49}  # repetitions balanced over the thirds as well
    # every case: each third holds each strategy and each repetition exactly once
    for case in {t.case.case_id for t in plan}:
        mine = [t for t in plan if t.case.case_id == case]
        for third in ("early", "middle", "late"):
            members = [t for t in mine if segment_of(t.position, len(plan)) == third]
            assert len({t.feedback for t in members}) == 3
            assert len({t.repetition for t in members}) == 3


def test_interleaved_order_is_reproducible_and_seeded(cases: list[Any]) -> None:
    config = _config()
    first = [t.trial_id for t in expand(config, cases, "x")]
    assert first == [t.trial_id for t in expand(config, cases, "x")]
    other = [t.trial_id for t in expand(_config(order_seed=1), cases, "x")]
    assert other != first
    assert set(other) == set(first)


def test_schedule_rows_and_identity(cases: list[Any]) -> None:
    config = _config()
    plan = expand(config, cases, "x")
    rows = schedule(plan)
    assert {r["segment"] for r in rows} == {"early", "middle", "late"}
    assert rows[0]["case_gap"] is None
    assert all(r["case_gap"] is None or r["case_gap"] >= 3 for r in rows)
    assert schedule_sha256(rows) == schedule_sha256(schedule(expand(config, cases, "x")))
    assert schedule_sha256(rows) != schedule_sha256(schedule(expand(config, cases, "y")))


def test_gap_constraint_and_infeasible_gap(cases: list[Any]) -> None:
    few = cases[:4]
    plan = expand(_config(min_case_gap=3), few, "x")
    assert min(g for g in case_gaps(plan) if g is not None) >= 3
    with pytest.raises(ValueError, match="infeasible"):
        expand(_config(min_case_gap=3), cases[:2], "x")


def test_pilot_sized_interleaved_plan(cases: list[Any]) -> None:
    config = _config(repetitions=1)
    plan = expand(config, cases[:14], "x")
    check = plan_check(plan, config, 14)
    assert check["unique_combinations"] == 42
    assert check["adjacent_same_case"] == 0
    for counts in position_balance(plan).values():
        assert max(counts.values()) - min(counts.values()) <= 1


def test_interleaved_fields_enter_the_identity() -> None:
    interleaved = _config()
    assert interleaved.identity()["min_case_gap"] == 3
    assert "min_case_gap" not in _config(order="counterbalanced").identity()
    assert "llm_reset" not in interleaved.identity()
    assert _config(llm_reset="unload_before_trial").identity()["llm_reset"] == (
        "unload_before_trial"
    )


# ------------------------------------------------------------------ call sequence
class _Echo:
    name = "fake"
    model = "m"
    config = GenerationConfig(seed=42)

    def generate(self, request: LLMRequest) -> LLMResponse:
        return LLMResponse(text="{}", provider="fake", model="m", latency_ms=5)

    def close(self) -> None:
        return None


def test_call_sequence_marks_repeated_inputs_and_resets() -> None:
    sequence, log = CallSequence(), CallLog()
    a = LLMRequest(messages=[ChatMessage(role="user", content="a")])
    b = LLMRequest(messages=[ChatMessage(role="user", content="b")])
    provider = RecordingProvider(_Echo(), log, sequence)  # type: ignore[arg-type]
    for request in (a, a, b, a):
        provider.generate(request)
    sequence.reset()  # model unloaded
    provider.generate(a)
    assert [c.global_sequence for c in log.calls] == [1, 2, 3, 4, 5]
    assert [c.same_input_as_previous_call for c in log.calls] == [False, True, False, False, False]
    assert RecordingProvider(_Echo(), CallLog()).generate(a)  # type: ignore[arg-type]
    record = warm_up(_Echo(), now_iso="t", sequence=sequence)  # type: ignore[arg-type]
    assert record["status"] == "ok"
    assert sequence.count == 6  # the warm-up is part of the session's call order


def test_unload_model_waits_until_the_model_is_gone() -> None:
    seen: list[tuple[str, Any]] = []
    loaded = iter([True, True, False])

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/generate":
            seen.append(("generate", request.content))
            return httpx.Response(200, json={"done": True})
        names = [{"name": "m"}] if next(loaded) else []
        return httpx.Response(200, json={"models": names})

    ticks = iter(range(100))
    result = unload_model(
        "http://127.0.0.1:1",
        "m",
        transport=httpx.MockTransport(handler),
        sleep=lambda _s: None,
        clock=lambda: float(next(ticks)) / 1000,
    )
    assert result["unloaded"] is True
    assert seen
    assert b'"keep_alive":0' in seen[0][1].replace(b" ", b"")

    stuck = unload_model(
        "http://127.0.0.1:1",
        "m",
        timeout_seconds=0.01,
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json={"models": [{"model": "m"}]})
        ),
        sleep=lambda _s: None,
    )
    assert stuck == {"unloaded": False, "error": "timeout"}

    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    assert (
        unload_model("http://127.0.0.1:1", "m", transport=httpx.MockTransport(broken))["error"]
        == "ConnectError"
    )


# ------------------------------------------------------------------ analyses
def _row(case: str, strategy: str, rep: int, success: bool, **extra: Any) -> TrialRow:
    values: dict[str, Any] = {
        "trial_id": f"{case}-{strategy}-{rep}",
        "case_id": case,
        "category": "NAME_ERROR",
        "supported": True,
        "model_key": "m",
        "model": "m",
        "model_digest": None,
        "feedback": strategy,
        "max_attempts": 3,
        "patch_format": "block_replacement",
        "repetition": rep,
        "seed": 42 + rep,
        "status": "COMPLETED",
        "outcome_class": "VERIFIED" if success else "FAILED_MAX_ATTEMPTS",
        "success": success,
        "first_attempt_success": success,
        "attempts_used": 1,
        "attempts_to_success": 1 if success else None,
        "run_id": "r",
        "trial_ms": 1000,
        "total_repair_ms": None,
        "analysis_input_sha256": f"ai-{case}",
        "analysis_output_sha256": "ao",
        "first_patch_input_sha256": "pi",
        "first_patch_output_sha256": "po",
        "first_attempt_code": "verified" if success else "invalid_patch",
        "analysis_prompt_eval_ms": 3000,
        "analysis_load_ms": 10,
        "analysis_same_input_as_previous_call": False,
    }
    values.update(extra)
    return TrialRow(**values)


def _index(rows: list[TrialRow]) -> dict[str, dict[tuple[str, int], TrialRow]]:
    out: dict[str, dict[tuple[str, int], TrialRow]] = {}
    for r in rows:
        out.setdefault(r.feedback, {})[(r.case_id, r.repetition)] = r
    return out


def test_first_attempt_consistency_and_sensitivity() -> None:
    rows = [
        # c1: identical first step everywhere
        _row("c1", "single", 0, False),
        _row("c1", "retry_no_feedback", 0, True, first_attempt_success=False),
        _row("c1", "retry_with_feedback", 0, True, first_attempt_success=False),
        # c2: same analysis input, different analysis output (ABB) -> first step differs
        _row("c2", "single", 0, True, analysis_output_sha256="A", first_patch_input_sha256="x"),
        _row("c2", "retry_no_feedback", 0, False, analysis_output_sha256="B"),
        _row(
            "c2",
            "retry_with_feedback",
            0,
            False,
            analysis_output_sha256="B",
            first_patch_output_sha256="other",
        ),
    ]
    index = _index(rows)
    result = first_attempt_consistency(index)
    assert result["units_with_all_strategies"] == 2
    assert result["counts"]["analysis_input_equal"] == 2
    assert result["counts"]["analysis_output_different"] == 1
    assert result["counts"]["first_patch_input_different"] == 1
    # c1: 3 identical-input pairs; c2: B and C share the input "pi" but differ in output
    assert result["first_patch_identical_input_pairs"] == 4
    assert result["first_patch_identical_input_different_output"] == 1
    assert result["first_attempt_success_differs"] == ["c2#0"]
    entries = {
        e["contrast"]: e
        for e in sensitivity(
            (("single", "retry_no_feedback"), ("retry_no_feedback", "retry_with_feedback")), index
        )
    }
    matched = entries["retry_no_feedback - single"]["matched_first_patch_input"]
    assert matched["cases"] == 1  # only c1 started identically
    assert matched["difference"] == 1.0
    assert (
        entries["retry_with_feedback - retry_no_feedback"]["matched_analysis_output"]["cases"] == 2
    )
    rows_missing = [
        _row("c3", s, 0, False, first_patch_input_sha256=None)
        for s in ("single", "retry_no_feedback", "retry_with_feedback")
    ]
    assert first_attempt_consistency(_index(rows_missing))["counts"]["first_patch_input_n/a"] == 1


def test_repetition_variation_and_cache_covariates() -> None:
    rows = [
        _row("c1", "single", 0, True, analysis_output_sha256="A", analysis_prompt_eval_ms=20),
        _row("c1", "single", 1, False, analysis_output_sha256="B", analysis_load_ms=3000),
        _row(
            "c2",
            "single",
            0,
            False,
            analysis_same_input_as_previous_call=True,
            analysis_prompt_eval_ms=None,
        ),
        _row("c2", "single", 1, False, analysis_same_input_as_previous_call=None),
    ]
    variation = repetition_variation(_index(rows))["single"]
    assert variation == {
        "cases_with_repetitions": 2,
        "analysis_output_varies": 1,
        "first_patch_output_varies": 0,
        "outcome_varies": 1,
    }
    cache = cache_covariates(_index(rows))["single"]
    assert cache["analysis_calls_with_timings"] == 3
    assert cache["full_prefix_cached_inferred"] == 1
    assert cache["same_input_as_previous_call"] == 1
    assert cache["previous_call_unknown"] == 1
    assert cache["first_call_after_model_load"] == 1
    assert cache["success_when_cached"] == 1.0
    assert cache["success_when_not_cached"] == 0.0
    full = analyse_strategies(rows)
    assert full["analysis_version"] == "strategy-analysis-v2"
    assert "first_attempt_consistency" in full
    assert "cache_covariates" in full
    assert any("prompt" in note and "not the effect" in note for note in full["notes"])
