"""Builders shared by GitHub / webhook / pipeline tests (no network, no real GitHub)."""

from __future__ import annotations

import io
import json
import zipfile
from collections.abc import Mapping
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


# ------------------------------------------------------------------ phase 3 helpers
CALC_SOURCE = """import math
from typing import Any


def add(a, b):
    return a + c


def sub(a, b):
    return a + b


def area(r: float) -> float:
    return math.pi * r * r
"""

CALC_TEST = """from src.calc import add, sub


def test_add():
    assert add(1, 2) == 3


def test_sub():
    assert sub(5, 3) == 2
"""


def make_repo(root: Any, files: Mapping[str, str | bytes]) -> Any:
    """Create a small repository tree under ``root`` (a ``pathlib.Path``)."""
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8", newline="\n")
    return root


def calc_repo(root: Any) -> Any:
    return make_repo(
        root,
        {
            "src/__init__.py": "",
            "src/calc.py": CALC_SOURCE,
            "tests/test_calc.py": CALC_TEST,
            "requirements.txt": "pytest==8.3.0\n",
            ".env": f"GITHUB_TOKEN={TOKEN}\n",
        },
    )


def analysis_json(**overrides: Any) -> str:
    data: dict[str, Any] = {
        "error_category": "NAME_ERROR",
        "root_cause": "add() references undefined name 'c' instead of parameter 'b'.",
        "explanation": "The NameError is raised in src/calc.py line 6 while running test_add.",
        "affected_files": ["src/calc.py"],
        "evidence": ["E       NameError: name 'c' is not defined", "src/calc.py:2: NameError"],
        "proposed_fix": "In add(), return a + b instead of a + c.",
        "confidence": 0.9,
        "is_supported": True,
        "requires_human_review": False,
        "limitations": [],
    }
    data.update(overrides)
    return json.dumps(data)
