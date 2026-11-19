"""FAZ 8C-1C deterministic development evaluation (no LLM call, no test run).

Three parts, all on recorded or synthetic inputs:

1. Full-prompt budget (prompt-budget-v1): analysis prompts (analysis-v1 and analysis-v2) built
   from context builder v3 at 3500 tokens, and patch prompts rendered from the analyses that
   FAZ 8B actually produced, counted with the exact Qwen2 tokenizer against 6144 tokens.
   Reduction steps and the retention of critical error lines are recorded. The FAZ 8B
   configuration (v2, 6000) is measured as well for comparison.
2. Analysis validation: every archived raw analysis output (FAZ 8B, prompt analysis-v1) is
   validated with analysis-validation-v1 and -v2 and compared with the FAZ 8C-0 manual codes.
3. Patch replay: every archived patch proposal is re-applied to the case's base files with the
   view the model was shown, under exact-v1 and safe-v2. The exact-v1 replay must reproduce
   the archived application result.

The FAZ 8B cases were inspected earlier: this is a development measurement only. Reference fixes
are read only by the context-coverage part of FAZ 8C-1B, never here.

Usage (project root):
    python scripts/reliability_eval.py --tokenizer-gguf <gguf> --out <dir>
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sqlite3
import sys
import tempfile
import warnings
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.agents.analysis_agent import AnalysisAgent  # noqa: E402
from app.agents.output_models import (  # noqa: E402
    OutputValidationError,
    ValidatedAnalysis,
    ground_analysis,
    ground_analysis_v2,
    parse_model_output,
    parse_model_output_v2,
)
from app.agents.patch_agent import PatchGenerationAgent, PatchInput  # noqa: E402
from app.agents.prompts import load_prompts  # noqa: E402
from app.benchmark.context_snapshot import build_case_context  # noqa: E402
from app.benchmark.dataset import BenchmarkCase, load_benchmark  # noqa: E402
from app.domain.analysis import Classification, RepositoryContext  # noqa: E402
from app.domain.enums import ErrorType, PatchFormat  # noqa: E402
from app.llm.base import LLMProvider  # noqa: E402
from app.services.context_builder import ContextBudget, ContextBuilder  # noqa: E402
from app.services.patching.builder import build_edits  # noqa: E402
from app.services.patching.models import (  # noqa: E402
    BlockReplacementOutput,
    PatchRejected,
)
from app.services.patching.validator import PatchPolicy, PatchValidator  # noqa: E402
from app.services.prompt_budget import (  # noqa: E402
    PromptBudget,
    critical_locations,
    fit_analysis_context,
)
from app.services.token_counter import BpeTokenizer  # noqa: E402

ARCHIVE = ROOT / "experiments" / "archive" / "validation-v1-1"
ARTIFACTS = ROOT / "data" / "benchmarks" / "validation-v1-1" / "runs" / "artifacts"
RCA = ROOT / "experiments" / "audits" / "validation-v1-1-rca"
LABEL = re.compile(
    r'<<<BEGIN_UNTRUSTED_FILE id=\w+ path="([^"]+)" '
    r"(?:lines=1-(\d+) complete=true|excerpt=([\d,\-]+) complete=false)>>>"
)
NEUTRAL = {
    "error_category": "PYTEST_ASSERTION_FAILURE",
    "root_cause": "The production code returns a result that differs from the test's expectation.",
    "explanation": "Neutral placeholder analysis used only to measure the patch prompt size.",
    "affected_files": [],
    "evidence": ["see CI log"],
    "proposed_fix": "Change the production code so that it returns the expected result.",
    "confidence": 0.5,
    "is_supported": True,
    "requires_human_review": False,
    "limitations": [],
}


def _write(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", "utf-8", newline="\n")


def _db() -> sqlite3.Connection:
    db = sqlite3.connect(
        f"file:{(ARCHIVE / 'experiment.db').as_posix()}?mode=ro&immutable=1", uri=True
    )
    db.row_factory = sqlite3.Row
    return db


# ------------------------------------------------------------------ 1. prompt budget
def _analysis_agent(version: str) -> AnalysisAgent:
    return AnalysisAgent(cast(LLMProvider, None), load_prompts(version))


def _patch_agent(budget: PromptBudget) -> PatchGenerationAgent:
    return PatchGenerationAgent(
        cast(LLMProvider, None),
        load_prompts("patch-v2"),
        patch_format=PatchFormat.BLOCK_REPLACEMENT,
        policy=PatchPolicy(),
        budget=budget,
    )


def _analysis_measure(
    classification: Classification, context: RepositoryContext, version: str, budget: PromptBudget
) -> dict[str, Any]:
    agent = _analysis_agent(version)
    reduced, fit = fit_analysis_context(
        classification, context, budget, lambda c: agent.messages(agent.render(classification, c))
    )
    critical = critical_locations(classification)
    before = [
        loc
        for loc in critical
        if any(s.path == loc[0] and s.start_line <= loc[1] <= s.end_line for s in context.snippets)
    ]
    after = [
        loc
        for loc in before
        if any(s.path == loc[0] and s.start_line <= loc[1] <= s.end_line for s in reduced.snippets)
    ]
    return {
        "tokens_initial": fit.tokens_initial,
        "tokens_final": fit.tokens_final,
        "fits_without_reduction": fit.tokens_initial <= budget.limit,
        "reduced": fit.reduced,
        "removed_snippets": len(fit.removed),
        "ok": fit.ok,
        "critical_in_context": len(before),
        "critical_kept": len(after),
        "reason": fit.reason,
    }


def _bases(
    case: BenchmarkCase,
    context: RepositoryContext,
    classification: Classification,
    affected: list[str],
) -> dict[str, str]:
    allowed = AnalysisAgent.allowed_files(classification, context)
    ordered = [*[p for p in affected if p in allowed], *sorted(allowed - set(affected))]
    validator = PatchValidator(PatchPolicy())
    return {p: case.repo_files[p] for p in validator.editable(ordered) if p in case.repo_files}


def _patch_measure(
    case: BenchmarkCase,
    classification: Classification,
    context: RepositoryContext,
    analysis: ValidatedAnalysis,
    budget: PromptBudget,
) -> dict[str, Any]:
    bases = _bases(case, context, classification, analysis.result.affected_files)
    focus: dict[str, list[tuple[int, int]]] = {}
    for s in context.snippets:
        focus.setdefault(s.path, []).append((s.start_line, s.end_line))
    for f in classification.findings:
        if f.file and f.line:
            focus.setdefault(f.file, []).append((f.line, f.line))
    inp = PatchInput(
        analysis=analysis,
        files=bases,
        focus=focus,
        base_commit="0" * 40,
        critical=critical_locations(classification),
    )
    agent = _patch_agent(budget)
    _prompt, shown, _ranges, fit = agent._fit(inp, budget)
    return {
        "editable_files": len(bases),
        "tokens_initial": fit.tokens_initial,
        "tokens_final": fit.tokens_final,
        "fits_without_reduction": fit.tokens_initial <= budget.limit,
        "reduced": fit.reduced,
        "ok": fit.ok,
        "critical_editable": len(fit.critical_locations),
        "critical_kept": fit.critical_kept,
        "shown_files": len(shown),
        "reason": fit.reason,
    }


def archived_analyses() -> dict[str, list[dict[str, Any]]]:
    """Successful FAZ 8B analyses per case (validated results as stored)."""
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in _db().execute(
        "select t.case_id, t.model_key, t.planned_position, a.run_id from analysis_records a "
        "join benchmark_trials t on t.run_id = a.run_id where a.outcome = 'SUCCESS' "
        "order by t.planned_position"
    ):
        art = ARTIFACTS / r["run_id"] / "analysis.json"
        if art.exists():
            data = json.loads(art.read_text("utf-8"))
            if data.get("analysis"):
                out[r["case_id"]].append(
                    {
                        "position": r["planned_position"],
                        "model": r["model_key"],
                        "analysis": data["analysis"],
                    }
                )
    return out


def budget_part(budget: PromptBudget) -> dict[str, Any]:
    results: dict[str, Any] = {}
    analyses = archived_analyses()
    with tempfile.TemporaryDirectory(prefix="shpa-1c-") as tmp:
        for bench_dir in ("validation-v1", "v1"):
            bench = load_benchmark(ROOT / "benchmark" / bench_dir)
            rows = []
            for case in sorted(bench.cases, key=lambda c: c.case_id):
                if not case.meta.supported:
                    continue
                cls, v3, _ = build_case_context(
                    case,
                    ContextBuilder(ContextBudget(max_tokens=3500), version="v3"),
                    Path(tmp) / "v3",
                )
                if cls.category is ErrorType.UNKNOWN:
                    rows.append({"case": case.case_id, "pipeline_builds_context": False})
                    continue
                _cls, v2, _ = build_case_context(
                    case, ContextBuilder(version="v2"), Path(tmp) / "v2"
                )
                row: dict[str, Any] = {
                    "case": case.case_id,
                    "pipeline_builds_context": True,
                    "shpa_v1_analysis": _analysis_measure(cls, v2, "analysis-v1", budget),
                    "v2b_analysis": _analysis_measure(cls, v3, "analysis-v1", budget),
                    "v2c_analysis": _analysis_measure(cls, v3, "analysis-v2", budget),
                    "v2bc_patch": [],
                }
                recorded = analyses.get(case.case_id, [])
                if recorded:
                    for item in recorded:
                        analysis = ValidatedAnalysis.model_validate(item["analysis"])
                        row["v2bc_patch"].append(
                            {
                                "source": f"FAZ 8B analysis, position {item['position']}",
                                **_patch_measure(case, cls, v3, analysis, budget),
                            }
                        )
                else:
                    neutral = ValidatedAnalysis(
                        result=parse_model_output(
                            json.dumps({**NEUTRAL, "error_category": cls.category.value})
                        ),
                        classifier_category=cls.category,
                        final_category=cls.category,
                    )
                    row["v2bc_patch"].append(
                        {
                            "source": "neutral analysis text",
                            **_patch_measure(case, cls, v3, neutral, budget),
                        }
                    )
                rows.append(row)
            results[bench_dir] = rows
    return results


def budget_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    built = [r for r in rows if r["pipeline_builds_context"]]
    out: dict[str, Any] = {"cases": len(built)}
    for key in ("shpa_v1_analysis", "v2b_analysis", "v2c_analysis"):
        items = [r[key] for r in built]
        out[key] = {
            "prompts": len(items),
            "fit_without_reduction": sum(i["fits_without_reduction"] for i in items),
            "needed_reduction": sum(i["reduced"] for i in items),
            "refused": sum(not i["ok"] for i in items),
            "within_limit_after_budget": sum(i["ok"] for i in items),
            "max_tokens_initial": max(i["tokens_initial"] for i in items),
            "max_tokens_final": max(i["tokens_final"] for i in items if i["ok"]),
            "critical_lines_in_context": sum(i["critical_in_context"] for i in items),
            "critical_lines_kept": sum(i["critical_kept"] for i in items),
        }
    patches = [p for r in built for p in r["v2bc_patch"]]
    out["v2bc_patch"] = {
        "prompts": len(patches),
        "fit_without_reduction": sum(p["fits_without_reduction"] for p in patches),
        "needed_reduction": sum(p["reduced"] for p in patches),
        "refused": sum(not p["ok"] for p in patches),
        "max_tokens_initial": max((p["tokens_initial"] for p in patches), default=None),
        "max_tokens_final": max((p["tokens_final"] for p in patches if p["ok"]), default=None),
        "critical_editable_prompts": sum(1 for p in patches if p["critical_editable"]),
        "critical_kept_prompts": sum(
            1 for p in patches if p["critical_editable"] and p["critical_kept"] and p["ok"]
        ),
    }
    return out


# ------------------------------------------------------------------ 2. analysis validation
def _category(reason: str) -> str:
    if "confidence must be" in reason:
        return "confidence_out_of_range"
    if "only test files" in reason:
        return "targets_only_test_files"
    if "blames or changes the test" in reason:
        return "test_blaming"
    if "requires at least one concrete reason" in reason:
        return "decline_without_reason"
    if reason.startswith("schema violation"):
        return "schema_other"
    return "json_or_other"


def analysis_part() -> dict[str, Any]:
    codes = json.loads((RCA / "rca_summary.json").read_text("utf-8"))["analysis_validity"][
        "codes_by_position"
    ]
    rows = []
    for r in _db().execute(
        "select t.planned_position, t.model_key, t.case_id, a.run_id, a.classifier_category "
        "from analysis_records a join benchmark_trials t on t.run_id = a.run_id "
        "order by t.planned_position"
    ):
        prompt_path = ARTIFACTS / r["run_id"] / "analysis_prompt.json"
        art_path = ARTIFACTS / r["run_id"] / "analysis.json"
        if not prompt_path.exists() or not art_path.exists():
            continue
        art = json.loads(art_path.read_text("utf-8"))
        if not art.get("context"):
            continue
        cls = Classification.model_validate(art["classification"])
        ctx = RepositoryContext.model_validate(art["context"])
        allowed = AnalysisAgent.allowed_files(cls, ctx)
        ranges: dict[str, list[tuple[int, int]]] = {}
        for s in ctx.snippets:
            ranges.setdefault(s.path, []).append((s.start_line, s.end_line))
        raws = json.loads(prompt_path.read_text("utf-8")).get("raw_outputs") or []
        if not raws:
            continue
        first = raws[0]
        verdicts: dict[str, Any] = {}
        for policy in ("v1", "v2"):
            try:
                if policy == "v1":
                    v = ground_analysis(
                        parse_model_output(first),
                        allowed_files=allowed,
                        classifier_category=cls.category,
                        review_threshold=0.5,
                    )
                else:
                    v = ground_analysis_v2(
                        parse_model_output_v2(first),
                        allowed_files=allowed,
                        classifier_category=cls.category,
                        review_threshold=0.5,
                        context_ranges=ranges,
                    )
                verdicts[policy] = {
                    "accepted": True,
                    "warnings": v.warnings,
                    "supported": v.result.is_supported,
                }
            except OutputValidationError as exc:
                verdicts[policy] = {
                    "accepted": False,
                    "category": _category(exc.reason),
                    "reason": exc.reason[:300],
                }
        rows.append(
            {
                "position": r["planned_position"],
                "model": r["model_key"],
                "case": r["case_id"],
                "manual_code": codes.get(str(r["planned_position"])),
                **verdicts,
            }
        )
    return {"rows": rows}


def analysis_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {"first_outputs": len(rows)}
    for policy in ("v1", "v2"):
        out[policy] = {
            "accepted": sum(r[policy]["accepted"] for r in rows),
            "rejected_by_category": dict(
                sorted(
                    Counter(
                        r[policy]["category"] for r in rows if not r[policy]["accepted"]
                    ).items()
                )
            ),
        }
    by_code: dict[str, Counter[str]] = defaultdict(Counter)
    for r in rows:
        code = r["manual_code"] or "-"
        v2 = r["v2"]
        verdict = "accepted" if v2["accepted"] else v2["category"]
        by_code[code][verdict] += 1
    out["v2_by_manual_code"] = {k: dict(sorted(v.items())) for k, v in sorted(by_code.items())}
    out["ungrounded_warnings_v2"] = sum(
        1
        for r in rows
        if r["v2"]["accepted"] and any(w.startswith("ungrounded_") for w in r["v2"]["warnings"])
    )
    return out


# ------------------------------------------------------------------ 3. patch replay
def _shown(prompt: dict[str, Any]) -> tuple[list[str], dict[str, list[tuple[int, int]]]]:
    shown: list[str] = []
    ranges: dict[str, list[tuple[int, int]]] = {}
    for path, total, excerpt in LABEL.findall(prompt["user"]):
        shown.append(path)
        if total:
            ranges[path] = [(1, int(total))]
        else:
            ranges[path] = [(int(a), int(b)) for a, b in (x.split("-") for x in excerpt.split(","))]
    return shown, ranges


def _apply(
    output: BlockReplacementOutput,
    shown: list[str],
    bases: dict[str, str],
    policy: str,
    ranges: dict[str, list[tuple[int, int]]],
) -> dict[str, Any]:
    validator = PatchValidator(PatchPolicy())
    try:
        validator.check_declared(output, shown)
        edits = build_edits(
            output, {p: bases[p] for p in shown if p in bases}, policy=policy, shown_ranges=ranges
        )
    except PatchRejected as exc:
        return {"result": exc.code.value}
    return {"result": "applied", "matches": [m for e in edits for m in e.matches]}


def patch_part() -> dict[str, Any]:
    benchmark = load_benchmark(ROOT / "benchmark" / "validation-v1")
    cases = benchmark.by_id()
    trials = {
        r["run_id"]: dict(r)
        for r in _db().execute(
            "select run_id, case_id, planned_position, model_key from benchmark_trials"
        )
    }
    tests = {
        (a["position"], a["attempt"]): a.get("test")
        for a in json.loads((RCA / "rca_attempts.json").read_text("utf-8"))
    }
    rows = []
    for line in (ARCHIVE / "patch_diagnostics.jsonl").read_text("utf-8").splitlines():
        d = json.loads(line)
        trial = trials[d["run_id"]]
        base = {
            "position": trial["planned_position"],
            "attempt": d["attempt_number"],
            "model": trial["model_key"],
            "case": trial["case_id"],
            "archived": d["rejection_code"] or d["outcome"],
        }
        parsed = d.get("parsed_output")
        prompt_path = ARTIFACTS / d["run_id"] / f"attempt-{d['attempt_number']}-patch_prompt.json"
        if not isinstance(parsed, dict) or parsed.get("declined") or not prompt_path.exists():
            rows.append({**base, "replayable": False})
            continue
        output = BlockReplacementOutput.model_validate(parsed)
        shown, ranges = _shown(json.loads(prompt_path.read_text("utf-8")))
        bases = cases[trial["case_id"]].repo_files
        test = tests.get((trial["planned_position"], d["attempt_number"])) or {}
        rows.append(
            {
                **base,
                "replayable": True,
                "exact_v1": _apply(output, shown, bases, "exact-v1", ranges),
                "safe_v2": _apply(output, shown, bases, "safe-v2", ranges),
                "archived_test": {k: test.get(k) for k in ("status", "verdict", "error_types")}
                if test
                else None,
            }
        )
    return {"rows": rows}


_APPLY_LEVEL = {
    "block_not_found",
    "block_ambiguous",
    "no_op_change",
    "overlapping_changes",
    "test_file_forbidden",
    "file_not_in_context",
    "path_unsafe",
}


def patch_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    replay = [r for r in rows if r["replayable"]]
    comparable = [
        r
        for r in replay
        if r["archived"] in _APPLY_LEVEL | {"APPLIED"} or r["archived"] in ("duplicate_patch",)
    ]

    def archived_apply(r: dict[str, Any]) -> str:
        return "applied" if r["archived"] in ("APPLIED", "duplicate_patch") else r["archived"]

    reproduced = sum(1 for r in comparable if r["exact_v1"]["result"] == archived_apply(r))
    transitions = Counter(f"{r['exact_v1']['result']} -> {r['safe_v2']['result']}" for r in replay)
    kinds = Counter(
        m["match"]
        for r in replay
        if r["safe_v2"]["result"] == "applied"
        for m in r["safe_v2"]["matches"]
    )
    syntax_tests = [
        r
        for r in replay
        if r["exact_v1"]["result"] == "applied"
        and (r.get("archived_test") or {}).get("status") == "COLLECTION_ERROR"
    ]
    return {
        "attempts": len(rows),
        "replayable": len(replay),
        "not_replayable": len(rows) - len(replay),
        "exact_v1_reproduces_archive": {"comparable": len(comparable), "same": reproduced},
        "exact_v1": dict(sorted(Counter(r["exact_v1"]["result"] for r in replay).items())),
        "safe_v2": dict(sorted(Counter(r["safe_v2"]["result"] for r in replay).items())),
        "transitions": dict(sorted(transitions.items())),
        "safe_v2_match_kinds": dict(sorted(kinds.items())),
        "applied_with_collection_error_in_faz8b": [
            {
                "position": r["position"],
                "attempt": r["attempt"],
                "error_types": (r["archived_test"] or {}).get("error_types"),
                "safe_v2": r["safe_v2"]["result"],
            }
            for r in syntax_tests
        ],
    }


def main() -> int:
    warnings.simplefilter("ignore")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tokenizer-gguf", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    tokenizer = BpeTokenizer.from_gguf(args.tokenizer_gguf)
    budget = PromptBudget(tokenizer, num_ctx=8192, reserve_output=2048)
    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    budget_rows = budget_part(budget)
    analysis_rows = analysis_part()["rows"]
    patch_rows = patch_part()["rows"]
    _write(out / "budget.json", budget_rows)
    _write(out / "analysis_validation.json", analysis_rows)
    _write(out / "patch_replay.json", patch_rows)
    summary = {
        "tokenizer": tokenizer.name,
        "tokenizer_vocab_sha256": tokenizer.vocab_sha256,
        "budget": budget.describe(),
        "prompt_budget": {k: budget_summary(v) for k, v in budget_rows.items()},
        "analysis_validation": analysis_summary(analysis_rows),
        "patch_replay": patch_summary(patch_rows),
    }
    _write(out / "summary.json", summary)
    with (out / "patch_replay.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(["position", "attempt", "model", "case", "archived", "exact_v1", "safe_v2"])
        for r in patch_rows:
            writer.writerow(
                [
                    r["position"],
                    r["attempt"],
                    r["model"],
                    r["case"],
                    r["archived"],
                    (r.get("exact_v1") or {}).get("result", "not_replayable"),
                    (r.get("safe_v2") or {}).get("result", "not_replayable"),
                ]
            )
    print(json.dumps(summary, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
