"""Aggregate rates for experiments, kept strictly separate:

* **Patch Generation Rate (PGR)** = patch steps with a schema-valid, non-declined patch /
  patch steps where the model was actually called (``llm_calls >= 1``).
* **Patch Application Rate (PAR)** = patch steps whose patch passed every security check
  and was applied (``applied``) / the same denominator. ``conditional_application_rate``
  divides by generated patches instead.
* **Repair Success Rate (RSR)** is a *run-level* metric (``summarize_repairs``), computed from
  ``repair_outcomes``; patch steps alone cannot establish it, so the patch summary points there.

  - ``eligible`` (denominator) = runs that entered the repair loop and whose outcome was decided
    by the model: ``VERIFIED`` + ``PASSED_UNVERIFIED_BASELINE`` + ``FAILED_MAX_ATTEMPTS`` +
    ``MODEL_DECLINED``.
  - ``repair_success_rate`` (strict) = ``VERIFIED`` / eligible: baseline reproduced the
    failure, tests pass with >=1 test, no regression.
  - ``repair_success_rate_lenient`` = (``VERIFIED`` + ``PASSED_UNVERIFIED_BASELINE``) / eligible.
  - ``first_attempt_success_rate`` = ``VERIFIED`` with ``attempts_to_success == 1`` / eligible.
  - Reported separately, NOT in the denominator: ``NOT_REPRODUCED`` (baseline passes / no tests),
    ``INFRA_ERROR``, ``PROVIDER_ERROR``, ``CANCELLED``; runs that never reached the loop
    (unsupported by classifier/model, invalid analysis) come from ``analysis_records``.

Steps cancelled by the user and steps that never reached the model (workspace / provider
configuration errors) are counted separately and excluded from the denominators.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from statistics import mean, median
from typing import Any

from app.domain.enums import (
    AnalysisOutcome,
    PatchOutcome,
    PullRequestState,
    RepairOutcomeKind,
    RunStatus,
)
from app.domain.models import (
    AnalysisRecord,
    PatchRecord,
    PullRequestOperation,
    RepairOutcome,
    Run,
)

RSR_NOTE = "run-level metric: see the repair summary (summarize_repairs)"
K = RepairOutcomeKind
ELIGIBLE = frozenset(
    {K.VERIFIED, K.PASSED_UNVERIFIED_BASELINE, K.FAILED_MAX_ATTEMPTS, K.MODEL_DECLINED}
)
EXCLUDED = (K.NOT_REPRODUCED, K.INFRA_ERROR, K.PROVIDER_ERROR, K.CANCELLED)


def _stats(values: list[int]) -> dict[str, float | None]:
    if not values:
        return {"mean": None, "median": None}
    return {"mean": round(mean(values), 2), "median": float(median(values))}


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def summarize_patches(records: Iterable[PatchRecord]) -> list[dict[str, Any]]:
    groups: dict[tuple[str | None, str | None, str], list[PatchRecord]] = defaultdict(list)
    for record in records:
        groups[(record.experiment_id, record.model, record.patch_format.value)].append(record)
    summary: list[dict[str, Any]] = []
    for (experiment, model, patch_format), items in sorted(
        groups.items(), key=lambda kv: tuple(str(k) for k in kv[0])
    ):
        attempted = [
            r for r in items if r.llm_calls >= 1 and r.outcome is not PatchOutcome.CANCELLED
        ]
        generated = [r for r in attempted if r.schema_valid and not r.declined]
        applied = [r for r in attempted if r.applied]
        rejection_codes: dict[str, int] = defaultdict(int)
        for r in items:
            if r.rejection_code:
                rejection_codes[r.rejection_code] += 1
        summary.append(
            {
                "experiment_id": experiment,
                "model": model,
                "patch_format": patch_format,
                "patch_steps": len(items),
                "attempted": len(attempted),
                "generated": len(generated),
                "declined": sum(1 for r in attempted if r.declined),
                "applied": len(applied),
                "cancelled": sum(1 for r in items if r.outcome is PatchOutcome.CANCELLED),
                "not_attempted": sum(
                    1 for r in items if r.llm_calls == 0 and r.outcome is not PatchOutcome.CANCELLED
                ),
                "patch_generation_rate": _rate(len(generated), len(attempted)),
                "patch_application_rate": _rate(len(applied), len(attempted)),
                "conditional_application_rate": _rate(len(applied), len(generated)),
                "repair_success_rate": None,
                "repair_success_note": RSR_NOTE,
                "rejection_codes": dict(sorted(rejection_codes.items())),
            }
        )
    return summary


def summarize_analyses(records: Iterable[AnalysisRecord]) -> list[dict[str, Any]]:
    groups: dict[tuple[str | None, str | None], list[AnalysisRecord]] = defaultdict(list)
    for record in records:
        groups[(record.experiment_id, record.model)].append(record)
    result: list[dict[str, Any]] = []
    for (experiment, model), items in sorted(groups.items(), key=lambda kv: tuple(map(str, kv[0]))):
        called = [r for r in items if r.llm_calls >= 1]
        result.append(
            {
                "experiment_id": experiment,
                "model": model,
                "analysis_steps": len(items),
                "llm_called": len(called),
                "schema_valid": sum(1 for r in called if r.schema_valid),
                "analysis_schema_valid_rate": _rate(
                    sum(1 for r in called if r.schema_valid), len(called)
                ),
                "supported": sum(1 for r in called if r.is_supported),
            }
        )
    return result


def summarize_repairs(
    outcomes: Iterable[RepairOutcome], analyses: Iterable[AnalysisRecord] = ()
) -> list[dict[str, Any]]:
    """Repair Success Rate and related run-level metrics per (experiment, model, format)."""
    groups: dict[tuple[str | None, str | None, str | None], list[RepairOutcome]] = defaultdict(list)
    for outcome in outcomes:
        fmt = outcome.patch_format.value if outcome.patch_format else None
        groups[(outcome.experiment_id, outcome.model, fmt)].append(outcome)

    before_loop: dict[str | None, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for record in analyses:
        if record.outcome is not AnalysisOutcome.SUCCESS:
            before_loop[record.experiment_id][record.outcome.value] += 1

    summary: list[dict[str, Any]] = []
    for (experiment, model, fmt), items in sorted(
        groups.items(), key=lambda kv: tuple(map(str, kv[0]))
    ):
        counts = {kind.value: sum(1 for i in items if i.outcome is kind) for kind in K}
        eligible = [i for i in items if i.outcome in ELIGIBLE]
        verified = [i for i in eligible if i.outcome is K.VERIFIED]
        lenient = [i for i in eligible if i.outcome in (K.VERIFIED, K.PASSED_UNVERIFIED_BASELINE)]
        first = [i for i in verified if i.attempts_to_success == 1]
        by_category: dict[str, dict[str, Any]] = {}
        for category in sorted({i.error_category.value for i in eligible if i.error_category}):
            members = [
                i for i in eligible if i.error_category and i.error_category.value == category
            ]
            ok = [i for i in members if i.outcome is K.VERIFIED]
            by_category[category] = {
                "eligible": len(members),
                "verified": len(ok),
                "repair_success_rate": _rate(len(ok), len(members)),
            }
        summary.append(
            {
                "experiment_id": experiment,
                "model": model,
                "patch_format": fmt,
                "runs_in_loop": len(items),
                "outcomes": counts,
                "eligible": len(eligible),
                "repair_success_rate": _rate(len(verified), len(eligible)),
                "repair_success_rate_lenient": _rate(len(lenient), len(eligible)),
                "first_attempt_success_rate": _rate(len(first), len(eligible)),
                "excluded_from_denominator": {k.value: counts[k.value] for k in EXCLUDED},
                "attempts_to_success": _stats(
                    [i.attempts_to_success for i in lenient if i.attempts_to_success]
                ),
                "attempts_used": _stats([i.attempts_used for i in eligible]),
                "total_repair_ms": _stats(
                    [i.total_repair_ms for i in eligible if i.total_repair_ms is not None]
                ),
                "total_llm_calls": _stats([i.total_llm_calls for i in eligible]),
                "by_error_category": by_category,
                "ended_before_repair_loop": dict(before_loop.get(experiment, {})),
            }
        )
    return summary


def summarize_operations(
    outcomes: Iterable[RepairOutcome],
    operations: Iterable[PullRequestOperation],
    runs: Iterable[Run],
) -> dict[str, Any]:
    """Operational (phase 6) metrics, deliberately separate from repair success.

    ``verified_to_pr_rate`` = runs whose PR was confirmed / runs with a verified repair (tests
    passed). A failed PR never lowers the Repair Success Rate, and a created PR is not a
    repair: the two are reported side by side, never combined.
    """
    outcomes, operations, runs = list(outcomes), list(operations), list(runs)
    by_run = {r.id: r for r in runs}
    verified = [
        o
        for o in outcomes
        if o.outcome in (RepairOutcomeKind.VERIFIED, RepairOutcomeKind.PASSED_UNVERIFIED_BASELINE)
    ]
    states = {s.value: sum(1 for op in operations if op.state is s) for s in PullRequestState}
    created = [op for op in operations if op.state is PullRequestState.PR_CREATED]
    failure_codes: dict[str, int] = defaultdict(int)
    for op in operations:
        if op.state is not PullRequestState.PR_CREATED and op.failure_code:
            failure_codes[op.failure_code] += 1
    webhook_to_pr = [
        round((op.pr_created_at - by_run[op.run_id].created_at).total_seconds() * 1000)
        for op in created
        if op.pr_created_at is not None and op.run_id in by_run
    ]
    retries = [r for r in runs if r.retry_of is not None]
    return {
        "verified_repairs": len(verified),
        "pr_operations": len(operations),
        "pr_states": states,
        "pr_created": len(created),
        "verified_to_pr_rate": _rate(len(created), len(verified)),
        "pr_failure_reasons": dict(sorted(failure_codes.items())),
        "drafts": sum(1 for op in created if op.pr_draft),
        "created_after_cancel": sum(1 for op in operations if op.run_cancelled),
        "push_ms": _stats([op.push_ms for op in operations if op.push_ms is not None]),
        "pr_ms": _stats([op.pr_ms for op in created if op.pr_ms is not None]),
        "webhook_to_pr_ms": _stats(webhook_to_pr),
        "github_api_calls": sum(op.github_api_calls for op in operations),
        "github_errors": sum(op.github_errors for op in operations),
        "github_retries": sum(op.github_retries for op in operations),
        "pr_stage_executions": sum(op.executions for op in operations),
        "api_retries": len(retries),
        "max_retry_number": max((r.retry_number for r in runs), default=0),
        "cancelled_runs": sum(1 for r in runs if r.status is RunStatus.CANCELLED),
        "end_to_end": {
            s.value: sum(1 for r in runs if r.status is s)
            for s in RunStatus
            if any(r.status is s for r in runs)
        },
        "note": "PR creation success is not repair success; see 'repair' for the RSR.",
    }
