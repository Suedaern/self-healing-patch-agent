"""Estimate the wall-clock time of a strategy experiment from a finished experiment's trials.

    python scripts/estimate_experiment_cost.py \
        --trials experiments/archive/feedback-ablation-v2-1/trials.csv \
        --cases 49 --repetitions 3 --output experiments/measurements/cost-estimate.json

Model (documented in docs/experimental-protocol.md, section 12.7):

* ``single`` and ``retry_with_feedback`` use the measured mean trial time of the source
  experiment's ``single`` / ``feedback`` trials;
* the ~2 s connection overhead per LLM call is removed for the "fixed connection" variant
  (client latency minus Ollama's own total, per trial; the measured fresh 127.0.0.1
  connection cost is added back per call);
* ``retry_no_feedback`` has never run: its central estimate is the ``feedback`` time per case
  (same budget; failing cases use all attempts), its lower bound the ``single`` time plus,
  for every extra attempt the feedback run needed, one median patch call without a test run
  (e.g. duplicate patches are rejected before testing).

All inputs are read from the CSV; nothing is assumed beyond the stated model.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean, median
from typing import Any

FIXED_CONNECTION_MS = 1.5  # measured fresh 127.0.0.1 connection (median), see probe file


def _int(value: str) -> int | None:
    return int(float(value)) if value not in ("", None) else None


def load(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8", newline="") as handle:
        rows = [r for r in csv.DictReader(handle) if r["supported"] == "True"]
    out = []
    for r in rows:
        calls = _int(r["llm_calls"]) or 0
        latency, provider = _int(r["llm_latency_ms"]), _int(r["llm_provider_total_ms"])
        overhead = (latency - provider) if latency is not None and provider is not None else None
        out.append(
            {
                "case_id": r["case_id"],
                "strategy": r["feedback"],
                "trial_ms": _int(r["trial_ms"]) or 0,
                "calls": calls,
                "overhead_ms": overhead,
                "provider_ms": provider,
                "attempts": _int(r["attempts_used"]) or 0,
                "patch_steps": _int(r["patch_steps"]) or 0,
            }
        )
    return out


def fixed_ms(row: dict[str, Any]) -> float:
    overhead = row["overhead_ms"]
    if overhead is None:
        return float(row["trial_ms"])
    return float(row["trial_ms"] - overhead + FIXED_CONNECTION_MS * row["calls"])


def estimate(rows: list[dict[str, Any]], cases: int, repetitions: int) -> dict[str, Any]:
    by: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for r in rows:
        by[r["strategy"]][r["case_id"]] = r
    single, feedback = by["single"], by["feedback"]
    shared = sorted(set(single) & set(feedback))
    overheads = [r["overhead_ms"] / r["calls"] for r in rows if r["overhead_ms"] and r["calls"]]
    per_call_overhead = median(overheads) if overheads else None
    # model time per LLM call (Ollama total_duration / calls), i.e. without connection overhead
    patch_call_ms = median(
        r["provider_ms"] / r["calls"] for r in rows if r["calls"] and r["provider_ms"]
    )

    def per_trial(values: list[float]) -> float:
        return mean(values) / 1000

    variants: dict[str, Any] = {}
    for label, time_of in (
        ("as_measured", lambda r: float(r["trial_ms"])),
        ("fixed_connection", fixed_ms),
    ):
        a = per_trial([time_of(single[c]) for c in shared])
        c_ = per_trial([time_of(feedback[c]) for c in shared])
        b_low = per_trial(
            [
                time_of(single[c]) + max(0, feedback[c]["attempts"] - 1) * patch_call_ms
                for c in shared
            ]
        )
        runs = cases * repetitions
        totals = {
            "single": a * runs,
            "retry_no_feedback": c_ * runs,
            "retry_with_feedback": c_ * runs,
        }
        low_total = (a + b_low + c_) * runs
        variants[label] = {
            "seconds_per_trial": {
                "single": round(a, 1),
                "retry_no_feedback_central": round(c_, 1),
                "retry_no_feedback_lower": round(b_low, 1),
                "retry_with_feedback": round(c_, 1),
            },
            "trials_per_strategy": runs,
            "total_hours_central": round(sum(totals.values()) / 3600, 2),
            "total_hours_lower": round(low_total / 3600, 2),
        }
    return {
        "source_trials": len(rows),
        "paired_cases": len(shared),
        "median_client_overhead_per_call_ms": round(per_call_overhead, 1)
        if per_call_overhead
        else None,
        "median_ms_per_llm_call_without_overhead": round(patch_call_ms, 1),
        "matrix": {"cases": cases, "strategies": 3, "repetitions": repetitions},
        "variants": variants,
        "not_included": "warm-up (~6 s per session), report writing, interruptions/resume",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Estimate strategy-experiment duration.")
    parser.add_argument("--trials", type=Path, required=True)
    parser.add_argument("--cases", type=int, default=49)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)
    result = {
        "source": args.trials.as_posix(),
        **estimate(load(args.trials), args.cases, args.repetitions),
    }
    text = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(text.encode("utf-8"))
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
