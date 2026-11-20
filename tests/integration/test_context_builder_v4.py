"""FAZ 8C-2D-1 P1-5: context builder v4 (condensed views) on the development cases, offline.

No LLM, no test run. Reference fixes are only read by the evaluation (``case_oracle``), never by
the builder."""

from __future__ import annotations

import ast
import tempfile
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from app.agents.analysis_agent import AnalysisAgent
from app.agents.prompts import load_prompts
from app.benchmark.context_snapshot import build_case_context
from app.benchmark.dataset import BenchmarkCase, load_benchmark
from app.domain.analysis import Classification, RepositoryContext
from app.llm.mock_provider import MockLLMProvider
from app.services.context_builder import ContextBudget, ContextBuilder, shown_line_ranges
from app.services.context_builder_v3 import CONDENSED_MARKER
from app.services.prompt_budget import PromptBudget, fit_analysis_context
from app.services.token_counter import BpeTokenizer, TokenizerLoadError, resolve_ollama_gguf

ROOT = Path(__file__).resolve().parents[2]
BUDGET = 3500
DEV = [
    *load_benchmark(ROOT / "benchmark" / "validation-v1").cases,
    *load_benchmark(ROOT / "benchmark" / "v1").cases,
]


@cache
def _built(case_id: str, version: str) -> tuple[Classification, RepositoryContext]:
    case = next(c for c in DEV if c.case_id == case_id)
    builder = ContextBuilder(ContextBudget(max_tokens=BUDGET), version=version)  # type: ignore[arg-type]
    with tempfile.TemporaryDirectory() as work:
        classification, context, _requested = build_case_context(case, builder, Path(work))
    return classification, context


def _shown(context: RepositoryContext) -> set[tuple[str, int]]:
    return {(p, n) for p, ranges in shown_line_ranges(context).items() for a, b in ranges
            for n in range(a, b + 1)}  # fmt: skip


def _non_code_lines(text: str) -> set[int]:
    """Blank lines, comment-only lines and docstring lines of a Python file."""
    lines = text.splitlines()
    out = {
        i for i, line in enumerate(lines, 1) if not line.strip() or line.lstrip().startswith("#")
    }
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return out
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list) and body and isinstance(body[0], ast.Expr):
            value = body[0].value
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                out.update(range(body[0].lineno, (body[0].end_lineno or body[0].lineno) + 1))
    return out


def _case_text(case: BenchmarkCase, path: str) -> str:
    return case.repo_files[path]


@pytest.mark.parametrize("case", DEV, ids=lambda c: c.case_id)
def test_v4_never_shows_less_code_than_v3_and_keeps_the_budget(case: BenchmarkCase) -> None:
    _cls3, v3 = _built(case.case_id, "v3")
    _cls4, v4 = _built(case.case_id, "v4")
    assert v4.builder_version == "v4"
    assert v4.budget_tokens_used is not None
    assert v4.budget_tokens_used <= BUDGET
    lost = _shown(v3) - _shown(v4)
    for path, line in lost:  # only docstring / comment / blank lines may go
        assert line in _non_code_lines(_case_text(case, path)), (path, line)
    # critical lines: traceback (V3-TB) and failing-test (V3-TEST) snippets are kept
    critical = {(s.path, n) for s in v3.snippets if "V3-TB" in s.reason or "V3-TEST" in s.reason
                for n in range(s.start_line, s.end_line + 1)}  # fmt: skip
    assert critical <= _shown(v4)


@pytest.mark.parametrize("case", DEV, ids=lambda c: c.case_id)
def test_condensed_views_are_marked_and_recorded(case: BenchmarkCase) -> None:
    _cls, v4 = _built(case.case_id, "v4")
    condensed = [d for d in v4.dropped if d.reason.startswith("condensed view")]
    for snippet in v4.snippets:
        markers = [ln for ln in snippet.content.splitlines() if "[condensed view: lines" in ln]
        if not markers:
            continue
        assert snippet.truncated  # never presented as complete source
        for marker in markers:
            start, end = (int(x) for x in marker.split("lines ")[1].split(" ")[0].split("-"))
            assert marker == CONDENSED_MARKER.format(start=start, end=end)
            assert any(d.path == snippet.path and d.start_line == start and d.end_line == end
                       for d in condensed)  # fmt: skip


def test_v4_shows_the_cache_check_v3_dropped_in_boltons() -> None:
    _cls3, v3 = _built("boltons-research-shared-subtrees", "v3")
    _cls4, v4 = _built("boltons-research-shared-subtrees", "v4")
    line = ("boltons/iterutils.py", 1198)  # `elif id_value in registry:` inside remap()
    assert line not in _shown(v3)
    assert line in _shown(v4)


def test_v4_is_identical_to_v3_where_nothing_was_reduced() -> None:
    changed = []
    for case in DEV:
        _a, v3 = _built(case.case_id, "v3")
        _b, v4 = _built(case.case_id, "v4")
        if [s.model_dump() for s in v3.snippets] != [s.model_dump() for s in v4.snippets]:
            changed.append(case.case_id)
    assert changed == ["boltons-research-shared-subtrees"]


def _tokenizer() -> BpeTokenizer:
    try:
        return BpeTokenizer.from_gguf(
            resolve_ollama_gguf(
                "qwen2.5:3b-instruct-q4_K_M",
                expected_digest="357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b",
            )
        )
    except (TokenizerLoadError, OSError) as exc:
        pytest.skip(f"local Qwen2.5 tokenizer not available: {exc}")


def test_full_analysis_prompt_stays_within_6144_tokens_with_v4() -> None:
    tokenizer = _tokenizer()
    budget = PromptBudget(tokenizer, num_ctx=8192, reserve_output=2048)
    agent = AnalysisAgent(MockLLMProvider(["{}"]), load_prompts("analysis-v2"))
    for case in load_benchmark(ROOT / "benchmark" / "validation-v1").cases:
        classification, context = _built(case.case_id, "v4")

        def render(ctx: RepositoryContext, c: Classification = classification) -> list[Any]:
            return agent.messages(agent.render(c, ctx))

        _fitted, fit = fit_analysis_context(classification, context, budget, render)
        assert fit.ok, case.case_id
        assert fit.tokens_final <= 6144, case.case_id
        assert fit.critical_kept, case.case_id
