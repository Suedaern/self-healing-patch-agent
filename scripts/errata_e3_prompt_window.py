"""Errata E3 data for validation-v1-1: analysis prompt size vs the model context window.

Read-only: the archive database is opened with ``mode=ro&immutable=1``; the run artifacts
(``data/benchmarks/validation-v1-1/runs/artifacts``, listed with SHA-256 in the FAZ 8C-0 audit)
are only read. No LLM call. The exact Qwen2 tokenizer is read from a local GGUF file.

Usage (project root):
    python scripts/errata_e3_prompt_window.py --tokenizer-gguf <gguf> --out <dir>
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.token_counter import BpeTokenizer, chat_prompt_text  # noqa: E402

ARCHIVE = ROOT / "experiments" / "archive" / "validation-v1-1"
ARTIFACTS = ROOT / "data" / "benchmarks" / "validation-v1-1" / "runs" / "artifacts"
NUM_CTX = 8192
OUTPUT_RESERVE = 2048


def rows(tokenizer: BpeTokenizer) -> list[dict[str, Any]]:
    db = sqlite3.connect(
        f"file:{(ARCHIVE / 'experiment.db').as_posix()}?mode=ro&immutable=1", uri=True
    )
    db.row_factory = sqlite3.Row
    out: list[dict[str, Any]] = []
    query = (
        "select t.planned_position, t.model_key, t.case_id, a.run_id, a.outcome, a.error_code,"
        " a.llm_calls, a.json_attempts, a.input_tokens from analysis_records a"
        " join benchmark_trials t on t.run_id = a.run_id order by t.planned_position"
    )
    for r in db.execute(query):
        artifact = ARTIFACTS / r["run_id"] / "analysis_prompt.json"
        if not artifact.exists():
            continue
        prompt = json.loads(artifact.read_text("utf-8"))
        tokens = tokenizer.count(chat_prompt_text(prompt["system"], prompt["user"]))
        single_success = r["llm_calls"] == 1 and r["outcome"] == "SUCCESS"
        out.append(
            {
                "position": r["planned_position"],
                "model": r["model_key"],
                "case": r["case_id"],
                "prompt_tokens": tokens,
                "over_num_ctx": tokens > NUM_CTX,
                "over_prompt_limit": tokens > NUM_CTX - OUTPUT_RESERVE,
                "llm_calls": r["llm_calls"],
                "outcome": r["outcome"],
                "error_code": r["error_code"],
                "ollama_input_tokens": r["input_tokens"],
                "single_call_success": single_success,
            }
        )
    return out


def summary(items: list[dict[str, Any]]) -> dict[str, Any]:
    over = [x for x in items if x["over_num_ctx"]]
    under = [x for x in items if not x["over_num_ctx"]]

    def kinds(group: list[dict[str, Any]]) -> dict[str, int]:
        counter: Counter[str] = Counter()
        for x in group:
            if x["llm_calls"] == 0:
                counter["no completed call (output truncated)"] += 1
            elif x["llm_calls"] > 1:
                counter[f"json repair needed -> {x['error_code'] or x['outcome']}"] += 1
            else:
                counter[f"single call -> {x['error_code'] or x['outcome']}"] += 1
        return dict(sorted(counter.items()))

    return {
        "num_ctx": NUM_CTX,
        "output_reserve": OUTPUT_RESERVE,
        "analysis_prompts": len(items),
        "over_num_ctx": len(over),
        "over_prompt_limit": sum(1 for x in items if x["over_prompt_limit"]),
        "max_prompt_tokens": max(x["prompt_tokens"] for x in items),
        "cases_over_num_ctx": dict(sorted(Counter(x["case"] for x in over).items())),
        "over_num_ctx_outcomes": kinds(over),
        "over_num_ctx_single_call_success": sum(x["single_call_success"] for x in over),
        "within_num_ctx": len(under),
        "within_num_ctx_outcomes": kinds(under),
        "within_num_ctx_single_call_success": sum(x["single_call_success"] for x in under),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tokenizer-gguf", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    tokenizer = BpeTokenizer.from_gguf(args.tokenizer_gguf)
    items = rows(tokenizer)
    args.out.mkdir(parents=True, exist_ok=True)
    data = {
        "tokenizer": tokenizer.name,
        "tokenizer_vocab_sha256": tokenizer.vocab_sha256,
        "summary": summary(items),
        "prompts": items,
    }
    (args.out / "e3_prompt_window.json").write_text(
        json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    print(json.dumps(data["summary"], indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
