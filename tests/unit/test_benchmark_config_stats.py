"""Experiment configuration, matrix expansion, reproducible hashing and statistics."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from app.benchmark.config import ExperimentConfig, expand, load_config, matrix_size, trial_id
from app.benchmark.dataset import load_benchmark
from app.benchmark.stats import (
    cluster_bootstrap_difference,
    cluster_bootstrap_mean,
    holm,
    mcnemar_exact,
    percentile,
    wilson,
)
from app.domain.enums import ErrorType, PatchFormat

ROOT = Path(__file__).resolve().parents[2]
CONFIGS = ROOT / "experiments" / "configs"
SUPPORTED_CATEGORIES = [e for e in ErrorType if e is not ErrorType.UNKNOWN]
OLLAMA = {"key": "m7", "provider": "ollama", "model": "qwen2.5:7b-instruct-q4_K_M"}


def _config(**overrides: object) -> ExperimentConfig:
    data: dict[str, object] = {"name": "t", "models": [OLLAMA]}
    data.update(overrides)
    return ExperimentConfig.model_validate(data)


@pytest.mark.parametrize(
    "name", ["smoke-oracle", "oracle-docker", "pilot", "feedback-ablation-small"]
)
def test_shipped_configs_load(name: str) -> None:
    config = load_config(CONFIGS / f"{name}.yaml")
    assert config.name == name


def test_pilot_matrix_size() -> None:
    config = load_config(CONFIGS / "pilot.yaml")
    assert matrix_size(config, 54) == 2 * 2 * 2 * 3 * 54 == 1296


def test_config_hash_is_stable_and_meaningful(tmp_path: Path) -> None:
    base = _config()
    assert base.sha256() == _config().sha256()
    assert base.sha256() == _config(output_dir="elsewhere").sha256()  # location excluded
    assert base.sha256() != _config(repetitions=2).sha256()
    changed = {**OLLAMA, "temperature": 0.2}
    assert base.sha256() != _config(models=[changed]).sha256()
    as_json = tmp_path / "c.json"
    as_json.write_bytes(json.dumps(base.model_dump(mode="json")).encode())
    as_yaml = tmp_path / "c.yaml"
    as_yaml.write_bytes(yaml.safe_dump(base.model_dump(mode="json")).encode())
    assert load_config(as_json).sha256() == load_config(as_yaml).sha256() == base.sha256()


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"runner": "local"}, "only allowed with oracle"),
        ({"models": [OLLAMA, OLLAMA]}, "unique"),
        ({"feedback": ["single", "single"]}, "duplicate"),
        ({"models": []}, "at least 1"),
        ({"repetitions": 0}, "greater than or equal"),
        ({"unknown_key": 1}, "Extra inputs"),
        ({"models": [{**OLLAMA, "provider": "openai"}]}, "provider"),
    ],
)
def test_invalid_configs(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        _config(**overrides)


def test_local_runner_allowed_for_oracle() -> None:
    oracle = {"key": "o", "provider": "oracle", "model": "ref"}
    assert _config(models=[oracle], runner="local").runner == "local"


def test_expand_order_seeds_and_ids() -> None:
    benchmark = load_benchmark(ROOT / "benchmark" / "v1")
    cases = benchmark.cases[:3]
    config = _config(
        models=[OLLAMA, {**OLLAMA, "key": "m3", "model": "qwen2.5:3b-instruct-q4_K_M"}],
        feedback=["single", "feedback"],
        patch_formats=["block_replacement", "unified_diff"],
        repetitions=2,
    )
    plan = expand(config, cases, "exp1")
    assert len(plan) == matrix_size(config, 3) == 48
    assert len({t.trial_id for t in plan}) == 48
    assert plan == expand(config, cases, "exp1")  # deterministic
    first = plan[0]
    assert (first.model.key, first.feedback, first.patch_format, first.repetition) == (
        "m7",
        "single",
        PatchFormat.BLOCK_REPLACEMENT,
        0,
    )
    assert {t.max_attempts for t in plan if t.feedback == "single"} == {1}
    assert {t.max_attempts for t in plan if t.feedback == "feedback"} == {3}
    assert {t.seed for t in plan if t.repetition == 1} == {43}  # per_repetition
    fixed = expand(config.model_copy(update={"seed_strategy": "fixed"}), cases, "exp1")
    assert {t.seed for t in fixed} == {42}
    assert trial_id("exp1", "m7", "single", "block_replacement", 0, cases[0].case_id) == (
        first.trial_id
    )
    assert expand(config, cases, "exp2")[0].trial_id != first.trial_id


def test_case_selection() -> None:
    cases = load_benchmark(ROOT / "benchmark" / "v1").cases
    sel = _config(cases={"categories": ["NAME_ERROR"], "include_unsupported": False})
    chosen = sel.cases.select(cases)
    assert chosen
    assert {c.meta.category for c in chosen} == {ErrorType.NAME_ERROR}
    assert all(c.meta.supported for c in chosen)
    by_id = _config(cases={"ids": ["ast-01-off-by-one-range"]}).cases.select(cases)
    assert [c.case_id for c in by_id] == ["ast-01-off-by-one-range"]
    with pytest.raises(ValueError, match="unknown case ids"):
        _config(cases={"ids": ["nope"]}).cases.select(cases)
    assert len(_config(cases={"limit": 5}).cases.select(cases)) == 5


# ------------------------------------------------------------------ statistics
@pytest.mark.parametrize(
    ("k", "n", "low", "high"),
    [(0, 10, 0.0, 0.2775), (5, 10, 0.2366, 0.7634), (10, 10, 0.7225, 1.0), (1, 1, 0.2065, 1.0)],
)
def test_wilson(k: int, n: int, low: float, high: float) -> None:
    assert wilson(k, n) == (low, high)


def test_wilson_empty() -> None:
    assert wilson(0, 0) == (None, None)


@pytest.mark.parametrize(
    ("b", "c", "p"),
    [(0, 0, 1.0), (0, 5, 0.0625), (5, 0, 0.0625), (3, 3, 1.0), (1, 9, 0.021484375)],
)
def test_mcnemar_exact(b: int, c: int, p: float) -> None:
    assert mcnemar_exact(b, c) == pytest.approx(p)


def test_holm() -> None:
    adjusted = holm({"a": 0.01, "b": 0.04, "c": 0.03})
    assert adjusted == {"a": 0.03, "c": 0.06, "b": 0.06}
    assert holm({}) == {}


def test_percentile() -> None:
    assert percentile([], 50) is None
    assert percentile([5], 90) == 5
    assert percentile([1, 2, 3, 4], 50) == 2.5
    assert percentile(list(range(1, 11)), 90) == pytest.approx(9.1)


def test_cluster_bootstrap_is_deterministic_and_bounded() -> None:
    clusters = {f"c{i}": [1.0, 1.0, 0.0] if i % 2 else [0.0] for i in range(20)}
    first = cluster_bootstrap_mean(clusters)
    assert first == cluster_bootstrap_mean(clusters)
    low, high = first
    assert low is not None
    assert high is not None
    assert 0.0 <= low <= high <= 1.0
    assert cluster_bootstrap_mean({}) == (None, None)
    same = cluster_bootstrap_difference({"a": [(1.0, 1.0)], "b": [(0.0, 0.0)]})
    assert same == (0.0, 0.0)


# ------------------------------------------------------------------ FAZ 7B: system versions
# Hashes recorded with the FAZ 7A code (commit 33e03eb, tag context-v1). Fields added later must
# not change them, otherwise archived experiments could no longer be identified or resumed.
FAZ7A_CONFIG_HASHES = {
    "feedback-ablation-small.yaml": (
        "941b43b4d90f2f5aee2254834409cea8a05fbb03d57f7f993267342133cad6b6"
    ),
    "oracle-docker.yaml": "6cd7688f95a06c4a7fd8a4d35def7afa49b83935d98ea391a5f0410cf22ee585",
    "pilot.yaml": "b177f80e67059c357119255b7fb698bb15d0e05657207eccb940f28cb0c16804",
    "smoke-oracle.yaml": "96591ecb4a2a06c6f5a5e748403f1b43faa722356088f70acb75fd8ab05731f1",
}


@pytest.mark.parametrize(("name", "digest"), sorted(FAZ7A_CONFIG_HASHES.items()))
def test_faz7a_config_hashes_are_preserved(name: str, digest: str) -> None:
    config = load_config(CONFIGS / name)
    assert config.sha256() == digest
    assert config.context_builder == "v1"
    assert config.warmup is False


def test_non_default_post_v1_fields_change_identity() -> None:
    base = load_config(CONFIGS / "oracle-docker.yaml")
    v2 = base.model_copy(update={"context_builder": "v2"})
    warm = base.model_copy(update={"warmup": True})
    assert len({base.sha256(), v2.sha256(), warm.sha256()}) == 3
    assert "context_builder" not in base.identity()
    assert v2.identity()["context_builder"] == "v2"


def test_system_version() -> None:
    config = load_config(CONFIGS / "oracle-docker-v2.yaml")
    assert config.system_version() == {
        "context_builder": "v2",
        "classifier": "v1",
        "patch_prompt": "patch-v2",
        "patch_diagnostics": "patch-diag-v1",
        "verification": "fail-closed-v1",
        # FAZ 8C-1C components at their defaults (earlier behaviour)
        "analysis_prompt": "analysis-v1",
        "analysis_validation": "analysis-validation-v1",
        "patch_apply": "exact-v1",
        "prompt_budget": "off",
    }


def test_v2_oracle_config_differs_from_v1_only_in_system_version_and_name() -> None:
    v1 = load_config(CONFIGS / "oracle-docker.yaml").identity()
    v2 = load_config(CONFIGS / "oracle-docker-v2.yaml").identity()
    differing = {k for k in set(v1) | set(v2) if v1.get(k) != v2.get(k)}
    assert differing == {"name", "description", "context_builder"}


@pytest.mark.parametrize(
    ("name", "trials"), [("smoke-llm.yaml", 8), ("feedback-ablation-v2.yaml", 98)]
)
def test_llm_preparation_configs(name: str, trials: int) -> None:
    config = load_config(CONFIGS / name)
    benchmark = load_benchmark(ROOT / "benchmark" / "v1")
    cases = config.cases.select(benchmark.cases)
    assert matrix_size(config, len(cases)) == trials
    assert config.context_builder == "v2"
    assert config.warmup is True
    assert config.runner == "docker"  # model-generated code never runs on the host
    post_hoc = {"ast-04-reversed-sort", "ast-06-mutable-default", "ast-07-format-padding"}
    if name == "smoke-llm.yaml":
        assert not post_hoc & {c.case_id for c in cases}
        assert {c.meta.category for c in cases if c.meta.supported} == set(SUPPORTED_CATEGORIES)
