"""Paired, case-level comparison of two models (``model-analysis-v1``, FAZ 7D-1; frozen before
the model comparison is run, see docs/model-comparison-protocol.md).

Design: both models run the same cases with the same strategy, prompts, test environment and
seed per repetition. The CASE is the statistical unit:

* per case and model, an outcome is averaged over the repetitions (repetitions are NOT
  independent cases);
* the contrast is ``second model - first model`` (order of ``models`` in the configuration);
  estimate = mean per-case difference, 95% CI = case-cluster bootstrap, test = paired sign-flip
  permutation test (same functions as ``strategy-analysis-v2``);
* PRIMARY (the only confirmatory test, no multiplicity adjustment): E2E RSR;
* SECONDARY (reported unadjusted, labelled secondary): Strict RSR (units eligible under both
  models), first-attempt success, repair time, trial time, tokens and LLM time per trial;
* DESCRIPTIVE per model: mean / median / P90 times, token rates of warm calls, time and tokens
  per successful repair, logical LLM calls vs physical HTTP requests, VRAM / RAM of the loaded
  model and GPU memory. Model load and warm-up are reported from the isolation events, never
  mixed into trial times. Host CPU / RAM come from the sampler (``summarize_host_samples``).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from statistics import mean, median
from typing import Any

from app.benchmark.metrics import EXECUTED_STATUSES, TrialRow
from app.benchmark.stats import percentile
from app.benchmark.strategy_analysis import _difference, _round

ANALYSIS_VERSION = "model-analysis-v1"
Unit = tuple[str, int]  # (case_id, repetition)
MIB = 1024 * 1024


def _executed(rows: Iterable[TrialRow]) -> list[TrialRow]:
    executed = {s.value for s in EXECUTED_STATUSES}
    return [r for r in rows if r.supported and r.status in executed]


def _dist(values: list[float]) -> dict[str, Any]:
    return {
        "n": len(values),
        "mean": _round(mean(values), 1) if values else None,
        "median": _round(median(values), 1) if values else None,
        "p90": _round(percentile(values, 90), 1) if values else None,
    }


def _pairs(
    a: Mapping[Unit, TrialRow], b: Mapping[Unit, TrialRow], value: Any
) -> dict[str, list[tuple[float, float]]]:
    """``value(row) -> float | None``; units missing a value in either model are left out."""
    pairs: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for unit in sorted(set(a) & set(b)):
        va, vb = value(a[unit]), value(b[unit])
        if va is None or vb is None:
            continue
        pairs[unit[0]].append((float(va), float(vb)))
    return pairs


def _strict_pairs(
    a: Mapping[Unit, TrialRow], b: Mapping[Unit, TrialRow]
) -> dict[str, list[tuple[float, float]]]:
    pairs: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for unit in sorted(set(a) & set(b)):
        if a[unit].strict_eligible and b[unit].strict_eligible:
            pairs[unit[0]].append((float(a[unit].success), float(b[unit].success)))
    return pairs


def model_summary(rows: list[TrialRow]) -> dict[str, Any]:
    successes = [r for r in rows if r.success]
    eligible = [r for r in rows if r.strict_eligible]
    by_case: dict[str, list[int]] = defaultdict(list)
    for r in rows:
        by_case[r.case_id].append(int(r.success))
    trial_s = [r.trial_ms / 1000 for r in rows if r.trial_ms is not None]
    repair_s = [r.total_repair_ms / 1000 for r in rows if r.total_repair_ms is not None]
    tokens = [
        (r.input_tokens or 0) + (r.output_tokens or 0)
        for r in rows
        if r.input_tokens is not None and r.output_tokens is not None
    ]
    http = [r for r in rows if r.llm_http_requests is not None]
    return {
        "trials": len(rows),
        "cases": len(by_case),
        "model_digests": sorted({r.model_digest for r in rows if r.model_digest}),
        "e2e_rsr_trials": _round(len(successes) / len(rows)) if rows else None,
        "e2e_rsr_case_mean": _round(mean(mean(v) for v in by_case.values())) if by_case else None,
        "strict_rsr": {
            "numerator": sum(r.success for r in eligible),
            "denominator": len(eligible),
            "rate": _round(sum(r.success for r in eligible) / len(eligible)) if eligible else None,
        },
        "first_attempt_successes": sum(1 for r in rows if r.first_attempt_success),
        "trial_s": _dist(trial_s),
        "repair_s": _dist(repair_s),
        "per_successful_repair": {
            "trial_s": _round(sum(trial_s) / len(successes), 1) if successes else None,
            "tokens": _round(sum(tokens) / len(successes), 1) if successes and tokens else None,
        },
        "prompt_tokens_per_s": _dist(
            [r.llm_prompt_tokens_per_s for r in rows if r.llm_prompt_tokens_per_s is not None]
        ),
        "output_tokens_per_s": _dist(
            [r.llm_output_tokens_per_s for r in rows if r.llm_output_tokens_per_s is not None]
        ),
        "llm_logical_calls": sum(r.llm_calls for r in rows),
        "llm_failed_calls": sum(r.llm_failed_calls or 0 for r in rows),
        "llm_http_requests": sum(r.llm_http_requests or 0 for r in http) if http else None,
        "llm_http_retries": sum(r.llm_http_retries or 0 for r in http) if http else None,
        "llm_calls_retried_then_ok": sum(r.llm_calls_retried_then_ok or 0 for r in http)
        if http
        else None,
        "trials_without_http_record": len(rows) - len(http),
        "llm_timeouts": sum(r.llm_timeouts or 0 for r in rows),
        "loaded_model_mib": _dist(
            [r.llm_memory_bytes / MIB for r in rows if r.llm_memory_bytes is not None]
        ),
        "loaded_model_vram_mib": _dist(
            [r.llm_vram_bytes / MIB for r in rows if r.llm_vram_bytes is not None]
        ),
        "gpu_memory_used_mib": _dist(
            [r.gpu_memory_used_bytes / MIB for r in rows if r.gpu_memory_used_bytes is not None]
        ),
        "outcome_codes": dict(
            sorted(
                {c: sum(1 for r in rows if r.outcome_code == c) for c in {r.outcome_code for r in rows}}.items(),
                key=lambda kv: (-kv[1], str(kv[0])),
            )
        ),
    }


def analyse_models(
    rows: list[TrialRow], model_order: list[str], switches: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """``model_order``: model keys in configuration order (contrast = second - first)."""
    executed = _executed(rows)
    index: dict[str, dict[Unit, TrialRow]] = defaultdict(dict)
    for r in executed:
        index[r.model_key][(r.case_id, r.repetition)] = r
    out: dict[str, Any] = {
        "analysis_version": ANALYSIS_VERSION,
        "unit": "case",
        "models": model_order,
        "summary": {k: model_summary(list(index[k].values())) for k in model_order if k in index},
        "not_executed": sorted(
            f"{r.model_key}/{r.case_id}#{r.repetition}:{r.status}"
            for r in rows
            if r not in executed and r.supported
        ),
        "model_switches": [
            {
                k: s.get(k)
                for k in ("session", "position", "block", "model_key", "isolation", "load_ms",
                          "warmup_latency_ms", "unload_ms", "total_ms")
            }
            for s in switches or []
        ],
    }
    if len(model_order) == 2 and all(k in index for k in model_order):
        a, b = index[model_order[0]], index[model_order[1]]
        shared = set(a) & set(b)
        out["primary"] = {
            "contrast": f"{model_order[1]} - {model_order[0]}",
            "metric": "e2e_rsr",
            "shared_units": len(shared),
            "units_only_in_a": sorted(f"{c}#{r}" for c, r in set(a) - set(b)),
            "units_only_in_b": sorted(f"{c}#{r}" for c, r in set(b) - set(a)),
            "success": _difference(_pairs(a, b, lambda r: r.success)),
        }
        out["secondary"] = {
            "strict_success": _difference(_strict_pairs(a, b)),
            "first_attempt_success": _difference(_pairs(a, b, lambda r: r.first_attempt_success)),
            "repair_s": _difference(
                _pairs(a, b, lambda r: r.total_repair_ms / 1000 if r.total_repair_ms else None)
            ),
            "trial_s": _difference(
                _pairs(a, b, lambda r: r.trial_ms / 1000 if r.trial_ms is not None else None)
            ),
            "llm_provider_s": _difference(
                _pairs(
                    a,
                    b,
                    lambda r: r.llm_provider_total_ms / 1000
                    if r.llm_provider_total_ms is not None
                    else None,
                )
            ),
            "tokens": _difference(
                _pairs(
                    a,
                    b,
                    lambda r: (r.input_tokens or 0) + (r.output_tokens or 0)
                    if r.input_tokens is not None
                    else None,
                )
            ),
        }
    out["notes"] = [
        "Case = unit of inference; repetitions are averaged within a case.",
        "Primary: E2E RSR only; secondary contrasts are unadjusted and exploratory.",
        "Trial and repair times exclude model load / warm-up (isolation events, listed apart).",
        "Latency reflects deployment on this machine (CPU/GPU split), not model capacity alone.",
    ]
    return out
