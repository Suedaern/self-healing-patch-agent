from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import AppEnv, Settings
from app.domain.enums import LLMProviderType, PatchFormat


def _settings(**kwargs: object) -> Settings:
    return Settings(_env_file=None, **kwargs)  # type: ignore[arg-type]


def test_defaults() -> None:
    s = _settings()
    assert s.app_env is AppEnv.DEVELOPMENT
    assert s.max_repair_attempts == 3
    assert s.llm_provider is LLMProviderType.OLLAMA
    assert s.patch_format is PatchFormat.BLOCK_REPLACEMENT
    assert s.allow_test_modification is False
    assert s.is_sqlite


def test_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_REPAIR_ATTEMPTS", "5")
    monkeypatch.setenv("PATCH_FORMAT", "unified_diff")
    monkeypatch.setenv("LOG_LEVEL", "debug")
    monkeypatch.setenv("GITHUB_ALLOWED_WORKFLOWS", '["CI", "Tests"]')
    s = _settings()
    assert s.max_repair_attempts == 5
    assert s.patch_format is PatchFormat.UNIFIED_DIFF
    assert s.log_level == "DEBUG"
    assert s.github_allowed_workflows == ["CI", "Tests"]


def test_reads_dotenv_file(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("GITHUB_REPOSITORY=octo/demo\nLLM_MODEL=qwen\n", encoding="utf-8")
    s = Settings(_env_file=env)
    assert s.github_repository == "octo/demo"
    assert s.llm_model == "qwen"


@pytest.mark.parametrize("value", [0, 11, -1])
def test_max_attempts_bounds(value: int) -> None:
    with pytest.raises(ValidationError):
        _settings(max_repair_attempts=value)


@pytest.mark.parametrize("repo", ["no-slash", "a/b/c", "../etc", "owner/", "/name", "own er/x"])
def test_invalid_repository_rejected(repo: str) -> None:
    with pytest.raises(ValidationError, match="owner/name"):
        _settings(github_repository=repo)


def test_invalid_log_level_rejected() -> None:
    with pytest.raises(ValidationError, match="LOG_LEVEL"):
        _settings(log_level="verbose")


def test_openai_compatible_requires_base_url() -> None:
    with pytest.raises(ValidationError, match="LLM_API_BASE_URL"):
        _settings(llm_provider="openai_compatible")
    s = _settings(llm_provider="openai_compatible", llm_api_base_url="https://api.example/v1")
    assert s.llm_provider is LLMProviderType.OPENAI_COMPATIBLE


def test_production_requires_critical_settings() -> None:
    with pytest.raises(ValidationError) as excinfo:
        _settings(app_env="production")
    message = str(excinfo.value)
    for name in (
        "ADMIN_API_KEY",
        "GITHUB_WEBHOOK_SECRET",
        "GITHUB_TOKEN",
        "GITHUB_REPOSITORY",
        "LLM_MODEL",
    ):
        assert name in message


def test_production_valid_when_complete() -> None:
    s = _settings(
        app_env="production",
        admin_api_key="admin-key-value",
        github_webhook_secret="webhook-secret",
        github_token="ghp_" + "x" * 36,
        github_repository="octo/demo",
        llm_model="qwen2.5:7b-instruct",
    )
    assert s.app_env is AppEnv.PRODUCTION


def test_secrets_hidden_in_repr_and_collected() -> None:
    s = _settings(github_token=SecretStr("ghp_supersecretvalue1234567890"), llm_api_key="")
    assert "supersecret" not in repr(s)
    assert s.secret_values() == ["ghp_supersecretvalue1234567890"]


def test_empty_values_in_env_file_mean_unset(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("LLM_SEED=\nLLM_NUM_CTX=\nEXPERIMENT_ID=\nADMIN_API_KEY=\n", encoding="utf-8")
    s = Settings(_env_file=env)
    assert (s.llm_seed, s.llm_num_ctx, s.experiment_id, s.admin_api_key) == (None, None, None, None)


def test_shipped_env_example_is_valid() -> None:
    example = Path(__file__).resolve().parents[2] / ".env.example"
    s = Settings(_env_file=example)
    assert s.prompt_version == "analysis-v1"
    assert s.max_repair_attempts == 3


def test_legacy_patch_format_name_accepted() -> None:
    assert _settings(patch_format="search_replace").patch_format is PatchFormat.BLOCK_REPLACEMENT


def test_test_runner_defaults_are_safe() -> None:
    s = _settings()
    assert s.test_runner == "docker"
    assert s.test_install_network == "none"
    assert s.run_baseline_tests is True
    assert s.patch_prompt_version == "patch-v2"
    assert s.docker_image == "self-healing-test-runner:py3.13"


@pytest.mark.parametrize("network", ["host", "HOST", "Host"])
def test_host_network_for_install_rejected(network: str) -> None:
    with pytest.raises(ValidationError, match="host"):
        _settings(test_install_network=network)


@pytest.mark.parametrize("network", ["--privileged", "a b", "container:abc", ""])
def test_install_network_name_must_be_plain(network: str) -> None:
    with pytest.raises(ValidationError):
        _settings(test_install_network=network)


def test_named_install_network_allowed() -> None:
    assert _settings(test_install_network="shpa-egress").test_install_network == "shpa-egress"


def test_test_runner_choice_validated() -> None:
    assert _settings(test_runner="none").test_runner == "none"
    with pytest.raises(ValidationError):
        _settings(test_runner="podman")
