"""FAZ 8C-1C ablation configurations SHPA-v2-A/B/C (prepared, not run) and prompt_budget rules."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app.benchmark.config import ExperimentConfig, load_config
from app.benchmark.executor import BenchmarkExecutor, PromptBudgetUnavailableError
from app.services.token_counter import CharEstimate, TokenizerLoadError

ROOT = Path(__file__).resolve().parents[2]
CONFIGS = ROOT / "experiments" / "configs"


def _diff(a: dict[str, Any], b: dict[str, Any]) -> list[str]:
    return sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))


def test_frozen_faz8b_configuration_hash_is_unchanged() -> None:
    plan = json.loads((ROOT / "experiments/plans/validation-v1/plan.json").read_bytes())
    assert load_config(CONFIGS / "validation-v1.yaml").sha256() == plan["config_sha256"]


def test_each_shpa_version_differs_only_in_its_components() -> None:
    v1 = load_config(CONFIGS / "validation-v1.yaml")
    a = load_config(CONFIGS / "shpa-v2-a-dev.yaml")
    b = load_config(CONFIGS / "shpa-v2-b-dev.yaml")
    c = load_config(CONFIGS / "shpa-v2-c-dev.yaml")
    assert _diff(v1.identity(), a.identity()) == ["description", "name"]
    assert _diff(a.identity(), b.identity()) == [
        "context_builder",
        "context_max_tokens",
        "description",
        "name",
        "prompt_budget",
    ]
    assert _diff(b.identity(), c.identity()) == [
        "analysis_prompt_version",
        "description",
        "name",
        "patch_apply_policy",
    ]
    assert len({v1.sha256(), a.sha256(), b.sha256(), c.sha256()}) == 4
    versions = {k: x.system_version() for k, x in {"a": a, "b": b, "c": c}.items()}
    assert versions["a"]["prompt_budget"] == "off"
    assert versions["a"]["context_builder"] == "v2"
    assert versions["b"]["prompt_budget"] == "prompt-budget-v1"
    assert versions["b"]["analysis_prompt"] == "analysis-v1"
    assert versions["c"]["analysis_validation"] == "analysis-validation-v2"
    assert versions["c"]["patch_apply"] == "safe-v2"
    assert all(v["verification"] == "fail-closed-v1" for v in versions.values())


def _base(**extra: Any) -> dict[str, Any]:
    model = {
        "key": "m",
        "provider": "ollama",
        "model": "qwen2.5:3b-instruct-q4_K_M",
        "num_ctx": 8192,
        "max_output_tokens": 2048,
        "digest": "0" * 64,
    }
    model.update(extra.pop("model", {}))
    return {"name": "x", "benchmark": "benchmark/v1", "models": [model], **extra}


@pytest.mark.parametrize(
    ("model", "message"),
    [
        ({"num_ctx": 16384}, "num_ctx must equal"),
        ({"max_output_tokens": 4096}, "max_output_tokens exceeds"),
        ({"digest": None}, "needs the model digest"),
    ],
)
def test_prompt_budget_must_match_the_model_settings(model: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        ExperimentConfig.model_validate(_base(model=model, prompt_budget={}))


def test_prompt_budget_cannot_widen_the_context_window() -> None:
    with pytest.raises(ValueError, match="less than or equal to 8192"):
        ExperimentConfig.model_validate(_base(prompt_budget={"num_ctx": 16384}))


def test_unknown_analysis_prompt_is_refused() -> None:
    with pytest.raises(ValueError, match="analysis-v9"):
        ExperimentConfig.model_validate(_base(analysis_prompt_version="analysis-v9"))


def test_defaults_keep_earlier_hashes() -> None:
    plain = ExperimentConfig.model_validate(_base())
    explicit = ExperimentConfig.model_validate(
        _base(
            context_max_tokens=6000,
            prompt_budget=None,
            analysis_prompt_version="analysis-v1",
            patch_apply_policy="exact-v1",
        )
    )
    assert plain.sha256() == explicit.sha256()


def test_executor_refuses_to_start_without_an_exact_tokenizer(tmp_path: Path) -> None:
    config = ExperimentConfig.model_validate(_base(prompt_budget={}, output_dir=str(tmp_path)))

    def missing(_model: Any) -> Any:
        raise TokenizerLoadError("model not installed locally")

    executor = BenchmarkExecutor(config, tokenizer_factory=missing, project_root=ROOT)
    with pytest.raises(PromptBudgetUnavailableError, match="no exact tokenizer"):
        executor.run(experiment_run_id="refused")
    assert not (tmp_path / "refused").exists()  # nothing written

    ok = BenchmarkExecutor(
        config, tokenizer_factory=lambda _m: CharEstimate(4.0), project_root=ROOT
    )
    ok._load_budgets()
    budget = ok._budgets["m"]
    assert budget.limit == 6144
