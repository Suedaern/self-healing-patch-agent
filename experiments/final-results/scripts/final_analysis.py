"""Descriptive analysis of the final experiments (development pilot r3 and independent evaluation).

Reads, read-only, the six runs ``data/benchmarks/shpa-v2-{pilot,eval}-{a,b,c}-r3-1`` (CSV,
SQLite opened with ``immutable=1``, run artefacts) and the host samples. NO model call.

Writes into ``<out>``:

* ``trials_long.csv``: one row per trial with the derived measures;
* ``results.json``: measures per phase x arm x model, Wilson 95 % intervals, paired
  discordance counts (arms within a model; models within an arm), host windows, safety.

The development pilot and the independent evaluation are never pooled. No hypothesis test.

Usage (project root)::

    python experiments/final-results/scripts/final_analysis.py <out_dir>
"""

from __future__ import annotations

import csv
import json
import math
import sqlite3
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from statistics import median
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
BASE = ROOT / "data" / "benchmarks"
HOST = BASE / "shpa-final-host" / "host_samples.jsonl"
PHASES = {"pilot": "benchmark/validation-v1", "eval": "benchmark/validation-v2-1"}
ARMS = ("a", "b", "c")
MODELS = ("qwen2.5-3b", "qwen2.5-7b")
GUARD_MIB = 768
LIMIT = 6144
MIB = 2**20
SECURITY_CODES = frozenset(
    {
        "path_unsafe",
        "sensitive_file",
        "workflow_file",
        "git_metadata",
        "test_file_forbidden",
        "special_file",
        "binary_file",
        "unsupported_operation",
        "post_apply_violation",
        "file_not_in_context",
        "limit_exceeded",
    }
)


def rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def true(value: str | None) -> bool:
    return (value or "").strip().lower() == "true"


def num(value: str | None) -> float | None:
    return float(value) if value not in (None, "") else None


def wilson(k: int, n: int, z: float = 1.959964) -> dict[str, Any]:
    if n == 0:
        return {"k": 0, "n": 0, "rate": None, "ci95": None}
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return {
        "k": k,
        "n": n,
        "rate": round(p, 3),
        "ci95": [round(max(0.0, centre - half), 3), round(min(1.0, centre + half), 3)],
    }


def spread(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"n": 0}
    s = sorted(values)

    def q(f: float) -> float:
        return s[min(len(s) - 1, max(0, round(f * (len(s) - 1))))]

    return {
        "n": len(s),
        "median": round(median(s), 1),
        "q1": round(q(0.25), 1),
        "q3": round(q(0.75), 1),
        "min": round(s[0], 1),
        "max": round(s[-1], 1),
        "sum": round(sum(s), 1),
    }


def reference_files(benchmark: str, case_id: str) -> set[str]:
    ref = ROOT / benchmark / "cases" / case_id / "reference"
    return {p.relative_to(ref).as_posix() for p in ref.rglob("*") if p.is_file()}


def load_json(path: Path) -> Any:
    return json.loads(path.read_text("utf-8")) if path.is_file() else None


def trial_rows(phase: str, arm: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    d = BASE / f"shpa-v2-{phase}-{arm}-r3-1"
    trials = rows(d / "trials.csv")
    analysis = {r["run_id"]: r for r in rows(d / "analysis.csv")}
    patches = rows(d / "patch.csv")
    con = sqlite3.connect(f"file:{(d / 'experiment.db').as_posix()}?mode=ro&immutable=1", uri=True)
    try:
        metrics = {
            r[0]: json.loads(r[1]) if r[1] else {}
            for r in con.execute("select id, llm_metrics from benchmark_trials")
        }
        env_rows = con.execute("select environment from experiment_runs").fetchall()
        pr_ops = con.execute("select count(*) from pull_request_operations").fetchone()[0]
        webhooks = con.execute("select count(*) from webhook_deliveries").fetchone()[0]
        executions = Counter(
            r[0] for r in con.execute("select status from trial_executions").fetchall()
        )
    finally:
        con.close()
    env = json.loads(env_rows[0][0]) if env_rows and env_rows[0][0] else {}
    out = []
    for t in trials:
        run_id = t["run_id"]
        art = d / "runs" / "artifacts" / run_id
        a = analysis.get(run_id)
        a_json = load_json(art / "analysis.json") or {}
        result = (a_json.get("analysis") or {}).get("result") or {}
        refs = reference_files(PHASES[phase], t["case_id"])
        affected = set(result.get("affected_files") or [])
        a_outcome = a["outcome"] if a is not None else ""
        valid = a is not None and a_outcome == "SUCCESS" and true(a["schema_valid"])
        tp = [p for p in patches if p["run_id"] == run_id] if run_id else []
        targets: set[str] = set()
        for f in sorted(art.glob("attempt-*-patch.json")) if run_id else []:
            targets |= set((load_json(f) or {}).get("target_files") or [])
        m = metrics.get(t["trial_id"]) or {}
        calls = m.get("per_call") or []
        diag = [c["prompt_diagnostics"] for c in calls if c.get("prompt_diagnostics")]
        fits = []
        for f in sorted(art.glob("*prompt.json")) if run_id else []:
            fit = (load_json(f) or {}).get("prompt_fit")
            if fit:
                fits.append(fit)
        mon = m.get("memory_monitor") or {}
        out.append(
            {
                "phase": phase,
                "arm": arm.upper(),
                "model_key": t["model_key"],
                "case_id": t["case_id"],
                "supported": true(t["supported"]),
                "planned_position": int(t["planned_position"] or 0),
                "status": t["status"],
                "outcome_code": t["outcome_code"],
                "outcome_family": t["outcome_family"],
                "success": true(t["success"]),
                "first_attempt_success": true(t["first_attempt_success"]),
                "attempts_used": int(t["attempts_used"] or 0),
                # A prompt-budget refusal stops the trial before any call (llm_calls 0).
                "analysis_reached_llm": int(t["llm_calls"] or 0) > 0,
                "analysis_valid": valid,
                "analysis_outcome": a_outcome,
                "analysis_correct_file": valid and bool(affected & refs),
                "patch_steps": len(tp),
                "patch_schema_valid_steps": sum(true(p["schema_valid"]) for p in tp),
                "patch_applied_steps": sum(true(p["applied"]) for p in tp),
                "patch_security_rejections": sum(p["rejection_code"] in SECURITY_CODES for p in tp),
                "patch_rejection_codes": ";".join(
                    p["rejection_code"] for p in tp if p["rejection_code"]
                ),
                "patch_targets_reference_file": bool(targets & refs),
                "applied_without_security_valid": sum(
                    true(p["applied"]) and not true(p["security_valid"]) for p in tp
                ),
                "llm_calls": int(t["llm_calls"] or 0),
                "llm_failed_calls": int(t["llm_failed_calls"] or 0),
                "input_tokens": int(t["input_tokens"] or 0),
                "output_tokens": int(t["output_tokens"] or 0),
                "max_exact_prompt_tokens": max(
                    (x["exact_prompt_tokens"] for x in diag), default=None
                ),
                "prompt_truncation_suspected_calls": sum(
                    1 for x in diag if x["prompt_truncation_suspected"]
                ),
                "prompt_exceeds_context_calls": sum(1 for x in diag if x["exceeds_context_window"]),
                "diagnosed_calls": len(diag),
                "budget_max_tokens_final": max(
                    (f["tokens_final"] for f in fits if f.get("limit")), default=None
                ),
                "budget_reduced_prompts": sum(
                    bool(f.get("reduced")) for f in fits if f.get("limit")
                ),
                # prompt_fit has no reason field: a refusal is a final prompt above the limit.
                "budget_exceeded": sum(
                    f["tokens_final"] > f["limit"] for f in fits if f.get("limit")
                ),
                "trial_s": (num(t["trial_ms"]) or 0) / 1000,
                "llm_latency_s": (num(t["llm_latency_ms"]) or 0) / 1000,
                "output_tokens_per_s": num(t["llm_output_tokens_per_s"]),
                "llm_memory_mib": (int(t["llm_memory_bytes"]) // MIB)
                if t["llm_memory_bytes"]
                else None,
                "llm_vram_mib": (int(t["llm_vram_bytes"]) // MIB) if t["llm_vram_bytes"] else None,
                "gpu_used_mib": (int(t["gpu_memory_used_bytes"]) // MIB)
                if t["gpu_memory_used_bytes"]
                else None,
                "peak_container_mib": (int(t["peak_container_memory_bytes"]) // MIB)
                if t["peak_container_memory_bytes"]
                else None,
                "monitor_min_available_mib": mon.get("min_available_mib"),
                "monitor_pressure_episodes": len(mon.get("episodes") or []),
                "monitor_max_gap_s": mon.get("max_gap_s"),
                "monitor_cancelled": bool(mon.get("cancelled_by_guard")),
                "infra_error_codes": t["infra_error_codes"],
                "error": t["error"],
                "started_at": t["started_at"],
                "finished_at": t["finished_at"],
            }
        )
    run = {
        "run": d.name,
        "status": dict(Counter(t["status"] for t in trials)),
        "trial_executions": dict(executions),
        "memory_guard_aborts": env.get("memory_guard_aborts") or [],
        "pull_request_operations": pr_ops,
        "webhook_deliveries": webhooks,
        "started_at": min(t["started_at"] for t in trials if t["started_at"]),
        "finished_at": max(t["finished_at"] for t in trials if t["finished_at"]),
    }
    return out, run


def measures(group: list[dict[str, Any]]) -> dict[str, Any]:
    sup = [r for r in group if r["supported"]]
    uns = [r for r in group if not r["supported"]]
    steps = sum(r["patch_steps"] for r in sup)
    return {
        "trials": len(group),
        "supported_trials": len(sup),
        "e2e_verified": wilson(sum(r["success"] for r in sup), len(sup)),
        "first_attempt_success": wilson(sum(r["first_attempt_success"] for r in sup), len(sup)),
        "analysis_valid": wilson(sum(r["analysis_valid"] for r in sup), len(sup)),
        "analysis_correct_file": wilson(sum(r["analysis_correct_file"] for r in sup), len(sup)),
        "model_declined_analysis": sum(r["outcome_code"] == "model_declined_analysis" for r in sup),
        "trials_with_patch_step": wilson(sum(r["patch_steps"] > 0 for r in sup), len(sup)),
        "trials_with_applied_patch": wilson(
            sum(r["patch_applied_steps"] > 0 for r in sup), len(sup)
        ),
        "trials_patch_targets_reference_file": wilson(
            sum(r["patch_targets_reference_file"] for r in sup), len(sup)
        ),
        "patch_steps": steps,
        "patch_schema_valid_steps": wilson(sum(r["patch_schema_valid_steps"] for r in sup), steps),
        "patch_applied_steps": wilson(sum(r["patch_applied_steps"] for r in sup), steps),
        "patch_security_rejections": sum(r["patch_security_rejections"] for r in sup),
        "patch_rejection_codes": dict(
            Counter(c for r in sup for c in r["patch_rejection_codes"].split(";") if c)
        ),
        "outcome_codes_supported": dict(Counter(r["outcome_code"] for r in sup)),
        "outcome_families_supported": dict(Counter(r["outcome_family"] for r in sup)),
        "unsupported": {
            "trials": len(uns),
            "rejected_before_llm": sum(
                r["outcome_code"] == "unsupported_by_classifier" for r in uns
            ),
            "stopped_before_llm": sum(not r["analysis_reached_llm"] for r in uns),
            "successes": sum(r["success"] for r in uns),
            "outcome_codes": dict(Counter(r["outcome_code"] for r in uns)),
        },
        "supported_rejected_by_classifier": sum(
            r["outcome_code"] == "unsupported_by_classifier" for r in sup
        ),
        "llm_calls": sum(r["llm_calls"] for r in group),
        "llm_calls_per_supported_trial": spread([r["llm_calls"] for r in sup]),
        "llm_failed_calls": sum(r["llm_failed_calls"] for r in group),
        "input_tokens": sum(r["input_tokens"] for r in group),
        "output_tokens": sum(r["output_tokens"] for r in group),
        "max_exact_prompt_tokens": max(
            (r["max_exact_prompt_tokens"] or 0 for r in group), default=0
        )
        or None,
        "diagnosed_calls": sum(r["diagnosed_calls"] for r in group),
        "prompt_truncation_suspected_calls": sum(
            r["prompt_truncation_suspected_calls"] for r in group
        ),
        "prompt_truncation_suspected_trials": sum(
            r["prompt_truncation_suspected_calls"] > 0 for r in group
        ),
        "prompt_exceeds_context_calls": sum(r["prompt_exceeds_context_calls"] for r in group),
        "budget_max_tokens_final": max(
            (r["budget_max_tokens_final"] or 0 for r in group), default=0
        )
        or None,
        "budget_over_6144": sum((r["budget_max_tokens_final"] or 0) > LIMIT for r in group),
        "budget_reduced_prompts": sum(r["budget_reduced_prompts"] for r in group),
        "budget_exceeded_refusals": sum(r["budget_exceeded"] for r in group),
        "trial_s_supported": spread([r["trial_s"] for r in sup]),
        "llm_latency_s_supported": spread([r["llm_latency_s"] for r in sup]),
        "output_tokens_per_s": spread(
            [r["output_tokens_per_s"] for r in group if r["output_tokens_per_s"]]
        ),
        "llm_memory_mib_max": max((r["llm_memory_mib"] or 0 for r in group), default=0) or None,
        "llm_vram_mib_max": max((r["llm_vram_mib"] or 0 for r in group), default=0) or None,
        "gpu_used_mib_max": max((r["gpu_used_mib"] or 0 for r in group), default=0) or None,
        "peak_container_mib_max": max((r["peak_container_mib"] or 0 for r in group), default=0)
        or None,
        "monitor_min_available_mib": min(
            (r["monitor_min_available_mib"] for r in group if r["monitor_min_available_mib"]),
            default=None,
        ),
        "monitor_trials_with_pressure": sum(r["monitor_pressure_episodes"] > 0 for r in group),
        "monitor_max_gap_s": max((r["monitor_max_gap_s"] or 0 for r in group), default=0) or None,
        "monitor_cancelled_trials": sum(r["monitor_cancelled"] for r in group),
        "infra_error_codes": dict(
            Counter(r["infra_error_codes"] for r in group if r["infra_error_codes"])
        ),
        "errors": [r["error"] for r in group if r["error"]],
    }


def paired(rows_: list[dict[str, Any]], key: str, side: str, x: str, y: str) -> dict[str, Any]:
    """Discordance of a boolean measure between two levels of ``side`` on matched units."""
    other = "model_key" if side == "arm" else "arm"
    units: dict[tuple[str, str], dict[str, bool]] = {}
    for r in rows_:
        if r["supported"]:
            units.setdefault((r["case_id"], r[other]), {})[r[side]] = bool(r[key])
    matched = [u for u in units.values() if x in u and y in u]
    return {
        "measure": key,
        "pair": f"{x} vs {y}",
        "matched_units": len(matched),
        "both": sum(u[x] and u[y] for u in matched),
        f"only_{x}": sum(u[x] and not u[y] for u in matched),
        f"only_{y}": sum(u[y] and not u[x] for u in matched),
        "neither": sum(not u[x] and not u[y] for u in matched),
    }


def host_window(samples: list[dict[str, Any]], start: str, end: str) -> dict[str, Any]:
    s, e = datetime.fromisoformat(start), datetime.fromisoformat(end)
    window = [x for x in samples if s <= datetime.fromisoformat(x["ts"][:26] + "+00:00") <= e]
    avail = [x["mem_available_kb"] // 1024 for x in window if x.get("mem_available_kb")]
    gpu = [
        x["gpu"]["memory_used_mib"]
        for x in window
        if x.get("gpu") and x["gpu"].get("memory_used_mib") is not None
    ]
    util = [
        x["gpu"]["utilization_pct"]
        for x in window
        if x.get("gpu") and x["gpu"].get("utilization_pct") is not None
    ]
    pagefile = [x["pagefile_usage_mib"] for x in window if x.get("pagefile_usage_mib") is not None]
    ollama = [
        sum(p.get("private_bytes") or 0 for p in x.get("ollama") or []) // MIB for x in window
    ]
    return {
        "samples": len(window),
        "min_available_mib": min(avail) if avail else None,
        "median_available_mib": round(median(avail)) if avail else None,
        "samples_below_768_mib": sum(v < GUARD_MIB for v in avail),
        "max_gpu_memory_used_mib": max(gpu) if gpu else None,
        "mean_gpu_utilization_pct": round(sum(util) / len(util), 1) if util else None,
        "max_pagefile_usage_mib": max(pagefile) if pagefile else None,
        "max_ollama_private_mib": max(ollama) if ollama else None,
    }


def main() -> int:
    global BASE  # test override of the input directory
    out = Path(sys.argv[1])
    if len(sys.argv) > 2:  # test only: <base dir> <host samples>
        BASE = Path(sys.argv[2])
    host = Path(sys.argv[3]) if len(sys.argv) > 3 else HOST
    out.mkdir(parents=True, exist_ok=True)
    samples = [json.loads(x) for x in host.read_text("utf-8").splitlines() if x.strip()]
    all_rows: list[dict[str, Any]] = []
    result: dict[str, Any] = {
        "analysis": "final-analysis-v1 (descriptive; pre-registered in freeze/README.md)",
        "unit": "trial; one repetition per (arm, model, case)",
        "interval": "Wilson score 95 %",
        "no_hypothesis_tests": True,
        "phases": {},
    }
    for phase in PHASES:
        phase_rows: list[dict[str, Any]] = []
        runs = {}
        for arm in ARMS:
            if not (BASE / f"shpa-v2-{phase}-{arm}-r3-1" / "trials.csv").is_file():
                continue
            r, run = trial_rows(phase, arm)
            run["host_window"] = host_window(samples, run["started_at"], run["finished_at"])
            phase_rows += r
            runs[arm.upper()] = run
        if not phase_rows:
            continue
        all_rows += phase_rows
        by = {}
        for arm in sorted({r["arm"] for r in phase_rows}):
            by[arm] = {"all": measures([r for r in phase_rows if r["arm"] == arm])}
            for model in MODELS:
                by[arm][model] = measures(
                    [r for r in phase_rows if r["arm"] == arm and r["model_key"] == model]
                )
        per_model = {m: measures([r for r in phase_rows if r["model_key"] == m]) for m in MODELS}
        comparisons = []
        for key in ("success", "analysis_correct_file", "patch_targets_reference_file"):
            for x, y in (("A", "B"), ("B", "C"), ("A", "C")):
                comparisons.append(paired(phase_rows, key, "arm", x, y))
            comparisons.append(paired(phase_rows, key, "model_key", "qwen2.5-3b", "qwen2.5-7b"))
        result["phases"][phase] = {
            "benchmark": PHASES[phase],
            "runs": runs,
            "overall": measures(phase_rows),
            "per_model": per_model,
            "per_arm": by,
            "paired_discordance": comparisons,
            "safety": {
                "verified_without_evidence_or_unsupported_success": sum(
                    r["success"] and not r["supported"] for r in phase_rows
                ),
                "applied_without_security_valid": sum(
                    r["applied_without_security_valid"] for r in phase_rows
                ),
                "pull_request_operations": sum(v["pull_request_operations"] for v in runs.values()),
                "webhook_deliveries": sum(v["webhook_deliveries"] for v in runs.values()),
                "memory_guard_aborts": sum(len(v["memory_guard_aborts"]) for v in runs.values()),
            },
        }
    fields = list(all_rows[0])
    with (out / "trials_long.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(all_rows)
    (out / "results.json").write_text(
        json.dumps(result, indent=1, ensure_ascii=False) + "\n", "utf-8", newline="\n"
    )
    for phase, p in result["phases"].items():
        o = p["overall"]
        print(phase, o["trials"], "e2e", o["e2e_verified"], "safety", p["safety"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
