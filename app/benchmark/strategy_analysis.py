"""Paired, case-level analysis of repair strategies (``strategy-analysis-v1``, FAZ 7C-0).

Design: every case is run under every strategy (``single``, ``retry_no_feedback``,
``retry_with_feedback``) with the same model, seed per repetition, context and test
environment, optionally repeated. The CASE is the statistical unit throughout:

* per case and strategy, success is averaged over the repetitions (``k/r``);
* a comparison uses the per-case differences ``d_c = p_c(B) - p_c(A)``; the estimate is their
  mean, the 95% CI a case-cluster bootstrap (cases resampled with all their repetitions),
  the test a paired sign-flip permutation test on ``d_c`` (exact up to 20 non-zero cases);
* pre-registered PRIMARY comparisons, Holm-adjusted as one family:
  ``retry_no_feedback - single`` (effect of the extra attempt budget without information) and
  ``retry_with_feedback - retry_no_feedback`` (effect of the feedback content at equal budget);
  SECONDARY (exploratory, reported unadjusted and Holm within its own family):
  ``retry_with_feedback - single``.

The legacy strategy name ``feedback`` (FAZ 7B) is analysed as ``retry_with_feedback``. Trials
that are not executed (skipped / not run) are listed, never imputed; a comparison only uses
the (case, repetition) units present in both strategies.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from statistics import mean, median
from typing import Any

from app.benchmark.metrics import EXECUTED_STATUSES, TrialRow
from app.benchmark.stats import (
    cluster_bootstrap_difference,
    holm,
    percentile,
    sign_flip_test,
)
from app.benchmark.taxonomy import TAXONOMY_VERSION, family

ANALYSIS_VERSION = "strategy-analysis-v2"  # v2 (FAZ 7C-1.5): consistency, sensitivity, cache
STRATEGY_ALIASES = {"feedback": "retry_with_feedback"}
STRATEGY_ORDER = ("single", "retry_no_feedback", "retry_with_feedback")
PRIMARY = (("single", "retry_no_feedback"), ("retry_no_feedback", "retry_with_feedback"))
SECONDARY = (("single", "retry_with_feedback"),)

Unit = tuple[str, int]  # (case_id, repetition)


def strategy_of(row: TrialRow) -> str:
    return STRATEGY_ALIASES.get(row.feedback, row.feedback)


def _executed(rows: Iterable[TrialRow]) -> list[TrialRow]:
    executed = {s.value for s in EXECUTED_STATUSES}
    return [r for r in rows if r.supported and r.status in executed]


def _round(value: float | None, digits: int = 4) -> float | None:
    return round(value, digits) if value is not None else None


def _index(rows: Iterable[TrialRow]) -> dict[str, dict[Unit, TrialRow]]:
    index: dict[str, dict[Unit, TrialRow]] = defaultdict(dict)
    for row in rows:
        index[strategy_of(row)][(row.case_id, row.repetition)] = row
    return index


def case_rates(units: Mapping[Unit, TrialRow]) -> dict[str, dict[str, Any]]:
    """Per case: successes / repetitions (repetitions are NOT independent cases)."""
    by_case: dict[str, list[TrialRow]] = defaultdict(list)
    for (case, _), row in sorted(units.items()):
        by_case[case].append(row)
    return {
        case: {
            "category": rows[0].category,
            "repetitions": len(rows),
            "successes": sum(r.success for r in rows),
            "rate": round(sum(r.success for r in rows) / len(rows), 4),
            "outcome_codes": [r.outcome_code for r in rows],
        }
        for case, rows in by_case.items()
    }


def _paired_values(
    a: Mapping[Unit, TrialRow], b: Mapping[Unit, TrialRow], value: str
) -> dict[str, list[tuple[float, float]]]:
    pairs: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for unit in sorted(set(a) & set(b)):
        va, vb = getattr(a[unit], value), getattr(b[unit], value)
        if va is None or vb is None:
            continue
        pairs[unit[0]].append((float(va), float(vb)))
    return pairs


def _difference(pairs: Mapping[str, Sequence[tuple[float, float]]]) -> dict[str, Any]:
    """Mean per-case difference (b - a), case bootstrap CI, sign-flip test."""
    per_case = {c: mean(y - x for x, y in v) for c, v in pairs.items() if v}
    if not per_case:
        return {"cases": 0, "difference": None, "ci95": [None, None], "p_value": None}
    # cluster_bootstrap_difference estimates mean(first - second): pass (b, a) for b - a
    low, high = cluster_bootstrap_difference({c: [(y, x) for x, y in v] for c, v in pairs.items()})
    p_value, method = sign_flip_test(list(per_case.values()))
    return {
        "cases": len(per_case),
        "units": sum(len(v) for v in pairs.values()),
        "mean_a": _round(mean(mean(x for x, _ in v) for v in pairs.values() if v)),
        "mean_b": _round(mean(mean(y for _, y in v) for v in pairs.values() if v)),
        "difference": _round(mean(per_case.values())),
        "median_case_difference": _round(median(per_case.values())),
        "ci95": [low, high],
        "p_value": round(p_value, 6),
        "test": f"paired sign-flip permutation on case means ({method})",
        "cases_b_better": sorted(c for c, d in per_case.items() if d > 0),
        "cases_a_better": sorted(c for c, d in per_case.items() if d < 0),
    }


def compare(
    a_name: str, b_name: str, index: Mapping[str, Mapping[Unit, TrialRow]]
) -> dict[str, Any] | None:
    a, b = index.get(a_name), index.get(b_name)
    if not a or not b:
        return None
    success = _difference(_paired_values(a, b, "success"))
    shared = set(a) & set(b)
    return {
        "a": a_name,
        "b": b_name,
        "contrast": f"{b_name} - {a_name}",
        "shared_units": len(shared),
        "units_only_in_a": sorted(f"{c}#{r}" for c, r in set(a) - set(b)),
        "units_only_in_b": sorted(f"{c}#{r}" for c, r in set(b) - set(a)),
        "success": success,
        "trial_ms": _difference(_paired_values(a, b, "trial_ms")),
        "llm_calls": _difference(_paired_values(a, b, "llm_calls")),
        "input_tokens": _difference(_paired_values(a, b, "input_tokens")),
        "output_tokens": _difference(_paired_values(a, b, "output_tokens")),
    }


def _family(
    pairs: Sequence[tuple[str, str]], index: Mapping[str, Mapping[Unit, TrialRow]]
) -> list[dict[str, Any]]:
    results = [r for a, b in pairs if (r := compare(a, b, index)) is not None]
    pvalues = {
        str(i): r["success"]["p_value"]
        for i, r in enumerate(results)
        if r["success"]["p_value"] is not None
    }
    adjusted = holm(pvalues)
    for i, result in enumerate(results):
        result["success"]["p_value_holm"] = adjusted.get(str(i))
    return results


def _dist(values: list[float]) -> dict[str, float | int | None]:
    return {
        "n": len(values),
        "mean": round(mean(values), 1) if values else None,
        "median": percentile(values, 50),
        "p90": percentile(values, 90),
    }


def strategy_summary(rows: list[TrialRow]) -> dict[str, Any]:
    case_level = case_rates({(r.case_id, r.repetition): r for r in rows})
    codes = Counter(r.outcome_code or "unknown" for r in rows)
    attempts = Counter(c for r in rows for c in (r.attempt_codes or "").split(",") if c)
    eligible = [r for r in rows if r.strict_eligible]
    return {
        "trials": len(rows),
        "cases": len(case_level),
        "e2e_rsr_trials": _round(sum(r.success for r in rows) / len(rows)) if rows else None,
        "e2e_rsr_case_mean": _round(mean(c["rate"] for c in case_level.values()))
        if case_level
        else None,
        "strict_rsr": {
            "numerator": sum(r.success for r in eligible),
            "denominator": len(eligible),
            "rate": _round(sum(r.success for r in eligible) / len(eligible)) if eligible else None,
        },
        "first_attempt_successes": sum(r.first_attempt_success for r in rows),
        "outcome_codes": dict(sorted(codes.items())),
        "outcome_families": dict(sorted(Counter(family(c) for c in codes.elements()).items())),
        "attempt_codes": dict(sorted(attempts.items())),
        "attempts_used": _dist([float(r.attempts_used) for r in rows if r.attempts_used]),
        "trial_ms": _dist([float(r.trial_ms) for r in rows if r.trial_ms is not None]),
        "llm_calls": sum(r.llm_calls for r in rows),
        "input_tokens": sum(r.input_tokens or 0 for r in rows),
        "output_tokens": sum(r.output_tokens or 0 for r in rows),
        "token_rows_unavailable": sum(1 for r in rows if r.llm_calls and r.input_tokens is None),
        "llm_provider_total_ms": sum(r.llm_provider_total_ms or 0 for r in rows),
        "llm_client_overhead_ms": sum(r.llm_client_overhead_ms or 0 for r in rows),
        "llm_client_overhead_unavailable": sum(
            1 for r in rows if r.llm_calls and r.llm_client_overhead_ms is None
        ),
    }


def by_category(index: Mapping[str, Mapping[Unit, TrialRow]]) -> list[dict[str, Any]]:
    """Descriptive only (7 cases per category: no inference)."""
    out = []
    categories = sorted({r.category for units in index.values() for r in units.values()})
    for category in categories:
        entry: dict[str, Any] = {"category": category}
        for strategy, units in sorted(index.items()):
            members = [r for r in units.values() if r.category == category]
            rates = case_rates({(r.case_id, r.repetition): r for r in members})
            entry[strategy] = {
                "cases": len(rates),
                "successes": sum(r.success for r in members),
                "trials": len(members),
                "case_mean_rate": _round(mean(c["rate"] for c in rates.values()))
                if rates
                else None,
            }
        out.append(entry)
    return out


def nondeterminism(rows: Iterable[TrialRow], per_call: Mapping[str, list[dict[str, Any]]]) -> Any:
    """Identical LLM requests (same input hash incl. seed/parameters) with different outputs.

    ``per_call``: trial id -> recorded calls (``llm_metrics.per_call``). Trials recorded before
    FAZ 7C-0 have no hashes; they are counted as unavailable, not as deterministic.
    """
    outputs: dict[str, set[str]] = defaultdict(set)
    occurrences: Counter[str] = Counter()
    unavailable = 0
    for row in rows:
        for call in per_call.get(row.trial_id, []):
            source, result = call.get("input_sha256"), call.get("output_sha256")
            if not source or not result:
                unavailable += 1
                continue
            occurrences[source] += 1
            outputs[source].add(result)
    repeated = [h for h, n in occurrences.items() if n >= 2]
    differing = [h for h in repeated if len(outputs[h]) > 1]
    return {
        "calls_with_hashes": sum(occurrences.values()),
        "calls_without_hashes": unavailable,
        "distinct_inputs": len(occurrences),
        "inputs_seen_more_than_once": len(repeated),
        "inputs_with_differing_outputs": len(differing),
        "share_differing": _round(len(differing) / len(repeated)) if repeated else None,
    }


def order_effects(rows: Iterable[TrialRow]) -> dict[str, Any]:
    """Success by thirds of the planned order per strategy (descriptive drift check)."""
    placed = [r for r in rows if r.planned_position is not None]
    if not placed:
        return {"available": False}
    last = max(r.planned_position or 0 for r in placed) + 1
    table: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    for r in placed:
        third = min(2, 3 * (r.planned_position or 0) // last)
        table[strategy_of(r)][("early", "middle", "late")[third]].append(int(r.success))
    return {
        "available": True,
        "success_by_third": {
            s: {k: {"n": len(v), "rate": _round(mean(v)) if v else None} for k, v in t.items()}
            for s, t in sorted(table.items())
        },
    }


# Prompt evaluation below this means the full prompt prefix came from the cache. Observed
# (FAZ 7C-1/1.5): cached 20-230 ms, partially cached >= 3.3 s, uncached >= 1.9 s per call.
FULL_CACHE_MS = 500


def _all_equal(values: list[str | None]) -> bool | None:
    """True / False if every value is known, None if any is missing (not comparable)."""
    if any(v is None for v in values):
        return None
    return len(set(values)) == 1


def first_attempt_consistency(index: Mapping[str, Mapping[Unit, TrialRow]]) -> dict[str, Any]:
    """Do the strategies of one (case, repetition) really start from the same first step?

    The pipeline gives all strategies identical analysis and first-patch INPUTS, but a real
    model's outputs depend on the runner state (FAZ 7C-1.5). Reports the equality of analysis
    inputs/outputs and first-patch inputs/outputs, identical first-patch inputs that produced
    different outputs, and units whose first-attempt success differs between strategies.
    """
    present = [s for s in STRATEGY_ORDER if s in index]
    units = sorted(set.intersection(*(set(index[s]) for s in present))) if present else []
    counts: Counter[str] = Counter()
    first_success_differs: list[str] = []
    for unit in units:
        rows = [index[s][unit] for s in present]
        for name, field in (
            ("analysis_input", "analysis_input_sha256"),
            ("analysis_output", "analysis_output_sha256"),
            ("first_patch_input", "first_patch_input_sha256"),
            ("first_patch_output", "first_patch_output_sha256"),
            ("first_attempt_code", "first_attempt_code"),
        ):
            equal = _all_equal([getattr(r, field) for r in rows])
            counts[f"{name}_{'equal' if equal else ('different' if equal is False else 'n/a')}"] += 1
        if len({r.first_attempt_success for r in rows}) > 1:
            first_success_differs.append(f"{unit[0]}#{unit[1]}")
    same_input_pairs = same_input_different_output = 0
    for unit in units:
        rows = [index[s][unit] for s in present]
        for i, a in enumerate(rows):
            for b in rows[i + 1 :]:
                if a.first_patch_input_sha256 and a.first_patch_input_sha256 == (
                    b.first_patch_input_sha256
                ):
                    same_input_pairs += 1
                    same_input_different_output += (
                        a.first_patch_output_sha256 != b.first_patch_output_sha256
                    )
    return {
        "units_with_all_strategies": len(units),
        "counts": dict(sorted(counts.items())),
        "first_patch_identical_input_pairs": same_input_pairs,
        "first_patch_identical_input_different_output": same_input_different_output,
        "first_attempt_success_differs": first_success_differs,
    }


def sensitivity(
    pairs: Sequence[tuple[str, str]], index: Mapping[str, Mapping[Unit, TrialRow]]
) -> list[dict[str, Any]]:
    """Success contrasts restricted to units whose first step was identical in both strategies
    (first-patch input; analysis output). Pre-registered as sensitivity analyses, not tests."""
    out = []
    for a_name, b_name in pairs:
        a, b = index.get(a_name), index.get(b_name)
        if not a or not b:
            continue
        entry: dict[str, Any] = {"contrast": f"{b_name} - {a_name}"}
        for label, field in (
            ("matched_first_patch_input", "first_patch_input_sha256"),
            ("matched_analysis_output", "analysis_output_sha256"),
        ):
            shared = [
                u
                for u in set(a) & set(b)
                if getattr(a[u], field) and getattr(a[u], field) == getattr(b[u], field)
            ]
            entry[label] = _difference(
                _paired_values({u: a[u] for u in shared}, {u: b[u] for u in shared}, "success")
            )
        out.append(entry)
    return out


def repetition_variation(index: Mapping[str, Mapping[Unit, TrialRow]]) -> dict[str, Any]:
    """Across the repetitions of one case and strategy: how often do the model's first outputs
    and the outcome differ? (With temperature 0 the seed is expected not to matter; any
    difference then reflects the runner state, not sampling.)"""
    result: dict[str, Any] = {}
    for strategy, units in sorted(index.items()):
        by_case: dict[str, list[TrialRow]] = defaultdict(list)
        for (case, _), row in units.items():
            by_case[case].append(row)
        multi = {c: rows for c, rows in by_case.items() if len(rows) > 1}
        result[strategy] = {
            "cases_with_repetitions": len(multi),
            "analysis_output_varies": sum(
                1 for rows in multi.values() if len({r.analysis_output_sha256 for r in rows}) > 1
            ),
            "first_patch_output_varies": sum(
                1 for rows in multi.values() if len({r.first_patch_output_sha256 for r in rows}) > 1
            ),
            "outcome_varies": sum(1 for rows in multi.values() if len({r.success for r in rows}) > 1),
        }
    return result


def cache_covariates(index: Mapping[str, Mapping[Unit, TrialRow]]) -> dict[str, Any]:
    """Inferred prompt-cache state of each trial's analysis call (from Ollama's timings)."""
    result: dict[str, Any] = {}
    for strategy, units in sorted(index.items()):
        rows = list(units.values())
        known = [r for r in rows if r.analysis_prompt_eval_ms is not None]
        cached = [r for r in known if (r.analysis_prompt_eval_ms or 0) < FULL_CACHE_MS]
        loads = [r for r in rows if (r.analysis_load_ms or 0) > 1000]
        result[strategy] = {
            "analysis_calls_with_timings": len(known),
            "full_prefix_cached_inferred": len(cached),
            "same_input_as_previous_call": sum(
                1 for r in rows if r.analysis_same_input_as_previous_call
            ),
            "previous_call_unknown": sum(
                1 for r in rows if r.analysis_same_input_as_previous_call is None
            ),
            "first_call_after_model_load": len(loads),
            "success_when_cached": _round(mean(r.success for r in cached)) if cached else None,
            "success_when_not_cached": _round(
                mean(r.success for r in known if r not in cached)
            )
            if len(known) > len(cached)
            else None,
        }
    return result


def analyse_strategies(
    rows: list[TrialRow], per_call: Mapping[str, list[dict[str, Any]]] | None = None
) -> dict[str, Any]:
    executed = _executed(rows)
    index = _index(executed)
    present = [s for s in STRATEGY_ORDER if s in index] + sorted(
        s for s in index if s not in STRATEGY_ORDER
    )
    executed_ids = {r.trial_id for r in executed}
    not_executed = [
        {"trial_id": r.trial_id, "case_id": r.case_id, "strategy": strategy_of(r), "status": r.status}
        for r in rows
        if r.supported and r.trial_id not in executed_ids
    ]
    repetitions = sorted({r.repetition for r in executed})
    return {
        "analysis_version": ANALYSIS_VERSION,
        "taxonomy_version": TAXONOMY_VERSION,
        "unit": "case",
        "strategies": present,
        "repetitions": len(repetitions),
        "single_repetition_warning": len(repetitions) <= 1,
        "summary": {s: strategy_summary(list(index[s].values())) for s in present},
        "primary": _family(PRIMARY, index),
        "secondary": _family(SECONDARY, index),
        "case_rates": {s: case_rates(index[s]) for s in present},
        "by_category": by_category(index),
        "nondeterminism": nondeterminism(executed, per_call or {}),
        "order_effects": order_effects(executed),
        "first_attempt_consistency": first_attempt_consistency(index),
        "sensitivity": sensitivity((*PRIMARY, *SECONDARY), index),
        "repetition_variation": repetition_variation(index),
        "cache_covariates": cache_covariates(index),
        "not_executed": not_executed,
        "notes": [
            "Repetitions are averaged within a case; the case is the unit of inference.",
            "retry_no_feedback and retry_with_feedback share budget, model, seed, context and "
            "test environment; their prompts differ from attempt 2 on (see "
            "docs/experimental-protocol.md, section 12).",
            "Missing or not-executed trials are listed, never imputed.",
            "retry_with_feedback - retry_no_feedback compares the whole feedback condition: "
            "error information, but also a longer and content-dependent prompt (more diverse "
            "model inputs); it is not the effect of the error information alone.",
            "Identical inputs do not guarantee identical model outputs: outputs depend on the "
            "runner's call history (prompt cache, first call after load); see "
            "first_attempt_consistency, sensitivity and cache_covariates.",
        ],
    }
