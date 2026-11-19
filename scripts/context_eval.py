"""LLM-free evaluation of context builders v2 and v3 (FAZ 8C-1B).

No LLM call, no test run, no write outside ``--out``. Archives are opened read-only
(``mode=ro&immutable=1``). The optional tokenizer is read from a local GGUF file (e.g. an
Ollama blob); its path is not recorded, only its file name (the blob digest) and the
tokenizer vocabulary hash.

Usage (project root):
    python scripts/context_eval.py --out experiments/context-eval/context-v3-eval-1 \
        --benchmark benchmark/validation-v1 --benchmark benchmark/v1 \
        --tokenizer-gguf <path-to-qwen2.5-gguf> --repeats 5
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
import sqlite3
import sys
import tempfile
import warnings
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.benchmark.context_eval import (  # noqa: E402
    EVAL_FORMAT,
    _ranges,
    case_oracle,
    coverage_metrics,
    evaluate_case,
    summarize,
)
from app.benchmark.context_snapshot import build_case_context  # noqa: E402
from app.benchmark.dataset import load_benchmark  # noqa: E402
from app.domain.analysis import ContextSnippet, RepositoryContext  # noqa: E402
from app.services.context_builder import ContextBudget, ContextBuilder  # noqa: E402
from app.services.token_counter import BpeTokenizer, chat_prompt_text  # noqa: E402

VALIDATION_ARCHIVE = ROOT / "experiments" / "archive" / "validation-v1-1"
VALIDATION_ARTIFACTS = ROOT / "data" / "benchmarks" / "validation-v1-1" / "runs" / "artifacts"
RCA_CASES = ROOT / "experiments" / "audits" / "validation-v1-1-rca" / "rca_cases.json"


def _write(path: Path, data: Any) -> None:
    path.write_text(
        json.dumps(data, indent=1, ensure_ascii=False, sort_keys=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _archive_db() -> sqlite3.Connection:
    uri = f"file:{(VALIDATION_ARCHIVE / 'experiment.db').as_posix()}?mode=ro&immutable=1"
    db = sqlite3.connect(uri, uri=True)
    db.row_factory = sqlite3.Row
    return db


def tokenizer_check(tokenizer: BpeTokenizer) -> dict[str, Any]:
    """Exact count of the archived FAZ 8B prompts vs Ollama's prompt_eval_count."""
    db = _archive_db()
    rows: dict[str, list[dict[str, Any]]] = {"analysis": [], "patch": []}
    for r in db.execute(
        "select run_id, input_tokens, llm_calls from analysis_records "
        "where input_tokens is not null"
    ):
        p = VALIDATION_ARTIFACTS / r["run_id"] / "analysis_prompt.json"
        if p.exists():
            prompt = json.loads(p.read_text("utf-8"))
            count = tokenizer.count(chat_prompt_text(prompt["system"], prompt["user"]))
            rows["analysis"].append(
                {"calls": r["llm_calls"], "ollama": r["input_tokens"], "tokenizer": count}
            )
    for r in db.execute(
        "select run_id, attempt_number, input_tokens, llm_calls from patch_records "
        "where input_tokens is not null"
    ):
        p = VALIDATION_ARTIFACTS / r["run_id"] / f"attempt-{r['attempt_number']}-patch_prompt.json"
        if p.exists():
            prompt = json.loads(p.read_text("utf-8"))
            count = tokenizer.count(chat_prompt_text(prompt["system"], prompt["user"]))
            rows["patch"].append(
                {"calls": r["llm_calls"], "ollama": r["input_tokens"], "tokenizer": count}
            )
    out: dict[str, Any] = {"tokenizer": tokenizer.name}
    for kind, items in rows.items():
        single = [x for x in items if x["calls"] == 1]
        out[kind] = {
            "records": len(items),
            "single_call_records": len(single),
            "single_call_exact": sum(1 for x in single if x["ollama"] == x["tokenizer"]),
            "single_call_max_abs_diff": max(
                (abs(x["ollama"] - x["tokenizer"]) for x in single), default=None
            ),
            "multi_call_records": len(items) - len(single),
            "note": "multi-call records sum several requests (JSON repair), not comparable",
        }
    return out


def v2_reproduction(benchmark_root: Path) -> dict[str, Any]:
    """Recomputed v2 contexts vs the contexts archived by FAZ 8B (first trial per case)."""
    db = _archive_db()
    first: dict[str, str] = {}
    for r in db.execute("select case_id, run_id from benchmark_trials order by planned_position"):
        path = VALIDATION_ARTIFACTS / str(r["run_id"]) / "analysis.json"
        if (
            r["run_id"]
            and r["case_id"] not in first
            and path.exists()
            and json.loads(path.read_text("utf-8")).get("context") is not None
        ):
            first[r["case_id"]] = r["run_id"]  # first trial whose context was archived
    rca = json.loads(RCA_CASES.read_text("utf-8"))
    bench = load_benchmark(benchmark_root)
    result: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="shpa-v2-repro-") as tmp:
        for case in sorted(bench.cases, key=lambda c: c.case_id):
            run_id = first.get(case.case_id)
            if run_id is None:
                continue
            archived = json.loads(
                (VALIDATION_ARTIFACTS / run_id / "analysis.json").read_text("utf-8")
            )["context"]
            _cls, context, _req = build_case_context(case, ContextBuilder(version="v2"), Path(tmp))

            def key(s: dict[str, Any]) -> tuple[Any, ...]:
                return (
                    s["path"],
                    s["start_line"],
                    s["end_line"],
                    hashlib.sha256(s["content"].encode()).hexdigest(),
                )

            same = [key(s) for s in archived["snippets"]] == [
                key(s.model_dump()) for s in context.snippets
            ]
            archived_context = RepositoryContext(
                snippets=[ContextSnippet(**s) for s in archived["snippets"]],
                omitted=[],
                total_chars=archived["total_chars"],
                estimated_tokens=archived["estimated_tokens"],
                budget_tokens=archived["budget_tokens"],
            )
            recomputed = coverage_metrics(_ranges(context), case_oracle(case))["line_coverage"]
            archived_cov = coverage_metrics(_ranges(archived_context), case_oracle(case))[
                "line_coverage"
            ]
            rca_cov = [
                v["touched_line_coverage"]
                for v in (rca.get(case.case_id, {}).get("context") or {})
                .get("reference_files", {})
                .values()
            ]
            result[case.case_id] = {
                "run_id": run_id,
                "snippets_identical": same,
                "line_coverage_recomputed": recomputed,
                "line_coverage_archived_context": archived_cov,
                "rca_per_file_coverage": rca_cov,
            }
    return result


def main() -> int:
    warnings.simplefilter("ignore")  # SyntaxWarnings of parsed benchmark sources
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--benchmark", action="append", required=True, type=Path)
    parser.add_argument("--versions", nargs="+", default=["v2", "v3"])
    parser.add_argument("--tokenizer-gguf", type=Path)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument(
        "--budget-tokens",
        type=int,
        default=None,
        help="context budget (default: ContextBudget().max_tokens, as in FAZ 8B)",
    )
    args = parser.parse_args()

    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    tokenizer = BpeTokenizer.from_gguf(args.tokenizer_gguf) if args.tokenizer_gguf else None
    budget = ContextBudget(max_tokens=args.budget_tokens) if args.budget_tokens else ContextBudget()
    meta: dict[str, Any] = {
        "format": EVAL_FORMAT,
        "versions": args.versions,
        "repeats": args.repeats,
        "budget_tokens": budget.max_tokens,
        "python": platform.python_version(),
        "platform": platform.platform(terse=True),
        "tokenizer": tokenizer.name if tokenizer else None,
        "tokenizer_vocab_sha256": tokenizer.vocab_sha256 if tokenizer else None,
        "tokenizer_source_file": args.tokenizer_gguf.name if args.tokenizer_gguf else None,
        "benchmarks": {},
    }
    if tokenizer is not None and (VALIDATION_ARCHIVE / "experiment.db").exists():
        _write(out / "tokenizer_check.json", tokenizer_check(tokenizer))
    rows_csv: list[list[Any]] = []
    for root in args.benchmark:
        bench = load_benchmark(root)
        name = root.name
        meta["benchmarks"][name] = {
            "name": bench.name,
            "version": bench.version,
            "sha256": bench.sha256,
        }
        results = [
            evaluate_case(
                case, args.versions, tokenizer=tokenizer, repeats=args.repeats, budget=budget
            )
            for case in sorted(bench.cases, key=lambda c: c.case_id)
            if case.meta.supported
        ]
        _write(out / f"cases_{name}.json", results)
        _write(out / f"summary_{name}.json", summarize(results, args.versions))
        for r in results:
            for version in args.versions:
                e = r["versions"][version]
                c = e["coverage"]
                rows_csv.append(
                    [
                        name,
                        r["case_id"],
                        version,
                        e["category"],
                        e["pipeline_builds_context"],
                        c["file_recall"],
                        c["line_coverage"],
                        c["any_touched_line"],
                        c["all_touched_lines"],
                        c["symbol_complete_share"],
                        c["all_symbols_complete"],
                        e["composition"]["unnecessary_share"],
                        len(e["composition"]["non_reference_production_files"]),
                        e["budget"]["estimated_tokens_chars4"],
                        e["budget"]["exact_tokens"],
                        e["budget"]["silent_truncations"],
                        e["budget"]["dropped_ranges"],
                        e["analysis_prompt_tokens"],
                        e["latency_ms"],
                        e["patch_A1"]["line_coverage"],
                        e["patch_A1"]["all_symbols_complete"],
                        e["patch_A0"]["line_coverage"],
                        e["patch_A1"]["tokens"],
                    ]
                )
        if name == "validation-v1" and (VALIDATION_ARCHIVE / "experiment.db").exists():
            _write(out / "v2_reproduction.json", v2_reproduction(root))
    with (out / "cases.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(
            [
                "benchmark",
                "case",
                "version",
                "category",
                "pipeline_builds_context",
                "file_recall",
                "line_coverage",
                "any_touched_line",
                "all_touched_lines",
                "symbol_complete_share",
                "all_symbols_complete",
                "unnecessary_share",
                "non_reference_production_files",
                "estimated_tokens_chars4",
                "exact_tokens",
                "silent_truncations",
                "dropped_ranges",
                "analysis_prompt_tokens",
                "latency_ms",
                "patch_A1_line_coverage",
                "patch_A1_all_symbols_complete",
                "patch_A0_line_coverage",
                "patch_A1_tokens",
            ]
        )
        writer.writerows(rows_csv)
    _write(out / "meta.json", meta)
    print(json.dumps(meta["benchmarks"], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
