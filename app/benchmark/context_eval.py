"""LLM-free evaluation of context builders against reference fixes (FAZ 8C-1B).

For every case the context is built exactly as the pipeline would (CI log -> classifier ->
context builder over a copy of ``repo/`` only). Only *afterwards* is the reference fix read,
as an evaluation oracle: the lines it changes ("touched lines"), the definitions that contain
them ("relevant symbols") and the files it changes. The oracle is never passed to a builder.

Metrics per case and builder version:

1. reference files present in the context (share)
2. touched lines covered (share)
3. at least one touched line covered
4. all touched lines covered
5. relevant symbols completely covered (share, and all)
6. context composition: lines of relevant symbols / test files / other ("unnecessary")
7. budget: packed tokens, chars/4 estimate, exact tokens (if a tokenizer is given), silent
   truncations (v1/v2) and recorded dropped ranges (v3)
8. wrong selections: production files that are not reference files; reference file present
   but none of its relevant symbols
9. build latency (median of ``repeats`` builds)
10. patch stage: the file view the patch agent would render (``PatchGenerationAgent``) with
    the real 30 000-character limit, under two orderings of editable files: A1 (reference
    files first, i.e. the analysis named them) and A0 (the analysis named no file).
"""

from __future__ import annotations

import difflib
import hashlib
import re
import statistics
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from app.agents.analysis_agent import AnalysisAgent
from app.agents.patch_agent import PatchGenerationAgent, PatchInput
from app.agents.prompts import load_prompts
from app.benchmark.context_snapshot import build_case_context
from app.benchmark.dataset import BenchmarkCase
from app.domain.analysis import Classification, RepositoryContext
from app.domain.enums import ErrorType, PatchFormat
from app.infrastructure.source.providers import LocalRepositorySource
from app.llm.base import LLMProvider
from app.services.context_builder import (
    ContextBudget,
    ContextBuilder,
    ContextBuilderVersion,
    shown_line_ranges,
)
from app.services.patching.validator import PatchPolicy, PatchValidator, is_test_path
from app.services.python_index import index_module, parse_python
from app.services.token_counter import TokenCounter, chat_prompt_text

EVAL_FORMAT = 1
PATCH_CONTEXT_CHARS = 30_000
_FILE_LABEL = re.compile(
    r'<<<BEGIN_UNTRUSTED_FILE id=\w+ path="([^"]+)" '
    r"(?:lines=1-(\d+) complete=true|excerpt=([\d,\-]+) complete=false)>>>"
)


# ------------------------------------------------------------------ oracle (evaluation only)
def touched_lines(old: Sequence[str], new: Sequence[str]) -> list[int]:
    """1-based lines of the buggy file changed by the fix; insertions mark both neighbours.
    Same definition as the FAZ 8C-0 audit (``rca_extract.py``)."""
    out: set[int] = set()
    matcher = difflib.SequenceMatcher(None, list(old), list(new), autojunk=False)
    for tag, i1, i2, _j1, _j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        if i1 == i2:
            out.update(x for x in (i1, i1 + 1) if 1 <= x <= len(old))
        else:
            out.update(range(i1 + 1, i2 + 1))
    return sorted(out)


@dataclass(frozen=True, slots=True)
class Oracle:
    touched: dict[str, list[int]]  # reference file -> touched lines
    symbols: dict[str, list[tuple[str, int, int]]]  # file -> (qualname, start, end)
    target_test_files: list[str]


def case_oracle(case: BenchmarkCase) -> Oracle:
    touched: dict[str, list[int]] = {}
    symbols: dict[str, list[tuple[str, int, int]]] = {}
    for path, fixed in sorted(case.reference_files.items()):
        old = case.repo_files[path]
        lines = touched_lines(old.splitlines(), fixed.splitlines())
        touched[path] = lines
        tree = parse_python(old) if path.endswith(".py") else None
        found: list[tuple[str, int, int]] = []
        if tree is not None:
            index = index_module(path, old, tree)
            for line in lines:
                definition = index.enclosing(line)
                item = (
                    (definition.qualname, definition.start, definition.end)
                    if definition is not None
                    else (f"line {line}", line, line)
                )
                if item not in found:
                    found.append(item)
        else:
            found = [(f"line {n}", n, n) for n in lines]
        symbols[path] = found
    targets = sorted({t.split("::", 1)[0] for t in case.meta.target_tests})
    return Oracle(touched=touched, symbols=symbols, target_test_files=targets)


# ------------------------------------------------------------------ metrics
def _ranges(context: RepositoryContext) -> dict[str, list[tuple[int, int]]]:
    if context.builder_version == "v4":  # condensed views: only the lines actually shown
        return shown_line_ranges(context)
    result: dict[str, list[tuple[int, int]]] = {}
    for s in context.snippets:
        end = s.start_line + s.content.count("\n") if s.truncated else s.end_line
        result.setdefault(s.path, []).append((s.start_line, max(s.start_line, end)))
    return result


def _inside(ranges: Sequence[tuple[int, int]], line: int) -> bool:
    return any(a <= line <= b for a, b in ranges)


def coverage_metrics(ranges: dict[str, list[tuple[int, int]]], oracle: Oracle) -> dict[str, Any]:
    all_touched = [(p, n) for p, lines in oracle.touched.items() for n in lines]
    hit = [(p, n) for p, n in all_touched if _inside(ranges.get(p, []), n)]
    symbols = [(p, s) for p, items in oracle.symbols.items() for s in items]
    complete = [
        (p, s)
        for p, s in symbols
        if all(_inside(ranges.get(p, []), n) for n in range(s[1], s[2] + 1))
    ]
    partial = [
        (p, s)
        for p, s in symbols
        if any(_inside(ranges.get(p, []), n) for n in range(s[1], s[2] + 1))
    ]
    ref_files = sorted(oracle.touched)
    present = [p for p in ref_files if p in ranges]
    return {
        "reference_files": ref_files,
        "reference_files_present": present,
        "file_recall": round(len(present) / len(ref_files), 3) if ref_files else None,
        "touched_lines": len(all_touched),
        "touched_lines_covered": len(hit),
        "line_coverage": round(len(hit) / len(all_touched), 3) if all_touched else None,
        "any_touched_line": bool(hit),
        "all_touched_lines": bool(all_touched) and len(hit) == len(all_touched),
        "relevant_symbols": [f"{p}:{s[0]} ({s[1]}-{s[2]})" for p, s in symbols],
        "symbols_complete": len(complete),
        "symbols_touched": len(partial),
        "symbol_complete_share": round(len(complete) / len(symbols), 3) if symbols else None,
        "all_symbols_complete": bool(symbols) and len(complete) == len(symbols),
    }


def composition(context: RepositoryContext, oracle: Oracle) -> dict[str, Any]:
    relevant = {
        (p, n) for p, items in oracle.symbols.items() for _q, a, b in items for n in range(a, b + 1)
    }
    chars = {"relevant_source": 0, "test": 0, "other": 0}
    for s in context.snippets:
        for offset, line in enumerate(s.content.split("\n")):
            n = s.start_line + offset
            size = len(line) + 1
            if (s.path, n) in relevant:
                chars["relevant_source"] += size
            elif is_test_path(s.path):
                chars["test"] += size
            else:
                chars["other"] += size
    total = sum(chars.values()) or 1
    production = [p for p in context.files if not is_test_path(p)]
    wrong_files = [p for p in production if p not in oracle.touched]
    ranges = _ranges(context)
    wrong_symbol = [
        p
        for p in oracle.touched
        if p in ranges
        and not any(
            _inside(ranges[p], n) for _q, a, b in oracle.symbols.get(p, []) for n in range(a, b + 1)
        )
    ]
    return {
        "chars": chars,
        "share": {k: round(v / total, 3) for k, v in chars.items()},
        "unnecessary_share": round(chars["other"] / total, 3),
        "non_reference_production_files": wrong_files,
        "reference_file_without_relevant_symbol": wrong_symbol,
    }


def patch_view(
    case: BenchmarkCase,
    classification: Classification,
    context: RepositoryContext,
    oracle: Oracle,
    *,
    reference_first: bool,
    tokenizer: TokenCounter | None,
) -> dict[str, Any]:
    """The file blocks the patch agent would render (no LLM, no analysis text)."""
    allowed = AnalysisAgent.allowed_files(classification, context)
    first = [p for p in oracle.touched if p in allowed] if reference_first else []
    ordered = [*first, *sorted(allowed - set(first))]
    validator = PatchValidator(PatchPolicy())
    bases = {
        p: case.repo_files[p]
        for p in validator.editable(p for p in ordered if p in allowed)
        if p in case.repo_files
    }
    focus: dict[str, list[tuple[int, int]]] = {}
    for s in context.snippets:
        focus.setdefault(s.path, []).append((s.start_line, s.end_line))
    for finding in classification.findings:
        if finding.file and finding.line:
            focus.setdefault(finding.file, []).append((finding.line, finding.line))
    agent = PatchGenerationAgent(
        cast(LLMProvider, None),
        load_prompts("patch-v2"),
        patch_format=PatchFormat.BLOCK_REPLACEMENT,
        policy=PatchPolicy(),
        max_context_chars=PATCH_CONTEXT_CHARS,
    )
    blocks, shown = agent._file_blocks(  # noqa: SLF001 - evaluation of the real renderer
        PatchInput(analysis=cast(Any, None), files=bases, focus=focus, base_commit="0" * 40),
        "0" * 16,
    )
    text = "\n\n".join(blocks)
    views: dict[str, list[tuple[int, int]]] = {}
    labels: dict[str, str] = {}
    for path, total, excerpt in _FILE_LABEL.findall(text):
        if total:
            views[path] = [(1, int(total))]
            labels[path] = "complete"
        else:
            views[path] = [
                (int(a), int(b)) for a, b in (part.split("-") for part in excerpt.split(","))
            ]
            labels[path] = f"excerpt {excerpt}"
    metrics = coverage_metrics(views, oracle)
    return {
        "shown_files": shown,
        "views": labels,
        "chars": len(text),
        "tokens": tokenizer.count(text) if tokenizer is not None else None,
        **{
            k: metrics[k]
            for k in (
                "file_recall",
                "line_coverage",
                "any_touched_line",
                "all_touched_lines",
                "symbol_complete_share",
                "all_symbols_complete",
            )
        },
    }


def analysis_prompt_tokens(
    classification: Classification, context: RepositoryContext, tokenizer: TokenCounter
) -> int:
    agent = AnalysisAgent(cast(LLMProvider, None), load_prompts("analysis-v1"))
    prompt = agent.render(classification, context)
    return tokenizer.count(chat_prompt_text(prompt.system, prompt.user))


def _median_ms(fn: Callable[[], object], repeats: int) -> float:
    samples = []
    for _ in range(repeats):
        started = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - started) * 1000)
    return round(statistics.median(samples), 2)


def evaluate_case(
    case: BenchmarkCase,
    versions: Sequence[ContextBuilderVersion],
    *,
    tokenizer: TokenCounter | None = None,
    repeats: int = 5,
    budget: ContextBudget | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {"case_id": case.case_id, "versions": {}}
    with tempfile.TemporaryDirectory(prefix="shpa-ctx-eval-") as tmp:
        work = Path(tmp)
        for version in versions:
            builder = ContextBuilder(budget, version=version, tokenizer=tokenizer)
            classification, context, requested = build_case_context(case, builder, work)
            # Reference fix is read only now, after the context exists (evaluation oracle).
            oracle = case_oracle(case)
            pipeline_builds = classification.category is not ErrorType.UNKNOWN
            ranges = _ranges(context)
            entry: dict[str, Any] = {
                "category": classification.category.value,
                "pipeline_builds_context": pipeline_builds,
                "files": context.files,
                "snippets": [
                    {
                        "path": s.path,
                        "start": s.start_line,
                        "end": s.end_line,
                        "truncated": s.truncated,
                        "reason": s.reason[:240],
                        "sha256": hashlib.sha256(s.content.encode()).hexdigest()[:16],
                    }
                    for s in context.snippets
                ],
                "coverage": coverage_metrics(ranges, oracle),
                "composition": composition(context, oracle),
                "budget": {
                    "budget_tokens": context.budget_tokens,
                    "estimated_tokens_chars4": context.estimated_tokens,
                    "packed_tokens": context.budget_tokens_used,
                    "packing_counter": context.budget_counter or "estimate-chars/4",
                    "exact_tokens": (
                        tokenizer.count("".join(s.content for s in context.snippets))
                        if tokenizer is not None
                        else None
                    ),
                    "silent_truncations": sum(
                        1
                        for s in context.snippets
                        if s.truncated and context.builder_version is None
                    ),
                    "reduced_snippets": sum(
                        1 for s in context.snippets if s.truncated and context.builder_version
                    ),
                    "dropped_ranges": len(context.dropped),
                    "dropped": [d.model_dump() for d in context.dropped][:40],
                },
                "omitted": [o.model_dump() for o in context.omitted],
                "unresolved": context.unresolved,
                "requested_paths": len(set(requested)),
                "analysis_prompt_tokens": (
                    analysis_prompt_tokens(classification, context, tokenizer)
                    if tokenizer is not None
                    else None
                ),
                "patch_A1": patch_view(
                    case,
                    classification,
                    context,
                    oracle,
                    reference_first=True,
                    tokenizer=tokenizer,
                ),
                "patch_A0": patch_view(
                    case,
                    classification,
                    context,
                    oracle,
                    reference_first=False,
                    tokenizer=tokenizer,
                ),
            }
            # Latency of the builder alone (classification and the repository copy excluded),
            # over the working copy ``build_case_context`` created, without the tokenizer.
            plain = ContextBuilder(budget, version=version)
            source = LocalRepositorySource(work / case.case_id)

            def build_once(
                b: ContextBuilder = plain,
                c: Classification = classification,
                s: LocalRepositorySource = source,
            ) -> object:
                return b.build(c, s)

            entry["latency_ms"] = _median_ms(build_once, repeats)
            result["versions"][version] = entry
    return result


def summarize(results: Sequence[dict[str, Any]], versions: Sequence[str]) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for version in versions:
        rows = [
            r["versions"][version]
            for r in results
            if r["versions"][version]["pipeline_builds_context"]
            and r["versions"][version]["coverage"]["touched_lines"]
        ]
        n = len(rows)

        def mean(values: list[float]) -> float | None:
            return round(sum(values) / len(values), 3) if values else None

        cov = [r["coverage"] for r in rows]
        summary[version] = {
            "cases": n,
            "file_recall_mean": mean([c["file_recall"] for c in cov]),
            "reference_files_present": sum(len(c["reference_files_present"]) for c in cov),
            "reference_files": sum(len(c["reference_files"]) for c in cov),
            "line_coverage_mean": mean([c["line_coverage"] for c in cov]),
            "touched_lines_covered": sum(c["touched_lines_covered"] for c in cov),
            "touched_lines": sum(c["touched_lines"] for c in cov),
            "cases_any_touched_line": sum(c["any_touched_line"] for c in cov),
            "cases_all_touched_lines": sum(c["all_touched_lines"] for c in cov),
            "symbol_complete_mean": mean([c["symbol_complete_share"] for c in cov]),
            "cases_all_symbols_complete": sum(c["all_symbols_complete"] for c in cov),
            "unnecessary_share_mean": mean([r["composition"]["unnecessary_share"] for r in rows]),
            "non_reference_production_files": sum(
                len(r["composition"]["non_reference_production_files"]) for r in rows
            ),
            "reference_file_without_relevant_symbol": sum(
                len(r["composition"]["reference_file_without_relevant_symbol"]) for r in rows
            ),
            "silent_truncations": sum(r["budget"]["silent_truncations"] for r in rows),
            "dropped_ranges": sum(r["budget"]["dropped_ranges"] for r in rows),
            "estimated_tokens_median": _med([r["budget"]["estimated_tokens_chars4"] for r in rows]),
            "exact_tokens_median": _med([r["budget"]["exact_tokens"] for r in rows]),
            "exact_tokens_max": max((r["budget"]["exact_tokens"] or 0 for r in rows), default=None),
            "cases_exact_tokens_over_budget": sum(
                1
                for r in rows
                if r["budget"]["exact_tokens"] is not None
                and r["budget"]["exact_tokens"] > r["budget"]["budget_tokens"]
            ),
            "analysis_prompt_tokens_median": _med([r["analysis_prompt_tokens"] for r in rows]),
            "analysis_prompt_tokens_max": max(
                (r["analysis_prompt_tokens"] or 0 for r in rows), default=None
            ),
            # FAZ 8B models: num_ctx 8192 and up to 2048 output tokens.
            "cases_analysis_prompt_over_8192": sum(
                1 for r in rows if (r["analysis_prompt_tokens"] or 0) > 8192
            ),
            "cases_analysis_prompt_over_6144": sum(
                1 for r in rows if (r["analysis_prompt_tokens"] or 0) > 6144
            ),
            "latency_ms_median": _med([r["latency_ms"] for r in rows]),
            "latency_ms_max": max((r["latency_ms"] for r in rows), default=None),
        }
        for view in ("patch_A1", "patch_A0"):
            summary[version][view] = {
                "line_coverage_mean": mean([r[view]["line_coverage"] or 0.0 for r in rows]),
                "cases_any_touched_line": sum(bool(r[view]["any_touched_line"]) for r in rows),
                "cases_all_touched_lines": sum(bool(r[view]["all_touched_lines"]) for r in rows),
                "cases_all_symbols_complete": sum(
                    bool(r[view]["all_symbols_complete"]) for r in rows
                ),
                "tokens_median": _med([r[view]["tokens"] for r in rows]),
            }
    return summary


def _med(values: list[Any]) -> float | None:
    clean = [v for v in values if v is not None]
    return statistics.median(clean) if clean else None
