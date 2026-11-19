"""Application configuration loaded from environment variables (and an optional ``.env``)."""

from __future__ import annotations

import re
from enum import StrEnum
from functools import lru_cache
from typing import Annotated, Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.domain.enums import LLMProviderType, PatchFormat

_REPOSITORY_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}$")


class AppEnv(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class LogFormat(StrEnum):
    TEXT = "text"
    JSON = "json"


PositiveSeconds = Annotated[int, Field(ge=1, le=3600)]


class Settings(BaseSettings):
    """All runtime settings. Secrets are ``SecretStr`` so they never appear in reprs or logs."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        # "KEY=" in .env means "not set": use the default instead of failing to parse "".
        env_ignore_empty=True,
    )

    # --- application ---------------------------------------------------------------------
    app_env: AppEnv = AppEnv.DEVELOPMENT
    app_host: str = "127.0.0.1"
    app_port: int = Field(default=8000, ge=1, le=65535)
    log_level: str = "INFO"
    log_format: LogFormat = LogFormat.TEXT
    admin_api_key: SecretStr | None = None

    # --- persistence ---------------------------------------------------------------------
    database_url: str = "sqlite:///./data/app.db"

    # --- background jobs -----------------------------------------------------------------
    job_queue_maxsize: int = Field(default=100, ge=1, le=10_000)
    job_worker_concurrency: int = Field(default=1, ge=1, le=16)

    # --- LLM -----------------------------------------------------------------------------
    llm_provider: LLMProviderType = LLMProviderType.OLLAMA
    llm_model: str = ""
    ollama_base_url: str = "http://localhost:11434"
    llm_api_key: SecretStr | None = None
    llm_api_base_url: str = ""
    llm_timeout_seconds: PositiveSeconds = 120
    llm_temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    llm_max_output_tokens: int = Field(default=4096, ge=256, le=65_536)
    llm_seed: int | None = Field(default=None, description="Fixed seed for reproducible runs")
    llm_response_format: Literal["json_schema", "json_object", "none"] = "json_schema"
    llm_num_ctx: int | None = Field(default=None, ge=512, le=1_048_576)
    llm_max_retries: int = Field(default=1, ge=0, le=5)
    llm_json_repair_attempts: int = Field(default=1, ge=0, le=3)

    # --- analysis ------------------------------------------------------------------------
    prompt_version: str = Field(default="analysis-v1", pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")
    analyze_unknown_errors: bool = False
    analysis_review_confidence_threshold: float = Field(default=0.5, ge=0.0, le=1.0)
    context_window_lines: int = Field(default=20, ge=1, le=500)
    context_max_file_bytes: int = Field(default=200_000, ge=1_000, le=5_000_000)
    context_max_snippet_chars: int = Field(default=8_000, ge=500, le=200_000)
    context_max_files: int = Field(default=8, ge=1, le=100)
    context_max_tokens: int = Field(default=6_000, ge=500, le=500_000)
    # Context selection rules (docs/architecture.md). v1 stays the default until v2 is adopted.
    context_builder_version: Literal["v1", "v2", "v3"] = "v1"
    # v3 only: local Qwen2 GGUF file (e.g. an Ollama blob) used read-only to *measure* the
    # exact token count of the context. Never downloaded; unset -> estimate only.
    context_tokenizer_gguf: str | None = None
    log_excerpt_max_chars: int = Field(default=6_000, ge=500, le=200_000)
    experiment_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9._-]{1,100}$")

    # --- GitHub --------------------------------------------------------------------------
    github_token: SecretStr | None = None
    github_webhook_secret: SecretStr | None = None
    github_repository: str = ""
    github_api_url: str = "https://api.github.com"
    github_allowed_workflows: list[str] = Field(default_factory=list)
    github_timeout_seconds: float = Field(default=30.0, gt=0, le=300)
    github_max_retries: int = Field(default=3, ge=0, le=10)
    github_retry_backoff_seconds: float = Field(default=1.0, ge=0, le=60)
    github_max_rate_limit_wait_seconds: int = Field(default=60, ge=0, le=3600)
    # "token": GITHUB_TOKEN (fine-grained PAT). "app": GitHub App installation token.
    github_auth_mode: Literal["token", "app"] = "token"
    github_app_id: str = Field(default="", pattern=r"^[0-9]{0,20}$")
    github_app_installation_id: int | None = Field(default=None, ge=1)
    github_app_private_key: SecretStr | None = None
    github_app_private_key_path: str = ""
    github_web_url: str = "https://github.com"

    # --- pull requests (phase 6) ---------------------------------------------------------
    # Off by default: nothing is ever pushed to GitHub unless explicitly enabled.
    pr_enabled: bool = False
    pr_draft: bool = True
    # When the repository does not support draft PRs: open a normal PR, or fail.
    pr_draft_fallback: Literal["ready", "fail"] = "ready"
    pr_lease_seconds: int = Field(default=600, ge=30, le=86_400)
    git_push_url: str = Field(
        default="",
        description="Push target; defaults to https://github.com/<GITHUB_REPOSITORY>.git.",
    )
    max_run_retries: int = Field(default=3, ge=0, le=20)

    # --- webhook -------------------------------------------------------------------------
    webhook_max_body_bytes: int = Field(default=5 * 1024 * 1024, ge=1024, le=25 * 1024 * 1024)

    # --- workflow logs -------------------------------------------------------------------
    log_archive_max_bytes: int = Field(default=50 * 1024 * 1024, ge=1024)
    log_max_uncompressed_bytes: int = Field(default=200 * 1024 * 1024, ge=1024)
    log_max_entry_bytes: int = Field(default=50 * 1024 * 1024, ge=1024)
    log_max_entries: int = Field(default=1000, ge=1, le=100_000)
    log_max_compression_ratio: int = Field(default=200, ge=10, le=10_000)

    # --- artifacts -----------------------------------------------------------------------
    artifacts_dir: str = "./data/artifacts"

    # --- repair loop ---------------------------------------------------------------------
    max_repair_attempts: int = Field(default=3, ge=1, le=10)
    patch_format: PatchFormat = PatchFormat.BLOCK_REPLACEMENT
    allow_test_modification: bool = False
    patch_prompt_version: str = Field(default="patch-v2", pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")
    patch_max_files: int = Field(default=3, ge=1, le=20)
    patch_max_changed_lines: int = Field(default=200, ge=1, le=5_000)
    patch_max_bytes: int = Field(default=50_000, ge=500, le=1_000_000)
    patch_context_max_chars: int = Field(default=30_000, ge=1_000, le=500_000)
    # FAZ 8C-1C: block apply policy and the optional full-prompt budget (prompt-budget-v1).
    # PROMPT_BUDGET_NUM_CTX set -> every LLM request is counted with the exact tokenizer from
    # CONTEXT_TOKENIZER_GGUF and must fit num_ctx - PROMPT_BUDGET_RESERVE_OUTPUT.
    patch_apply_policy: Literal["exact-v1", "safe-v2"] = "exact-v1"
    prompt_budget_num_ctx: int | None = Field(default=None, ge=512, le=1_048_576)
    prompt_budget_reserve_output: int = Field(default=2048, ge=0, le=65_536)

    # --- git workspace -------------------------------------------------------------------
    workspaces_dir: str = "./data/workspaces"
    git_timeout_seconds: PositiveSeconds = 120
    git_clone_url: str = Field(
        default="",
        description="Clone source; defaults to https://github.com/<GITHUB_REPOSITORY>.git. "
        "A local path is allowed for offline experiments.",
    )
    git_author_name: str = "self-healing-agent"
    git_author_email: str = "self-healing-agent@localhost"

    # --- test runner ---------------------------------------------------------------------
    test_runner: Literal["docker", "none"] = "docker"
    test_timeout_seconds: PositiveSeconds = 300
    test_install_timeout_seconds: PositiveSeconds = 300
    # "none" = offline check only. A Docker network NAME enables installs (explicit opt-in).
    test_install_network: str = Field(default="none", pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$")
    test_pip_index_url: str = ""
    test_requirements_files: list[str] = Field(default_factory=lambda: ["requirements.txt"])
    test_pytest_args: list[str] = Field(default_factory=list)
    test_collect_stats: bool = True
    run_baseline_tests: bool = True
    feedback_max_chars: int = Field(default=8_000, ge=500, le=100_000)
    docker_image: str = "self-healing-test-runner:py3.13"
    docker_memory_limit: str = Field(default="1g", pattern=r"^\d+[kmgKMG]?$")
    docker_cpu_limit: float = Field(default=1.0, gt=0, le=16)
    docker_pids_limit: int = Field(default=256, ge=16, le=10_000)
    docker_tmpfs_size: str = Field(default="256m", pattern=r"^\d+[kmgKMG]?$")
    docker_file_size_limit_bytes: int = Field(default=100 * 1024 * 1024, ge=1024 * 1024)
    docker_nofile_limit: int = Field(default=1024, ge=64, le=65_536)

    # ----------------------------------------------------------------- validators
    @field_validator("test_install_network")
    @classmethod
    def _no_host_network(cls, value: str) -> str:
        if value.lower() == "host":
            raise ValueError(
                "TEST_INSTALL_NETWORK=host is not allowed (would share the host network)"
            )
        return value

    @field_validator("patch_format", mode="before")
    @classmethod
    def _legacy_patch_format(cls, value: object) -> object:
        # Phase 1-3 name of block_replacement; accepted so existing .env files keep working.
        return "block_replacement" if value == "search_replace" else value

    @field_validator("log_level")
    @classmethod
    def _validate_log_level(cls, value: str) -> str:
        upper = value.upper()
        if upper not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError(f"invalid LOG_LEVEL: {value!r}")
        return upper

    @field_validator("github_repository")
    @classmethod
    def _validate_repository(cls, value: str) -> str:
        value = value.strip()
        if value and not _REPOSITORY_RE.fullmatch(value):
            raise ValueError("GITHUB_REPOSITORY must look like 'owner/name'")
        return value

    @field_validator("database_url")
    @classmethod
    def _validate_database_url(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("DATABASE_URL must not be empty")
        return value.strip()

    @model_validator(mode="after")
    def _validate_cross_field(self) -> Self:
        if self.llm_provider is LLMProviderType.OPENAI_COMPATIBLE and not self.llm_api_base_url:
            raise ValueError("LLM_API_BASE_URL is required when LLM_PROVIDER=openai_compatible")
        if self.github_auth_mode == "app" and (
            self.pr_enabled or self.app_env is AppEnv.PRODUCTION
        ):
            app_missing = [
                name
                for name, ok in (
                    ("GITHUB_APP_ID", bool(self.github_app_id)),
                    ("GITHUB_APP_INSTALLATION_ID", self.github_app_installation_id is not None),
                    (
                        "GITHUB_APP_PRIVATE_KEY or GITHUB_APP_PRIVATE_KEY_PATH",
                        bool(self.github_app_private_key or self.github_app_private_key_path),
                    ),
                )
                if not ok
            ]
            if app_missing:
                raise ValueError("GITHUB_AUTH_MODE=app requires: " + ", ".join(app_missing))
        if self.pr_enabled and not self.github_repository:
            raise ValueError("PR_ENABLED=true requires GITHUB_REPOSITORY")
        if self.app_env is AppEnv.PRODUCTION:
            secrets = [
                ("ADMIN_API_KEY", self.admin_api_key),
                ("GITHUB_WEBHOOK_SECRET", self.github_webhook_secret),
            ]
            if self.github_auth_mode == "token":
                secrets.append(("GITHUB_TOKEN", self.github_token))
            missing = [
                name for name, value in secrets if value is None or not value.get_secret_value()
            ]
            if not self.github_repository:
                missing.append("GITHUB_REPOSITORY")
            if not self.llm_model:
                missing.append("LLM_MODEL")
            if missing:
                raise ValueError("missing required settings for production: " + ", ".join(missing))
        return self

    # ----------------------------------------------------------------- helpers
    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    def secret_values(self) -> list[str]:
        """Concrete secret values, registered with the log redactor at startup."""
        secrets = (
            self.admin_api_key,
            self.llm_api_key,
            self.github_token,
            self.github_webhook_secret,
            self.github_app_private_key,
        )
        return [s.get_secret_value() for s in secrets if s is not None and s.get_secret_value()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
