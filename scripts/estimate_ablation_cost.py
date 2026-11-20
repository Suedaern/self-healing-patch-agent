"""Duration estimate for the SHPA-v2 pilot and ablation options (FAZ 8C-2A; no LLM call).

Model (all inputs read from frozen archives and the new benchmark; nothing else assumed):

* base trial time per model = mean ``duration_ms`` of the FAZ 8B trials (validation-v1-1,
  same models, strategy, Docker runner and machine);
* + model reload per trial (``llm_reset: unload_before_trial``) = mean ``load_ms`` of the FAZ 8B
  model switches of that model;
* + test-time difference = (mean buggy-version test time of the new cases - that of the FAZ 8B
  cases) x mean test runs per trial in FAZ 8B (baseline + patched runs);
* unsupported cases: a share ``--unsupported-llm-share`` reaches the model (default 0.5, i.e.
  half are stopped by the classifier without an LLM call); those cost a full trial, the others
  the measured classifier-stop time (~1 s, rounded up to 5 s).

The estimate is a central value with a range: low uses the FAZ 7D-2 trial means (shorter
prompts), high uses the FAZ 8B 90th percentiles. Wall time adds 10 % for warm-ups, model
isolation and pauses. It is NOT a measurement; the pilot exists to replace it.

Usage: python scripts/estimate_ablation_cost.py --benchmark benchmark/validation-v2 --out <json>
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from statistics import mean
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
B8 = ROOT / "experiments" / "archive" / "validation-v1-1"
D7 = ROOT / "experiments" / "archive" / "model-comparison-v1-1"
MODELS = ("qwen2.5-3b", "qwen2.5-7b")


def _db(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(
        f"file:{(path / 'experiment.db').as_posix()}?mode=ro&immutable=1", uri=True
    )


def trial_seconds(path: Path) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for model in MODELS:
        values = sorted(
            r[0] / 1000
            for r in _db(path).execute(
                "select duration_ms from benchmark_trials where model_key=? and duration_ms is not "
                "null",
                (model,),
            )
        )
        out[model] = {
            "n": len(values),
            "mean": mean(values),
            "p90": values[max(0, int(0.9 * len(values)) - 1)],
        }
    return out


def load_seconds() -> dict[str, float]:
    env = json.loads(_db(B8).execute("select environment from experiment_runs").fetchone()[0])
    loads: dict[str, list[float]] = {}
    for switch in env.get("model_switches", []):
        if switch.get("load_ms"):
            loads.setdefault(switch["model_key"], []).append(switch["load_ms"] / 1000)
    return {m: mean(v) for m, v in loads.items()}


def tests_per_trial() -> float:
    db = _db(B8)
    runs = db.execute("select count(*) from test_records").fetchone()[0]
    trials = db.execute(
        "select count(*) from benchmark_trials where run_id is not null"
    ).fetchone()[0]
    return float(runs) / float(trials)


def baseline_seconds(benchmark: Path) -> tuple[float, int, int]:
    durations, supported, unsupported = [], 0, 0
    for prov in sorted((benchmark / "cases").glob("*/provenance.json")):
        data = json.loads(prov.read_text("utf-8"))
        checks = data["execution_checks"]
        b = checks.get("baseline_1", {})
        if "duration_s" in b:
            durations.append(b["duration_s"])
        elif "duration_ms" in b:
            durations.append(b["duration_ms"] / 1000)
        meta = (prov.parent / "case.yaml").read_text("utf-8")
        if "supported: true" in meta:
            supported += 1
        else:
            unsupported += 1
    return (mean(durations) if durations else 0.0), supported, unsupported


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", type=Path, required=True)
    parser.add_argument("--pilot-cases", type=int, default=4)
    parser.add_argument("--unsupported-llm-share", type=float, default=0.5)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    b8, d7 = trial_seconds(B8), trial_seconds(D7)
    loads = load_seconds()
    runs = tests_per_trial()
    old_base, _, _ = baseline_seconds(ROOT / "benchmark" / "validation-v1")
    new_base, n_sup, n_uns = baseline_seconds(args.benchmark)
    delta = (new_base - old_base) * runs

    def per_trial(model: str, which: str) -> float:
        base = {"low": d7[model]["mean"], "central": b8[model]["mean"], "high": b8[model]["p90"]}[
            which
        ]
        return base + loads.get(model, 0.0) + max(0.0, delta)

    def option(cases: int, unsupported: int, reps: int, arms: int = 3) -> dict[str, Any]:
        out: dict[str, Any] = {
            "supported_cases": cases,
            "unsupported_cases": unsupported,
            "repetitions": reps,
            "arms": arms,
            "trials": (cases + unsupported) * reps * arms * len(MODELS),
        }
        for which in ("low", "central", "high"):
            seconds = 0.0
            per_model = {}
            for model in MODELS:
                full = per_trial(model, which)
                uns = args.unsupported_llm_share * full + (1 - args.unsupported_llm_share) * 5
                s = (cases * full + unsupported * uns) * reps * arms
                per_model[model] = round(s / 3600 * 1.1, 1)
                seconds += s
            out[f"{which}_hours"] = round(seconds / 3600 * 1.1, 1)
            out[f"{which}_hours_per_model"] = per_model
        return out

    result = {
        "inputs": {
            "faz8b_trial_seconds": b8,
            "faz7d2_trial_seconds": d7,
            "model_load_seconds": loads,
            "test_runs_per_trial_faz8b": round(runs, 2),
            "baseline_test_seconds_faz8b_cases": round(old_base, 2),
            "baseline_test_seconds_new_cases": round(new_base, 2),
            "added_test_seconds_per_trial": round(max(0.0, delta), 1),
            "new_benchmark": {"supported": n_sup, "unsupported": n_uns},
            "unsupported_llm_share_assumed": args.unsupported_llm_share,
            "wall_overhead": 0.10,
        },
        "options": {
            "pilot (dev cases, 1 rep, 3 arms)": option(args.pilot_cases, 1, 1),
            "medium (all cases, 1 rep, 3 arms)": option(n_sup, n_uns, 1),
            "full ablation (all cases, 3 reps, 3 arms)": option(n_sup, n_uns, 3),
        },
        "note": "Estimate, not a measurement; the pilot measures the real per-trial time of the "
        "three arms. 7B dominates the cost (FAZ 8B mean 441 s vs 74 s per trial).",
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(result["options"], indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
