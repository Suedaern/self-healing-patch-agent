from __future__ import annotations

import itertools
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import SecretStr

from app.core.config import AppEnv, Settings
from app.core.security import clear_registered_secrets
from app.domain.models import NewRun
from app.infrastructure.database.engine import Database
from app.services.run_service import RunService


class FakeClock:
    """Deterministic clock; each call advances by ``step``."""

    def __init__(self, start: datetime | None = None, step: timedelta = timedelta(seconds=1)):
        self.current = start or datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
        self.step = step

    def __call__(self) -> datetime:
        value = self.current
        self.current += self.step
        return value


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    # Never pick up a developer's real .env or exported secrets during tests.
    monkeypatch.chdir(tmp_path)
    for var in (
        "APP_ENV",
        "ADMIN_API_KEY",
        "GITHUB_TOKEN",
        "GITHUB_WEBHOOK_SECRET",
        "GITHUB_REPOSITORY",
        "LLM_API_KEY",
        "LLM_PROVIDER",
        "LLM_MODEL",
        "DATABASE_URL",
    ):
        monkeypatch.delenv(var, raising=False)
    yield
    clear_registered_secrets()


@pytest.fixture
def database_url(tmp_path: Path) -> str:
    return f"sqlite:///{(tmp_path / 'data' / 'test.db').as_posix()}"


@pytest.fixture
def settings(database_url: str, tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        app_env=AppEnv.TEST,
        database_url=database_url,
        admin_api_key=SecretStr("test-admin-key-123"),
        log_level="DEBUG",
        artifacts_dir=str(tmp_path / "artifacts"),
        workspaces_dir=str(tmp_path / "workspaces"),
        # Safety net: a test that reaches the clone step without configuring a local source
        # fails immediately instead of contacting github.com.
        git_clone_url=str(tmp_path / "no-clone-source-configured"),
        # The default suite never needs Docker; tests inject a fake runner when required.
        test_runner="none",
    )


@pytest.fixture
def database(database_url: str) -> Iterator[Database]:
    db = Database(database_url)
    db.create_schema()
    yield db
    db.dispose()


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def run_service(database: Database, clock: FakeClock) -> RunService:
    counter = itertools.count(1)
    return RunService(database, clock=clock, id_factory=lambda: f"id{next(counter):030d}")


@pytest.fixture
def make_new_run() -> Callable[..., NewRun]:
    counter = itertools.count(1000)

    def _make(**overrides: object) -> NewRun:
        data: dict[str, object] = {
            "repository": "octo/demo",
            "workflow_run_id": next(counter),
            "workflow_name": "CI",
            "head_branch": "main",
            "head_sha": "a" * 40,
            "max_attempts": 3,
        }
        data.update(overrides)
        return NewRun.model_validate(data)

    return _make
