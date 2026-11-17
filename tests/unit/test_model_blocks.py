"""FAZ 7D-1: model-blocks-v1 order and the model-comparison configuration."""

from __future__ import annotations

import itertools
from pathlib import Path
from typing import Any

import pytest

from app.benchmark.config import (
    MODEL_BLOCK_PATTERN,
    ExperimentConfig,
    case_gaps,
    expand,
    load_config,
    model_block_check,
    plan_check,
    schedule,
    schedule_sha256,
)
from app.benchmark.dataset import load_benchmark

ROOT = Path(__file__).resolve().parents[2]
BENCHMARK = load_benchmark(ROOT / "benchmark" / "v1")
SUPPORTED = [c for c in BENCHMARK.cases if c.meta.supported]
DIGEST_3B = "357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b"
DIGEST_7B = "845dbda0ea48ed749caafd9e6037047aa19acfcfd82e704d7ca97d631a0b697e"


def _config(**overrides: Any) -> ExperimentConfig:
    data: dict[str, Any] = {
        "name": "mb",
        "models": [
            {"key": "a", "provider": "oracle", "model": "reference"},
            {"key": "b", "provider": "oracle", "model": "reference"},
        ],
        "feedback": ["retry_no_feedback"],
        "repetitions": 3,
        "runner": "local",
        "order": "model_blocks",
        "min_case_gap": 3,
    }
    data.update(overrides)
    return ExperimentConfig.model_validate(data)


def test_main_configuration_plans_294_unique_trials_in_six_balanced_blocks() -> None:
    config = load_config(ROOT / "experiments" / "configs" / "model-comparison-v1.yaml")
    cases = config.cases.select(BENCHMARK.cases)
    assert len(cases) == 49
    plan = expand(config, cases, "model-comparison-v1-1")
    check = plan_check(plan, config, len(cases))
    assert check["planned"] == check["expected"] == check["unique_combinations"] == 294
    assert check["adjacent_same_case"] == 0
    assert check["min_case_gap"] >= 3
    blocks = model_block_check(plan, config)
    assert blocks["pattern_matches"] is True
    assert blocks["block_models"] == [
        "qwen2.5-3b",
        "qwen2.5-7b",
        "qwen2.5-7b",
        "qwen2.5-3b",
        "qwen2.5-3b",
        "qwen2.5-7b",
    ]
    assert blocks["cases_per_block"] == [49]
    assert blocks["blocks_contiguous"] is True
    assert blocks["single_model_per_block"]
    assert blocks["single_repetition_per_block"]
    assert blocks["repeated_case_order_within_model"] is False
    assert blocks["unique_case_repetitions_per_model"] == {"qwen2.5-3b": 147, "qwen2.5-7b": 147}
    # paired seeds: repetition r has seed 42 + r for both models
    for t in plan:
        assert t.seed == 42 + t.repetition
    # the j-th block of a model holds that model's repetition j
    for t in plan:
        assert t.block is not None
        occurrence = [
            i for i in MODEL_BLOCK_PATTERN[: t.block + 1] if i == MODEL_BLOCK_PATTERN[t.block]
        ]
        assert t.repetition == len(occurrence) - 1
    assert {m.key: m.digest for m in config.models} == {
        "qwen2.5-3b": DIGEST_3B,
        "qwen2.5-7b": DIGEST_7B,
    }
    assert config.model_isolation is True
    assert config.memory_guard is not None
    assert config.memory_guard.min_available_mib == 768


def test_block_order_is_deterministic_seeded_and_gap_holds_across_boundaries() -> None:
    config = _config()
    first = expand(config, SUPPORTED, "x")
    again = expand(config, SUPPORTED, "x")
    assert [t.trial_id for t in first] == [t.trial_id for t in again]
    other = expand(_config(order_seed=7), SUPPORTED, "x")
    assert [t.case.case_id for t in first] != [t.case.case_id for t in other]
    gaps = [g for g in case_gaps(first) if g is not None]
    assert min(gaps) >= 3  # includes the five block boundaries
    rows = schedule(first)
    assert [r["block"] for r in rows] == sorted(r["block"] for r in rows)
    assert {r["block"] for r in rows} == set(range(6))


@pytest.mark.parametrize("seed", range(30))
def test_consecutive_blocks_of_a_model_never_share_the_case_order(seed: int) -> None:
    # 3 cases, gap 1: only 6 orders, so equal draws are frequent and must be redrawn
    cases = SUPPORTED[:3]
    config = _config(order_seed=seed, min_case_gap=1)
    plan = expand(config, cases, "y")
    check = model_block_check(plan, config)
    assert check["repeated_case_order_within_model"] is False
    orders: dict[str, list[list[str]]] = {}
    for block in range(6):
        members = [t for t in plan if t.block == block]
        orders.setdefault(members[0].model.key, []).append([t.case.case_id for t in members])
    for model_orders in orders.values():
        assert all(a != b for a, b in itertools.pairwise(model_orders))


def test_infeasible_gap_is_refused() -> None:
    with pytest.raises(ValueError, match="infeasible"):
        expand(_config(min_case_gap=5), SUPPORTED[:3], "z")


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"repetitions": 2}, "3 repetitions"),
        ({"feedback": ["single", "retry_no_feedback"]}, "1 strategy"),
        (
            {
                "models": [
                    {"key": "a", "provider": "oracle", "model": "r"},
                    {"key": "b", "provider": "oracle", "model": "r"},
                    {"key": "c", "provider": "oracle", "model": "r"},
                ]
            },
            "exactly 2 models",
        ),
    ],
)
def test_model_blocks_rejects_other_matrices(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _config(**overrides)


def test_new_fields_leave_earlier_configuration_hashes_unchanged() -> None:
    # FAZ 7C-2 main configuration: frozen hash recorded in its archive and frozen plan
    config = load_config(ROOT / "experiments" / "configs" / "strategy-ablation-v1.yaml")
    assert config.sha256().startswith("1f0defde")
    assert "model_isolation" not in config.identity()
    assert "memory_guard" not in config.identity()
    assert all("digest" not in m for m in config.identity()["models"])
    pilot = load_config(ROOT / "experiments" / "configs" / "model-pilot-7b-v1.yaml")
    assert pilot.sha256().startswith("6e2347c2")
    # earlier orders produce rows without a block field (their plan hashes are unchanged)
    interleaved = expand(config, SUPPORTED, "strategy-ablation-v1-1")
    assert schedule_sha256(schedule(interleaved)).startswith("28e611b7")
    assert "block" not in schedule(interleaved)[0]


def test_digest_and_isolation_settings_are_part_of_the_identity() -> None:
    config = load_config(ROOT / "experiments" / "configs" / "model-comparison-v1.yaml")
    identity = config.identity()
    assert identity["model_isolation"] is True
    assert identity["memory_guard"] == {
        "min_available_mib": 768,
        "recheck_seconds": 15.0,
        "rechecks": 4,
    }
    assert [m["digest"] for m in identity["models"]] == [DIGEST_3B, DIGEST_7B]
    data = config.model_dump(mode="json")
    data["memory_guard"]["min_available_mib"] = 512
    changed = ExperimentConfig.model_validate(data)
    assert changed.sha256() != config.sha256()  # thresholds cannot change silently on resume
    data["models"][0]["digest"] = "nothex"
    with pytest.raises(ValueError, match="digest"):
        ExperimentConfig.model_validate(data)
