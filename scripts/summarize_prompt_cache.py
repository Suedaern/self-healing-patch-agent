"""Summarise prompt-cache diagnostic runs (read-only).

    python scripts/summarize_prompt_cache.py data/diagnostics/prompt-cache-v1-1 \
        data/diagnostics/prompt-cache-v1-2 --output summary.json

Per call the *inferred* cache state is derived from Ollama's own timings, never from
assumptions: ``cold_load`` (model not loaded before the call), ``full_prefix_cached``
(prompt evaluation < 500 ms for > 1000 input tokens) or ``recomputed`` (everything else; may
still reuse a shared prefix such as the common system prompt). These labels describe
correlates; they do not prove a mechanism.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from itertools import combinations
from pathlib import Path
from typing import Any


def state(call: dict[str, Any]) -> str:
    if call["loaded_before"].get("loaded") is False:
        return "cold_load"
    if (call["prompt_eval_ms"] or 0) < 500 and (call["input_tokens"] or 0) > 1000:
        return "full_prefix_cached"
    return "recomputed"


def summarize(runs: list[Path]) -> dict[str, Any]:
    calls: list[dict[str, Any]] = []
    for number, run in enumerate(runs, start=1):  # runs labelled by argument order
        for line in (run / "calls.jsonl").read_text("utf-8").splitlines():
            record = json.loads(line)
            if record["op"] == "call":
                record["run"] = str(number)
                record["state"] = state(record)
                calls.append(record)
    by_input: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for call in calls:
        by_input[call["input_sha256"]].append(call)
    pairs = differing = 0
    per_prompt = {}
    for digest, group in by_input.items():
        for a, b in combinations(group, 2):
            pairs += 1
            differing += a["output_sha256"] != b["output_sha256"]
        outputs: dict[str, list[str]] = defaultdict(list)
        for call in group:
            outputs[call["output_sha256"][:12]].append(
                f"{call['run']}:{call['call']}:{call['state']}"
            )
        per_prompt[group[0]["prompt"]] = {
            "input_sha256": digest,
            "calls": len(group),
            "distinct_outputs": len(outputs),
            "outputs": dict(outputs),
        }
    # Within one inferred state AND one identical preceding call history: did outputs repeat?
    return {
        "runs": [run.name for run in runs],
        "calls": len(calls),
        "errors": sum(1 for c in calls if c["error"]),
        "inputs_matching_pilot": sum(1 for c in calls if c["matches_pilot_input"]),
        "identical_input_pairs": pairs,
        "identical_input_pairs_with_different_output": differing,
        "share_different": round(differing / pairs, 4) if pairs else None,
        "per_prompt": per_prompt,
        "state_counts": {
            s: sum(1 for c in calls if c["state"] == s)
            for s in ("cold_load", "full_prefix_cached", "recomputed")
        },
        "sequence": [
            {
                "run": c["run"],
                "call": c["call"],
                "prompt": c["prompt"],
                "state": c["state"],
                "output": c["output_sha256"][:12],
                "prompt_eval_ms": c["prompt_eval_ms"],
                "load_ms": c["load_ms"],
                "eval_ms": c["eval_ms"],
                "input_tokens": c["input_tokens"],
                "output_tokens": c["output_tokens"],
            }
            for c in calls
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Summarise prompt-cache diagnostics.")
    parser.add_argument("runs", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)
    text = json.dumps(summarize(args.runs), indent=2) + "\n"
    if args.output:
        args.output.write_bytes(text.encode("utf-8"))
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
