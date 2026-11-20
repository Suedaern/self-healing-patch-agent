"""FAZ 8C-2D-1 P0-1 end to end: the patch stage with a model that copies ``old_block`` verbatim
from the prompt (fake LLM; real git workspace; no Docker, no real model)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app.domain.enums import PatchFormat, PatchOutcome
from app.infrastructure.database.engine import Database
from app.llm.base import LLMRequest
from app.llm.mock_provider import MockLLMProvider
from app.services.patch_service import PatchSettings, PatchStage
from app.services.patching.marker_escape import ZWSP
from app.services.run_service import RunService
from tests.gitutil import make_git_repo, requires_git
from tests.integration.test_patch_stage import Env

pytestmark = requires_git

MODULE = (
    "def research(root, query):\n"
    '    """Find all integers.\n'
    "\n"
    "    >>> research({'a': 1}, lambda p, k, v: True)\n"
    "    [(('a',), 1)]\n"
    '    """\n'
    "    ret = []\n"
    "    return ret\n"
    "\n"
    'LABEL = "a' + ZWSP + 'b"\n'
)
FILES: dict[str, str | bytes] = {
    "pkg/__init__.py": "",
    "pkg/m.py": MODULE,
    "tests/test_m.py": (
        "from pkg.m import research\n\n\ndef test_r():\n    assert research({}, 0)\n"
    ),
}
BLOCK = re.compile(
    r'<<<BEGIN_UNTRUSTED_FILE id=\w+ path="pkg/m.py"[^\n]*>>>\n(.*?)\n<<<END_UNTRUSTED_FILE', re.S
)


def _copying_model(request: LLMRequest) -> str:
    """A model that copies the doctest + body from the shown file exactly as displayed."""
    user = request.messages[-1].content
    shown = BLOCK.search(user)
    assert shown is not None
    body = shown.group(1)
    start = body.index("    >>")
    old = body[start : body.index("    return ret")]
    new = old.replace("ret = []", "ret = [None]")
    return json.dumps(
        {
            "patch_format": "block_replacement",
            "target_files": ["pkg/m.py"],
            "rationale": "Return a non-empty result.",
            "related_error_category": "PYTEST_ASSERTION_FAILURE",
            "changes": [{"path": "pkg/m.py", "old_block": old, "new_block": new}],
        }
    )


@pytest.fixture
def env(tmp_path: Path, run_service: RunService, database: Database) -> Env:
    environment = Env(tmp_path, run_service, database)
    environment.source, environment.sha = make_git_repo(tmp_path / "doctest-source", FILES)
    return environment


def _stage(env: Env, escape: str) -> PatchStage:
    return PatchStage(
        run_service=env.runs,
        database=env.db,
        artifacts=env.artifacts,
        workspace_provider=lambda run: env.manager.prepare(
            run.id, run.head_sha or "", run.repository
        ),
        provider_factory=lambda: MockLLMProvider(_copying_model),
        settings=PatchSettings(
            patch_format=PatchFormat.BLOCK_REPLACEMENT, experiment_id="exp", marker_escape=escape
        ),
    )


def test_zwsp_v1_reproduces_the_pilot_rejection(env: Env) -> None:
    handoff = env.handoff(
        affected=["pkg/m.py"], context_files=["pkg/m.py"], finding_file="pkg/m.py"
    )
    _stage(env, "zwsp-v1")(handoff)
    [record] = env.records()
    assert record.outcome is PatchOutcome.REJECTED
    assert record.rejection_code == "block_not_found"


def test_reversible_v2_applies_at_the_right_place_and_keeps_real_characters(env: Env) -> None:
    handoff = env.handoff(
        affected=["pkg/m.py"], context_files=["pkg/m.py"], finding_file="pkg/m.py"
    )
    _stage(env, "reversible-v2")(handoff)
    [record] = env.records()
    assert record.outcome is PatchOutcome.APPLIED
    assert (record.schema_valid, record.security_valid, record.applied) == (True, True, True)
    workspace = env.workspace(handoff.run.id)
    text = workspace.read_bytes("pkg/m.py").decode("utf-8")
    assert text == MODULE.replace("ret = []", "ret = [None]")  # only the intended line changed
    assert ">>> research" in text  # the doctest prompt is restored, not corrupted
    assert 'LABEL = "a' + ZWSP + 'b"' in text  # a genuine U+200B elsewhere stays
    assert text.count(ZWSP) == 1
    assert record.proposal is not None
    proposal = record.proposal if isinstance(record.proposal, dict) else json.loads(record.proposal)
    assert proposal["marker_escape"] == [
        {"path": "pkg/m.py", "change": 1, "old_block": "position", "new_block": "decoded",
         "separators_removed": 2}
    ]  # fmt: skip
