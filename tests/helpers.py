"""Builders shared by GitHub / webhook / pipeline tests (no network, no real GitHub)."""

from __future__ import annotations

import io
import json
import zipfile
from typing import Any

from app.core.security import compute_github_signature

REPO = "octo/demo"
API = "https://api.github.com"
SHA = "a" * 40
WEBHOOK_SECRET = "webhook-test-secret"
TOKEN = "ghp_" + "T" * 36


def make_zip(entries: dict[str, bytes | str], *, compression: int = zipfile.ZIP_DEFLATED) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=compression) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def make_zip_infos(entries: list[tuple[zipfile.ZipInfo, bytes]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for info, content in entries:
            archive.writestr(info, content)
    return buffer.getvalue()


def github_log_zip(
    job: str = "test", step_failed: str = "E   AssertionError: assert 1 == 2\n"
) -> bytes:
    return make_zip(
        {
            f"0_{job}.txt": "2026-01-01T00:00:00.0000000Z Run pytest\n" + step_failed,
            f"{job}/1_Set up job.txt": "setting up\n",
            f"{job}/3_Run pytest.txt": step_failed,
        }
    )


def workflow_run_json(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": 42,
        "name": "CI",
        "head_branch": "main",
        "head_sha": SHA,
        "run_attempt": 1,
        "status": "completed",
        "conclusion": "failure",
        "event": "push",
        "html_url": f"https://github.com/{REPO}/actions/runs/42",
    }
    data.update(overrides)
    return data


def jobs_json(job: str = "test", conclusion: str = "failure") -> dict[str, Any]:
    return {
        "total_count": 1,
        "jobs": [
            {
                "id": 7,
                "name": job,
                "status": "completed",
                "conclusion": conclusion,
                "steps": [
                    {"number": 1, "name": "Set up job", "conclusion": "success"},
                    {"number": 3, "name": "Run pytest", "conclusion": conclusion},
                ],
            }
        ],
    }


def webhook_payload(
    *, action: str = "completed", repository: str = REPO, **run_overrides: Any
) -> dict[str, Any]:
    return {
        "action": action,
        "workflow_run": workflow_run_json(**run_overrides),
        "repository": {"full_name": repository},
        "sender": {"login": "octocat"},
    }


def signed_headers(
    body: bytes,
    *,
    event: str = "workflow_run",
    delivery: str = "11111111-2222-3333-4444-555555555555",
    secret: str = WEBHOOK_SECRET,
) -> dict[str, str]:
    return {
        "Content-Type": "application/json",
        "X-GitHub-Event": event,
        "X-GitHub-Delivery": delivery,
        "X-Hub-Signature-256": compute_github_signature(secret, body),
    }


def to_body(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload).encode("utf-8")
