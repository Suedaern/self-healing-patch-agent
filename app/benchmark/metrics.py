"""Benchmark metrics: trial-level outcomes and group metrics with explicit denominators.

All definitions are documented in ``docs/metrics-definition.md``. The Strict Repair Success
Rate and the patch-step rates are computed by the existing ``summarize_repairs`` /
``summarize_patches`` (single source of truth); this module adds the trial-level view
(end-to-end rate over ALL trials, failure taxonomy, latency, tokens, resources) and paired
comparisons for the research questions.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from statistics import mean, median
from typing import Any

from app.benchmark.stats import (
    cluster_bootstrap_difference,
    cluster_bootstrap_mean,
    holm,
    mcnemar_exact,
    percentile,
    wilson,
)
from app.domain.enums import AnalysisOutcome, PatchOutcome, RepairOutcomeKind, TrialStatus
from app.domain.models import (
    AnalysisRecord,
    BenchmarkTrial,
    PatchRecord,
    RepairOutcome,
    TestRecord,
)
from app.domain.testing import RepairVerdict, TestKind
from app.infrastructure.database.engine import Database
from app.infrastructure.database.repositories import (
    AnalysisRecordRepository,
    BenchmarkTrialRepository,
    PatchRecordRepository,
    RepairOutcomeRepository,
    TestRecordRepository,
)
from app.services.metrics_summary import ELIGIBLE, summarize_patches, summarize_repairs

K = RepairOutcomeKind
INFRASTRUCTURE = {
    "INFRA_ERROR",
    "PROVIDER_ERROR",
    "ANALYSIS_PROVIDER_ERROR",
    "HARNESS_ERROR",
    "CANCELLED",
    "PIPELINE_FAILED",
}
NOT_ATTEMPTED = {"UNSUPPORTED_BY_CLASSIFIER", "UNSUPPORTED_BY_MODEL", "NOT_REPRODUCED"}
EXECUTED_STATUSES = (TrialStatus.COMPLETED, TrialStatus.ERROR)


@dataclass(slots=True)
class TrialRow:
    """One trial with everything derived from its pipeline records (CSV/JSONL row)."""

    trial_id: str
    case_id: str
    category: str
    supported: bool
    model_key: str
    model: str
    model_digest: str | None
    feedback: str
    max_attempts: int
    patch_format: str
    repetition: int
    seed: int | None
    status: str
    outcome_class: str
    success: bool
    first_attempt_success: bool
    attempts_used: int | None
    attempts_to_success: int | None
    run_id: str | None
    trial_ms: int | None
    total_repair_ms: int | None
    llm_calls: int = 0
    llm_latency_ms: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    token_source: str = "unavailable"
    patch_steps: int = 0
    schema_valid_steps: int = 0
    applied_steps: int = 0
    patched_test_runs: int = 0
    regressions: int = 0
    peak_container_memory_bytes: int | None = None
    max_container_cpu_percent: float | None = None
    llm_memory_bytes: int | None = None
    llm_vram_bytes: int | None = None
    gpu_memory_used_bytes: int | None = None
    gpu_status: str | None = None
    failure_reason: str | None = None
    error: str | None = None


@dataclass(slots=True)
class ExperimentRecords:
    trials: list[BenchmarkTrial]
    outcomes: dict[str, RepairOutcome] = field(default_factory=dict)
    analyses: dict[str, list[AnalysisRecord]] = field(default_factory=dict)
    patches: dict[str, list[PatchRecord]] = field(default_factory=dict)
    tests: dict[str, list[TestRecord]] = field(default_factory=dict)


def load_records(database: Database, experiment_run_id: str) -> ExperimentRecords:
    """Only the run that a trial finally points to counts (abandoned re-executions do not)."""
    with database.session() as session:
        trials = BenchmarkTrialRepository(session).list_for_experiment(experiment_run_id)
        run_ids = {t.run_id for t in trials if t.run_id}
        records = ExperimentRecords(trials)
        for o in RepairOutcomeRepository(session).list_records(experiment_id=experiment_run_id):
            if o.run_id in run_ids:
                records.outcomes[o.run_id] = o
        for a in AnalysisRecordRepository(session).list_records(experiment_id=experiment_run_id):
            if a.run_id in run_ids:
                records.analyses.setdefault(a.run_id, []).append(a)
        for p in PatchRecordRepository(session).list_records(experiment_id=experiment_run_id):
            if p.run_id in run_ids:
                records.patches.setdefault(p.run_id, []).append(p)
        for t in TestRecordRepository(session).list_records(experiment_id=experiment_run_id):
            if t.run_id in run_ids:
                records.tests.setdefault(t.run_id, []).append(t)
    return records


def outcome_class(
    trial: BenchmarkTrial, outcome: RepairOutcome | None, analyses: list[AnalysisRecord]
) -> str:
    if trial.status is TrialStatus.SKIPPED:
        return "SKIPPED"
    if trial.status is TrialStatus.ERROR:
        return "HARNESS_ERROR"
    if trial.status is not TrialStatus.COMPLETED:
        return "NOT_RUN"
    if outcome is not None:
        return outcome.outcome.value
    last = analyses[-1].outcome if analyses else None
    if last is AnalysisOutcome.PROVIDER_ERROR:
        return "ANALYSIS_PROVIDER_ERROR"
    if last is not None and last is not AnalysisOutcome.SUCCESS:
        return last.value  # UNSUPPORTED_BY_CLASSIFIER / UNSUPPORTED_BY_MODEL / INVALID_OUTPUT
    return "PIPELINE_FAILED"


def trial_rows(records: ExperimentRecords) -> list[TrialRow]:
    rows = []
    for trial in records.trials:
        run_id = trial.run_id
        outcome = records.outcomes.get(run_id) if run_id else None
        analyses = records.analyses.get(run_id, []) if run_id else []
        patches = records.patches.get(run_id, []) if run_id else []
        tests = records.tests.get(run_id, []) if run_id else []
        cls = outcome_class(trial, outcome, analyses)
        steps: list[AnalysisRecord | PatchRecord] = [*analyses, *patches]
        called = [s for s in steps if s.llm_calls]
        provider = bool(called) and all(s.token_source == "provider" for s in called)
        patch_called = [
            p for p in patches if p.llm_calls and p.outcome is not PatchOutcome.CANCELLED
        ]
        patched = [
            t
            for t in tests
            if t.kind is TestKind.PATCHED
            and t.verdict is not None
            and t.verdict is not RepairVerdict.INFRA_ERROR
        ]
        memories = [t.peak_memory_bytes for t in tests if t.peak_memory_bytes]
        cpus = [t.max_cpu_percent for t in tests if t.max_cpu_percent is not None]
        rows.append(
            TrialRow(
                trial_id=trial.id,
                case_id=trial.case_id,
                category=trial.category,
                supported=trial.supported,
                model_key=trial.model_key,
                model=trial.model,
                model_digest=trial.model_digest,
                feedback=trial.feedback,
                max_attempts=trial.max_attempts,
                patch_format=trial.patch_format.value,
                repetition=trial.repetition,
                seed=trial.seed,
                status=trial.status.value,
                outcome_class=cls,
                success=cls == K.VERIFIED.value,
                first_attempt_success=cls == K.VERIFIED.value
                and bool(outcome and outcome.attempts_to_success == 1),
                attempts_used=outcome.attempts_used if outcome else trial.attempts_used,
                attempts_to_success=outcome.attempts_to_success if outcome else None,
                run_id=run_id,
                trial_ms=trial.duration_ms,
                total_repair_ms=outcome.total_repair_ms if outcome else None,
                llm_calls=sum(s.llm_calls for s in steps),
                llm_latency_ms=sum(s.llm_latency_ms or 0 for s in steps) if called else None,
                input_tokens=sum(s.input_tokens or 0 for s in called) if provider else None,
                output_tokens=sum(s.output_tokens or 0 for s in called) if provider else None,
                token_source="provider" if provider else "unavailable",
                patch_steps=len(patch_called),
                schema_valid_steps=sum(1 for p in patch_called if p.schema_valid),
                applied_steps=sum(1 for p in patch_called if p.applied),
                patched_test_runs=len(patched),
                regressions=sum(1 for t in patched if t.verdict is RepairVerdict.REGRESSION),
                peak_container_memory_bytes=max(memories) if memories else None,
                max_container_cpu_percent=max(cpus) if cpus else None,
                llm_memory_bytes=trial.llm_memory_bytes,
                llm_vram_bytes=trial.llm_vram_bytes,
                gpu_memory_used_bytes=trial.gpu_memory_used_bytes,
                gpu_status=trial.gpu_status,
                failure_reason=trial.failure_reason,
                error=trial.error,
            )
        )
    return rows


def _rate(k: int, n: int) -> dict[str, Any]:
    low, high = wilson(k, n)
    return {
        "numerator": k,
        "denominator": n,
        "rate": round(k / n, 4) if n else None,
        "ci95": [low, high],
    }


def _dist(values: list[float]) -> dict[str, float | None]:
    return {
        "n": len(values),
        "mean": round(mean(values), 2) if values else None,
        "median": percentile(values, 50),
        "p90": percentile(values, 90),
    }


GroupKey = tuple[str, str, str]


def group_key(row: TrialRow) -> GroupKey:
    return (row.model_key, row.feedback, row.patch_format)


def group_metrics(
    rows: list[TrialRow],
    records: ExperimentRecords,
    acceptable: Mapping[str, list[str]],
) -> dict[str, Any]:
    supported = [r for r in rows if r.supported]
    executed = [r for r in supported if r.status in {s.value for s in EXECUTED_STATUSES}]
    counts: dict[str, int] = defaultdict(int)
    for r in executed:
        counts[r.outcome_class] += 1
    outcomes = [records.outcomes[r.run_id] for r in executed if r.run_id in records.outcomes]
    patches = [p for r in executed if r.run_id for p in records.patches.get(r.run_id, [])]
    analyses = [a for r in executed if r.run_id for a in records.analyses.get(r.run_id, [])]
    repair = summarize_repairs(outcomes, analyses)
    patch = summarize_patches(patches)
    eligible = sum(1 for r in executed if r.outcome_class in {k.value for k in ELIGIBLE})
    verified = sum(1 for r in executed if r.success)
    strict_from_summary = repair[0]["repair_success_rate"] if len(repair) == 1 else None
    patch_steps = sum(r.patch_steps for r in executed)
    patched_runs = sum(r.patched_test_runs for r in executed)
    with_calls = [r for r in executed if r.llm_calls]
    token_rows = [r for r in with_calls if r.token_source == "provider"]
    unsupported = [
        r for r in rows if not r.supported and r.status in {s.value for s in EXECUTED_STATUSES}
    ]
    acceptable_hits = [r for r in unsupported if _acceptable(r, acceptable)]
    vram = [r.llm_vram_bytes for r in executed if r.llm_vram_bytes is not None]
    return {
        "trials_planned": len([r for r in rows if r.supported]),
        "trials_executed": len(executed),
        "trials_skipped": sum(1 for r in supported if r.status == TrialStatus.SKIPPED.value),
        "trials_not_run": sum(1 for r in supported if r.outcome_class == "NOT_RUN"),
        "outcomes": dict(sorted(counts.items())),
        "strict_rsr": _rate(verified, eligible),
        "strict_rsr_check": strict_from_summary,  # same value from summarize_repairs
        "e2e_rsr": _rate(verified, len(executed)),
        "first_attempt_sr": _rate(sum(1 for r in executed if r.first_attempt_success), eligible),
        "patch_generation_rate": patch[0]["patch_generation_rate"] if len(patch) == 1 else None,
        "patch_application_rate": patch[0]["patch_application_rate"] if len(patch) == 1 else None,
        "schema_validation_rate": _rate(sum(r.schema_valid_steps for r in executed), patch_steps),
        "regression_rate": _rate(sum(r.regressions for r in executed), patched_runs),
        "attempts_to_success": _dist(
            [float(r.attempts_to_success) for r in executed if r.success and r.attempts_to_success]
        ),
        "repair_latency_ms": _dist(
            [float(r.total_repair_ms) for r in executed if r.total_repair_ms is not None]
        ),
        "trial_latency_ms": _dist([float(r.trial_ms) for r in executed if r.trial_ms is not None]),
        "llm_latency_per_call_ms": round(
            sum(r.llm_latency_ms or 0 for r in with_calls) / sum(r.llm_calls for r in with_calls),
            1,
        )
        if with_calls
        else None,
        "input_tokens_per_trial": _dist([float(r.input_tokens or 0) for r in token_rows]),
        "output_tokens_per_trial": _dist([float(r.output_tokens or 0) for r in token_rows]),
        "token_coverage": _rate(len(token_rows), len(with_calls)),
        "container_peak_memory_bytes": _dist(
            [
                float(r.peak_container_memory_bytes)
                for r in executed
                if r.peak_container_memory_bytes
            ]
        ),
        "container_max_cpu_percent": _dist(
            [
                r.max_container_cpu_percent
                for r in executed
                if r.max_container_cpu_percent is not None
            ]
        ),
        "llm_memory_bytes": _dist(
            [float(r.llm_memory_bytes) for r in executed if r.llm_memory_bytes]
        ),
        "llm_vram_bytes": _dist([float(v) for v in vram]) if vram else "unavailable",
        "failure_taxonomy": {
            "repaired": verified,
            "repair_failed": counts.get("FAILED_MAX_ATTEMPTS", 0),
            "model_declined": counts.get("MODEL_DECLINED", 0),
            "invalid_output": counts.get("INVALID_OUTPUT", 0),
            "not_attempted": sum(counts.get(k, 0) for k in NOT_ATTEMPTED),
            "infrastructure": sum(counts.get(k, 0) for k in INFRASTRUCTURE),
            "unverified_pass": counts.get("PASSED_UNVERIFIED_BASELINE", 0),
        },
        "unsupported_cases": {
            "trials": len(unsupported),
            "acceptable_outcome": _rate(len(acceptable_hits), len(unsupported)),
            "false_repairs": sum(
                1 for r in unsupported if r.success and not _acceptable(r, acceptable)
            ),
        },
    }


def _acceptable(row: TrialRow, acceptable: Mapping[str, list[str]]) -> bool:
    return row.outcome_class in acceptable.get(row.case_id, [])


def compute_metrics(
    rows: list[TrialRow], records: ExperimentRecords, acceptable: Mapping[str, list[str]]
) -> dict[str, Any]:
    groups: dict[GroupKey, list[TrialRow]] = defaultdict(list)
    for row in rows:
        groups[group_key(row)].append(row)
    result: dict[str, Any] = {"groups": [], "by_category": []}
    for key in sorted(groups):
        members = groups[key]
        metrics = group_metrics(members, records, acceptable)
        metrics.update(model_key=key[0], feedback=key[1], patch_format=key[2])
        result["groups"].append(metrics)
        by_category: dict[str, list[TrialRow]] = defaultdict(list)
        for row in members:
            if row.supported:
                by_category[row.category].append(row)
        for category, cat_rows in sorted(by_category.items()):
            executed = [r for r in cat_rows if r.status in {s.value for s in EXECUTED_STATUSES}]
            eligible = [r for r in executed if r.outcome_class in {k.value for k in ELIGIBLE}]
            result["by_category"].append(
                {
                    "model_key": key[0],
                    "feedback": key[1],
                    "patch_format": key[2],
                    "category": category,
                    "e2e_rsr": _rate(sum(r.success for r in executed), len(executed)),
                    "strict_rsr": _rate(sum(r.success for r in eligible), len(eligible)),
                    "mean_attempts_to_success": round(
                        mean(
                            [
                                r.attempts_to_success
                                for r in executed
                                if r.success and r.attempts_to_success
                            ]
                        ),
                        2,
                    )
                    if any(r.success for r in executed)
                    else None,
                }
            )
    return result


# ------------------------------------------------------------------ paired comparisons
FACTORS = {"feedback": 1, "patch_format": 2, "model": 0}


def paired_comparisons(rows: list[TrialRow]) -> list[dict[str, Any]]:
    """Compare conditions that differ in exactly one factor, paired by (case, repetition).

    Unit of pairing: the same case and repetition index under both conditions (supported,
    executed trials only). McNemar uses discordant pairs; the CI of the difference in
    end-to-end success resamples cases (cluster bootstrap). Holm adjustment per factor family.
    """
    index: dict[GroupKey, dict[tuple[str, int], TrialRow]] = defaultdict(dict)
    for row in rows:
        if row.supported and row.status in {s.value for s in EXECUTED_STATUSES}:
            index[group_key(row)][(row.case_id, row.repetition)] = row
    comparisons: list[dict[str, Any]] = []
    keys = sorted(index)
    for factor, position in FACTORS.items():
        family: list[dict[str, Any]] = []
        for i, a in enumerate(keys):
            for b in keys[i + 1 :]:
                differing = [j for j in range(3) if a[j] != b[j]]
                if differing != [position]:
                    continue
                shared = sorted(set(index[a]) & set(index[b]))
                if not shared:
                    continue
                pairs: dict[str, list[tuple[float, float]]] = defaultdict(list)
                b_count = c_count = 0
                for unit in shared:
                    sa, sb = index[a][unit].success, index[b][unit].success
                    pairs[unit[0]].append((float(sa), float(sb)))
                    b_count += int(sa and not sb)
                    c_count += int(sb and not sa)
                rate_a = sum(index[a][u].success for u in shared) / len(shared)
                rate_b = sum(index[b][u].success for u in shared) / len(shared)
                low, high = cluster_bootstrap_difference(pairs)
                family.append(
                    {
                        "factor": factor,
                        "a": dict(zip(("model_key", "feedback", "patch_format"), a, strict=True)),
                        "b": dict(zip(("model_key", "feedback", "patch_format"), b, strict=True)),
                        "pairs": len(shared),
                        "cases": len(pairs),
                        "success_a": round(rate_a, 4),
                        "success_b": round(rate_b, 4),
                        "difference": round(rate_a - rate_b, 4),
                        "difference_ci95": [low, high],
                        "discordant_a_only": b_count,
                        "discordant_b_only": c_count,
                        "mcnemar_p": round(mcnemar_exact(b_count, c_count), 6),
                    }
                )
        adjusted = holm({str(n): c["mcnemar_p"] for n, c in enumerate(family)})
        for n, comparison in enumerate(family):
            comparison["mcnemar_p_holm"] = adjusted[str(n)]
        comparisons += family
    return comparisons


def case_level_rates(rows: Iterable[TrialRow]) -> dict[str, Any]:
    """Overall end-to-end success with a case-cluster bootstrap CI (repetitions clustered)."""
    clusters: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        if row.supported and row.status in {s.value for s in EXECUTED_STATUSES}:
            clusters[row.case_id].append(float(row.success))
    values = [v for c in clusters.values() for v in c]
    low, high = cluster_bootstrap_mean(clusters)
    return {
        "trials": len(values),
        "cases": len(clusters),
        "e2e_rsr": round(sum(values) / len(values), 4) if values else None,
        "cluster_bootstrap_ci95": [low, high],
        "median_case_success": median([sum(c) / len(c) for c in clusters.values()])
        if clusters
        else None,
    }


def rows_as_dicts(rows: list[TrialRow]) -> list[dict[str, Any]]:
    return [asdict(r) for r in rows]
