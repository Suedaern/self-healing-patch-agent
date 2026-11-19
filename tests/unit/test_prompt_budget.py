"""prompt-budget-v1 (FAZ 8C-1C): exact full-prompt budget, deterministic reduction, fail closed.

A character estimate stands in for the exact tokenizer (the real Qwen2 tokenizer is tested in
``test_token_counter.py`` and used by the recorded development evaluation).
"""

from __future__ import annotations

from dataclasses import replace
from string import Template

import pytest

from app.agents.analysis_agent import AnalysisAgent
from app.agents.output_models import ValidatedAnalysis, parse_model_output
from app.agents.patch_agent import PatchGenerationAgent, PatchInput
from app.agents.prompts import load_prompts
from app.agents.structured import call_structured
from app.domain.analysis import (
    Classification,
    ContextSnippet,
    ErrorFinding,
    RepositoryContext,
    StackFrame,
)
from app.domain.enums import ErrorType, PatchFormat
from app.llm.base import ChatMessage
from app.llm.mock_provider import MockLLMProvider
from app.services.patching.validator import PatchPolicy
from app.services.prompt_budget import (
    PromptBudget,
    PromptBudgetExceededError,
    critical_locations,
    fit_analysis_context,
)
from app.services.token_counter import CharEstimate, chat_messages_text
from tests.helpers import analysis_json

E = ErrorType
COUNTER = CharEstimate(4.0)


def _budget(num_ctx: int, reserve: int = 0) -> PromptBudget:
    return PromptBudget(COUNTER, num_ctx=num_ctx, reserve_output=reserve)


def _classification() -> Classification:
    frame = StackFrame(raw_path="src/calc.py", repo_path="src/calc.py", line=6, function="add")
    finding = ErrorFinding(
        category=E.NAME_ERROR,
        exception_type="NameError",
        message="name 'c' is not defined",
        file="tests/test_calc.py",
        line=4,
        frames=[frame],
    )
    return Classification(
        category=E.NAME_ERROR,
        primary=finding,
        findings=[finding],
        reason="test",
        log_excerpt="E   NameError: name 'c' is not defined\nsrc/calc.py:6: NameError",
    )


def _snippet(path: str, start: int, end: int, size: int = 400) -> ContextSnippet:
    return ContextSnippet(
        path=path, start_line=start, end_line=end, content="x" * size, reason="test"
    )


def _context(*snippets: ContextSnippet) -> RepositoryContext:
    chars = sum(len(s.content) for s in snippets)
    return RepositoryContext(
        snippets=list(snippets),
        omitted=[],
        total_chars=chars,
        estimated_tokens=chars // 4,
        budget_tokens=3500,
    )


# ------------------------------------------------------------------ template and budget
def test_chat_template_covers_every_turn_and_the_generation_prompt() -> None:
    text = chat_messages_text([("system", "S"), ("user", "U"), ("assistant", "A"), ("user", "R")])
    assert text == (
        "<|im_start|>system\nS<|im_end|>\n<|im_start|>user\nU<|im_end|>\n"
        "<|im_start|>assistant\nA<|im_end|>\n<|im_start|>user\nR<|im_end|>\n"
        "<|im_start|>assistant\n"
    )
    assert "You are Qwen" in chat_messages_text([("user", "U")])  # model default system


def test_budget_limit_and_validation() -> None:
    budget = PromptBudget(COUNTER)
    assert budget.limit == 8192 - 2048 == 6144
    assert budget.describe()["counter"] == "estimate-chars/4"
    with pytest.raises(ValueError, match="num_ctx"):
        PromptBudget(COUNTER, num_ctx=1000, reserve_output=1000)


def test_critical_locations_come_from_findings_and_frames() -> None:
    assert critical_locations(_classification()) == [("tests/test_calc.py", 4), ("src/calc.py", 6)]


# ------------------------------------------------------------------ analysis context fitting
def test_low_priority_snippets_are_removed_from_the_end_critical_ones_kept() -> None:
    context = _context(
        _snippet("src/calc.py", 1, 10),  # contains the frame line 6: critical
        _snippet("src/util.py", 1, 20),
        _snippet("src/more.py", 1, 20),
    )

    def render(ctx: RepositoryContext) -> list[ChatMessage]:
        return [ChatMessage(role="user", content="".join(s.content for s in ctx.snippets))]

    small = _budget(num_ctx=150)
    reduced, fit = fit_analysis_context(_classification(), context, small, render)
    assert fit.ok
    assert fit.reduced
    assert fit.removed == ["src/more.py:1-20", "src/util.py:1-20"]
    assert [s.path for s in reduced.snippets] == ["src/calc.py"]
    assert fit.critical_locations == ["src/calc.py:6"]
    assert fit.tokens_final <= small.limit < fit.tokens_initial
    assert reduced.total_chars == 400

    tiny = _budget(num_ctx=50)
    _ctx, failed = fit_analysis_context(_classification(), context, tiny, render)
    assert not failed.ok
    assert "critical error context" in (failed.reason or "")
    assert isinstance(failed.error(), PromptBudgetExceededError)


def test_fitting_prompt_is_untouched() -> None:
    context = _context(_snippet("src/calc.py", 1, 10, 40))
    same, fit = fit_analysis_context(
        _classification(),
        context,
        _budget(num_ctx=10_000),
        lambda c: [ChatMessage(role="user", content="u")],
    )
    assert same is context
    assert fit.ok
    assert not fit.reduced
    assert fit.removed == []


def test_3500_token_context_budget_alone_does_not_make_the_prompt_safe() -> None:
    """A context within its own 3500-token budget can still overflow num_ctx - output once the
    system message, schema, task text and a long log excerpt are added."""
    context = _context(*(_snippet(f"src/m{i}.py", 1, 50, 1300) for i in range(10)))
    assert context.total_chars // 4 <= 3500
    long_log = "E   AssertionError: " + "y" * 6000
    classification = _classification().model_copy(update={"log_excerpt": long_log})
    agent = AnalysisAgent(MockLLMProvider([]), load_prompts("analysis-v1"))
    prompt = agent.render(classification, context)
    budget = PromptBudget(COUNTER)  # 8192 / 2048
    assert budget.count(agent.messages(prompt)) > budget.limit
    reduced, fit = fit_analysis_context(
        classification, context, budget, lambda c: agent.messages(agent.render(classification, c))
    )
    assert fit.ok
    assert fit.reduced
    assert budget.count(agent.messages(agent.render(classification, reduced))) <= budget.limit


# ------------------------------------------------------------------ agents
def test_analysis_agent_refuses_without_calling_the_model() -> None:
    provider = MockLLMProvider([analysis_json()])
    agent = AnalysisAgent(provider, load_prompts("analysis-v1"), budget=_budget(num_ctx=100))
    outcome = agent.analyze(_classification(), _context(_snippet("src/calc.py", 1, 10)))
    assert provider.requests == []
    assert isinstance(outcome.provider_error, PromptBudgetExceededError)
    assert outcome.prompt_fit is not None
    assert outcome.prompt_fit["ok"] is False


def test_analysis_agent_reduces_then_calls_once_within_the_limit() -> None:
    provider = MockLLMProvider([analysis_json()])
    budget = PromptBudget(COUNTER, num_ctx=3000, reserve_output=200)
    context = _context(
        _snippet("src/calc.py", 1, 10),
        *(_snippet(f"src/x{i}.py", 1, 30, 2000) for i in range(4)),
    )
    agent = AnalysisAgent(provider, load_prompts("analysis-v1"), budget=budget)
    outcome = agent.analyze(_classification(), context)
    assert outcome.analysis is not None
    assert len(provider.requests) == 1
    assert outcome.prompt_fit is not None
    assert outcome.prompt_fit["reduced"] is True
    assert outcome.prompt_tokens
    assert outcome.prompt_tokens[0] <= budget.limit
    assert budget.count(provider.requests[0].messages) <= budget.limit
    assert outcome.context is not None
    assert len(outcome.context.snippets) < len(context.snippets)


def test_json_repair_turn_shortens_the_echo_or_is_refused() -> None:
    first = [ChatMessage(role="system", content="s" * 400), ChatMessage(role="user", content="u")]
    long_bad = "{" + "z" * 3000  # invalid JSON, echoed back in the repair turn
    provider = MockLLMProvider([long_bad, analysis_json()])
    budget = _budget(num_ctx=260)
    outcome = call_structured(
        provider,
        first,
        schema={},
        parse=lambda text: parse_model_output(text),
        repair_template=Template("bad: $error"),
        repair_attempts=1,
        budget=budget,
    )
    assert outcome.value is not None
    assert len(provider.requests) == 2
    assert all(budget.count(r.messages) <= budget.limit for r in provider.requests)
    assert len(provider.requests[1].messages[2].content) < len(long_bad)

    refused = MockLLMProvider([long_bad])
    result = call_structured(
        refused,
        first,
        schema={},
        parse=lambda text: parse_model_output(text),
        repair_template=Template("bad: " + "r" * 2000 + " $error"),
        repair_attempts=1,
        budget=budget,
    )
    assert len(refused.requests) == 1  # the repair turn did not fit even without echo
    assert isinstance(result.provider_error, PromptBudgetExceededError)
    assert "json repair request" in result.provider_error.message


def _patch_agent(budget: PromptBudget | None) -> PatchGenerationAgent:
    return PatchGenerationAgent(
        MockLLMProvider([]),
        load_prompts("patch-v2"),
        patch_format=PatchFormat.BLOCK_REPLACEMENT,
        policy=PatchPolicy(),
        budget=budget,
    )


def _validated() -> ValidatedAnalysis:
    return ValidatedAnalysis(
        result=parse_model_output(analysis_json()),
        classifier_category=E.NAME_ERROR,
        final_category=E.NAME_ERROR,
    )


def _big_file() -> str:
    return "".join(f"def f{i}():\n    return {i}  # {'p' * 60}\n\n" for i in range(600))


def test_patch_view_shrinks_until_it_fits_and_keeps_the_critical_line() -> None:
    text = _big_file()
    inp = PatchInput(
        analysis=_validated(),
        files={"src/calc.py": text},
        focus={"src/calc.py": [(10, 12), (900, 905), (1500, 1510)]},
        base_commit="0" * 40,
        critical=[("src/calc.py", 11)],
    )
    plain = _patch_agent(None)
    full = PromptBudget(COUNTER).count(plain._messages(plain.render(inp)[0]))
    budget = PromptBudget(COUNTER, num_ctx=full - 300, reserve_output=0)
    agent = _patch_agent(budget)
    prompt, shown, ranges, fit = agent._fit(inp, budget)
    assert fit.ok
    assert fit.reduced
    assert shown == ["src/calc.py"]
    assert any(a <= 11 <= b for a, b in ranges["src/calc.py"])
    assert budget.count(agent._messages(prompt)) <= budget.limit


def test_patch_prompt_refused_when_the_critical_line_cannot_stay_visible() -> None:
    text = _big_file()
    inp = PatchInput(
        analysis=_validated(),
        files={"src/calc.py": text},
        focus={"src/calc.py": [(10, 12)]},
        base_commit="0" * 40,
        critical=[("src/calc.py", 1505)],  # a stack-frame line outside the focus ranges
    )
    plain = _patch_agent(None)
    empty = replace(inp, files={})
    base = PromptBudget(COUNTER).count(plain._messages(plain.render(empty)[0]))
    provider = MockLLMProvider([])
    agent = PatchGenerationAgent(
        provider,
        load_prompts("patch-v2"),
        patch_format=PatchFormat.BLOCK_REPLACEMENT,
        policy=PatchPolicy(),
        budget=PromptBudget(COUNTER, num_ctx=base + 20, reserve_output=0),
    )
    outcome = agent.generate(inp)
    assert provider.requests == []
    assert isinstance(outcome.provider_error, PromptBudgetExceededError)
    assert outcome.prompt_fit is not None
    assert outcome.prompt_fit["ok"] is False


def test_without_budget_the_patch_agent_is_unchanged() -> None:
    inp = PatchInput(
        analysis=_validated(),
        files={"src/calc.py": "def add(a, b):\n    return a + c\n"},
        focus={},
        base_commit="0" * 40,
    )
    agent = _patch_agent(None)
    prompt, shown = agent.render(inp)
    view_prompt, view_shown, ranges = agent.render_view(inp, 30_000)
    assert (prompt, shown) == (view_prompt, view_shown)
    assert ranges == {"src/calc.py": [(1, 2)]}


def test_critical_frame_line_outside_the_focus_is_added_to_the_view() -> None:
    inp = PatchInput(
        analysis=_validated(),
        files={"src/calc.py": _big_file()},
        focus={"src/calc.py": [(10, 12)]},
        base_commit="0" * 40,
        critical=[("src/calc.py", 1505)],
    )
    budget = PromptBudget(COUNTER, num_ctx=100_000, reserve_output=0)
    agent = _patch_agent(budget)
    _prompt, _shown, ranges, fit = agent._fit(inp, budget)
    assert fit.ok
    assert any(a <= 1505 <= b for a, b in ranges["src/calc.py"])
