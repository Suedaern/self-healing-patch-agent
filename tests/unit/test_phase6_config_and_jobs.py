from __future__ import annotations

import asyncio
from collections.abc import Awaitable

import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import AppEnv, Settings
from app.services.repair_pipeline import make_job_handler
from app.workers.queue import RepairJob


def _settings(**kwargs: object) -> Settings:
    return Settings(_env_file=None, **kwargs)  # type: ignore[arg-type]


def test_pull_requests_are_off_by_default() -> None:
    s = _settings()
    assert s.pr_enabled is False
    assert s.pr_draft is True
    assert s.pr_draft_fallback == "ready"
    assert s.github_auth_mode == "token"
    assert s.max_run_retries == 3


def test_pr_enabled_requires_repository() -> None:
    with pytest.raises(ValidationError, match="GITHUB_REPOSITORY"):
        _settings(pr_enabled=True)
    assert _settings(pr_enabled=True, github_repository="octo/demo").pr_enabled


def test_app_mode_requires_app_credentials() -> None:
    with pytest.raises(ValidationError, match="GITHUB_APP_ID"):
        _settings(pr_enabled=True, github_repository="octo/demo", github_auth_mode="app")
    ok = _settings(
        pr_enabled=True,
        github_repository="octo/demo",
        github_auth_mode="app",
        github_app_id="123",
        github_app_installation_id=9,
        github_app_private_key=SecretStr("-----BEGIN PRIVATE KEY-----x"),
    )
    assert "-----BEGIN PRIVATE KEY-----x" in ok.secret_values()  # registered for redaction


def test_production_app_mode_does_not_need_a_pat() -> None:
    s = _settings(
        app_env=AppEnv.PRODUCTION,
        admin_api_key=SecretStr("admin-key-123"),
        github_webhook_secret=SecretStr("hook-secret-123"),
        github_repository="octo/demo",
        llm_model="m",
        github_auth_mode="app",
        github_app_id="1",
        github_app_installation_id=2,
        github_app_private_key_path="/run/secrets/app.pem",
    )
    assert s.github_token is None
    with pytest.raises(ValidationError, match="GITHUB_TOKEN"):
        _settings(
            app_env=AppEnv.PRODUCTION,
            admin_api_key=SecretStr("admin-key-123"),
            github_webhook_secret=SecretStr("hook-secret-123"),
            github_repository="octo/demo",
            llm_model="m",
        )


@pytest.mark.parametrize("value", ["abc", "1" * 21])
def test_app_id_must_be_numeric(value: str) -> None:
    with pytest.raises(ValidationError):
        _settings(github_app_id=value)


class _Pipeline:
    def __init__(self) -> None:
        self.ran: list[str] = []

    def run(self, run_id: str) -> None:
        self.ran.append(run_id)


def _drive(awaitable: Awaitable[None]) -> None:
    async def main() -> None:
        await awaitable

    asyncio.run(main())


def test_job_handler_dispatches_by_kind() -> None:
    pipeline = _Pipeline()
    published: list[str] = []
    handler = make_job_handler(pipeline, published.append)  # type: ignore[arg-type]
    _drive(handler(RepairJob("r1")))
    _drive(handler(RepairJob("r2", kind="pull_request")))
    assert pipeline.ran == ["r1"]
    assert published == ["r2"]


def test_pull_request_job_without_stage_or_with_error_does_not_raise() -> None:
    pipeline = _Pipeline()
    _drive(make_job_handler(pipeline)(RepairJob("r", kind="pull_request")))  # type: ignore[arg-type]

    def broken(_run_id: str) -> None:
        raise RuntimeError("boom")

    _drive(make_job_handler(pipeline, broken)(RepairJob("r", kind="pull_request")))  # type: ignore[arg-type]
    assert pipeline.ran == []
