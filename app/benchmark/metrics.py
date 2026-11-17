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
from app.benchmark.taxonomy import attempt_codes, family, trial_code
from app.domain.enums import AnalysisOutcome, PatchOutcome, RepairOutcomeKind, TrialStatus
from app.domain.models import (
    AnalysisRecord,
    BenchmarkTrial,
    PatchAttemptDiagnostic,
    PatchRecord,
    RepairOutcome,
    TestRecord,
)
from app.domain.testing import RepairVerdict, TestKind
from app.infrastructure.database.engine import Database
from app.infrastructure.database.repositories import (
    AnalysisRecordRepository,
    BenchmarkTrialRepository,
    ExperimentRunRepository,
    PatchAttemptDiagnosticRepository,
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
    # Added for FAZ 7B (defaults keep FAZ 7A trial files loadable).
    context_builder: str = "v1"
    failure_code: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    llm_failed_calls: int | None = None
    llm_timeouts: int | None = None
    llm_load_ms: int | None = None
    llm_prompt_eval_ms: int | None = None
    llm_eval_ms: int | None = None
    llm_provider_total_ms: int | None = None
    install_timeouts: int = 0
    test_timeouts: int = 0
    infra_error_codes: str | None = None
    # Added for FAZ 7C-0 (outcome-taxonomy-v1, ordering, connection and cgroup measurements).
    outcome_code: str | None = None
    outcome_family: str | None = None
    attempt_codes: str | None = None  # comma-separated, in attempt order
    strict_eligible: bool = False
    planned_position: int | None = None
    llm_client_overhead_ms: int | None = None
    cgroup_memory_peak_bytes: int | None = None
    cgroup_cpu_usage_usec: int | None = None
    # Added for FAZ 7C-1.5: first-step identity and prompt-cache covariates. Hashes compare
    # strategies of the same (case, repetition); timings indicate the inferred cache state.
    analysis_input_sha256: str | None = None
    analysis_output_sha256: str | None = None
    analysis_prompt_eval_ms: int | None = None
    analysis_load_ms: int | None = None
    analysis_global_sequence: int | None = None
    analysis_same_input_as_previous_call: bool | None = None
    first_patch_input_sha256: str | None = None
    first_patch_output_sha256: str | None = None
    first_attempt_code: str | None = None
    llm_reset_unloaded: bool | None = None
    # Added for FAZ 7D-1: physical HTTP requests behind the logical LLM calls (retries
    # visible), token rates of the trial's successful calls, model block of the plan.
    llm_http_requests: int | None = None
    llm_http_retries: int | None = None
    llm_calls_retried_then_ok: int | None = None
    llm_prompt_tokens_per_s: float | None = None
    llm_output_tokens_per_s: float | None = None


def token_rates(per_call: list[dict[str, Any]]) -> tuple[float | None, float | None]:
    """(prompt tokens/s, output tokens/s) over the successful calls that report both the token
    count and the phase duration; ``None`` if no call does. Ratio of sums, so long calls weigh
    more. ``prompt_eval_count`` may exclude prompt tokens served from the prompt cache."""
    prompt = [
        (c["input_tokens"], (c.get("timings_ms") or {}).get("prompt_eval"))
        for c in per_call
        if not c.get("error_code") and c.get("input_tokens")
    ]
    output = [
        (c["output_tokens"], (c.get("timings_ms") or {}).get("eval"))
        for c in per_call
        if not c.get("error_code") and c.get("output_tokens")
    ]

    def rate(pairs: list[tuple[int, int | None]]) -> float | None:
        known = [(n, ms) for n, ms in pairs if ms]
        if not known:
            return None
        return round(sum(n for n, _ in known) / (sum(ms for _, ms in known) / 1000), 2)

    return rate(prompt), rate(output)


@dataclass(slots=True)
class ExperimentRecords:
    trials: list[BenchmarkTrial]
    outcomes: dict[str, RepairOutcome] = field(default_factory=dict)
    analyses: dict[str, list[AnalysisRecord]] = field(default_factory=dict)
    patches: dict[str, list[PatchRecord]] = field(default_factory=dict)
    tests: dict[str, list[TestRecord]] = field(default_factory=dict)
    context_builder: str = "v1"
    diagnostics: dict[str, list[PatchAttemptDiagnostic]] = field(default_factory=dict)


def load_records(database: Database, experiment_run_id: str) -> ExperimentRecords:
    """Only the run that a trial finally points to counts (abandoned re-executions do not)."""
    with database.session() as session:
        trials = BenchmarkTrialRepository(session).list_for_experiment(experiment_run_id)
        run_ids = {t.run_id for t in trials if t.run_id}
        run = ExperimentRunRepository(session).get(experiment_run_id)
        system = ((run.environment or {}).get("system_version") or {}) if run else {}
        records = ExperimentRecords(trials, context_builder=system.get("context_builder", "v1"))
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
        for d in PatchAttemptDiagnosticRepository(session).list_records(
            experiment_id=experiment_run_id
        ):
            if d.run_id in run_ids:
                records.diagnostics.setdefault(d.run_id, []).append(d)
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
        llm = trial.llm_metrics or {}
        install_timeouts = sum(1 for t in tests if t.install_status == "timeout")
        test_timeouts = sum(1 for t in tests if t.timed_out)
        infra_codes = sorted({t.infra_error_code for t in tests if t.infra_error_code})
        memories = [t.peak_memory_bytes for t in tests if t.peak_memory_bytes]
        cpus = [t.max_cpu_percent for t in tests if t.max_cpu_percent is not None]
        cgroup_peaks = [t.cgroup_memory_peak_bytes for t in tests if t.cgroup_memory_peak_bytes]
        cgroup_cpu = [t.cgroup_cpu_usage_usec for t in tests if t.cgroup_cpu_usage_usec]
        codes = attempt_codes(patches, tests)
        code = trial_code(trial, outcome, analyses, codes, llm)
        first_call = (llm.get("per_call") or [{}])[0]
        first_timings = first_call.get("timings_ms") or {}
        ordered = sorted(patches, key=lambda p: (p.attempt_number or 0, p.created_at))
        diags = sorted(
            records.diagnostics.get(run_id, []) if run_id else [],
            key=lambda d: (d.attempt_number or 0, d.created_at),
        )
        reset = llm.get("reset")
        prompt_rate, output_rate = token_rates(llm.get("per_call") or [])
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
                context_builder=records.context_builder,
                failure_code=failure_code(
                    cls, trial.error, llm, install_timeouts, test_timeouts, infra_codes
                ),
                started_at=trial.started_at.isoformat() if trial.started_at else None,
                finished_at=trial.finished_at.isoformat() if trial.finished_at else None,
                llm_failed_calls=llm.get("failed_calls"),
                llm_timeouts=llm.get("timeouts"),
                llm_load_ms=llm.get("load_ms"),
                llm_prompt_eval_ms=llm.get("prompt_eval_ms"),
                llm_eval_ms=llm.get("eval_ms"),
                llm_provider_total_ms=llm.get("provider_total_ms"),
                install_timeouts=install_timeouts,
                test_timeouts=test_timeouts,
                infra_error_codes=",".join(infra_codes) or None,
                outcome_code=code,
                outcome_family=family(code),
                attempt_codes=",".join(codes) or None,
                strict_eligible=cls in {k.value for k in ELIGIBLE},
                planned_position=trial.planned_position,
                llm_client_overhead_ms=llm.get("client_overhead_ms"),
                # Sums over the trial's test runs (baseline + patched): total container
                # CPU time; peak = the largest single run.
                cgroup_memory_peak_bytes=max(cgroup_peaks) if cgroup_peaks else None,
                cgroup_cpu_usage_usec=sum(cgroup_cpu) if cgroup_cpu else None,
                analysis_input_sha256=first_call.get("input_sha256"),
                analysis_output_sha256=first_call.get("output_sha256"),
                analysis_prompt_eval_ms=first_timings.get("prompt_eval"),
                analysis_load_ms=first_timings.get("load"),
                analysis_global_sequence=first_call.get("global_sequence"),
                analysis_same_input_as_previous_call=first_call.get("same_input_as_previous_call"),
                first_patch_input_sha256=ordered[0].input_sha256 if ordered else None,
                first_patch_output_sha256=diags[0].raw_output_sha256 if diags else None,
                first_attempt_code=codes[0] if codes else None,
                llm_reset_unloaded=reset.get("unloaded") if isinstance(reset, dict) else None,
                llm_http_requests=llm.get("http_requests"),
                llm_http_retries=llm.get("http_retries"),
                llm_calls_retried_then_ok=llm.get("calls_retried_then_ok"),
                llm_prompt_tokens_per_s=prompt_rate,
                llm_output_tokens_per_s=output_rate,
            )
        )
    return rows


def failure_code(
    outcome: str,
    error: str | None,
    llm: Mapping[str, Any],
    install_timeouts: int,
    test_timeouts: int,
    infra_codes: list[str],
) -> str | None:
    """A single machine-readable reason for a trial that did not end VERIFIED.

    Precedence: harness exception > LLM timeout > other LLM error > dependency-installation
    timeout > test timeout > infrastructure code > the outcome class itself.
    """
    if outcome == K.VERIFIED.value:
        return None
    if outcome in ("SKIPPED", "NOT_RUN"):
        return outcome.lower()
    if outcome == "HARNESS_ERROR":
        return f"harness_error:{(error or 'unknown').split(':', 1)[0]}"
    if llm.get("timeouts"):
        return "llm_timeout"
    if errors := llm.get("errors"):
        return str(sorted(errors)[0])
    if install_timeouts:
        return "install_timeout"
    if test_timeouts:
        return "test_timeout"
    if infra_codes:
        return infra_codes[0]
    return outcome.lower()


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
    codes: dict[str, int] = defaultdict(int)
    for r in executed:
        if r.failure_code:
            codes[r.failure_code] += 1
    measured = [r for r in executed if r.llm_timeouts is not None]
    return {
        "trials_planned": len([r for r in rows if r.supported]),
        "trials_executed": len(executed),
        "trials_skipped": sum(1 for r in supported if r.status == TrialStatus.SKIPPED.value),
        "trials_not_run": sum(1 for r in supported if r.outcome_class == "NOT_RUN"),
        "outcomes": dict(sorted(counts.items())),
        "strict_rsr": _rate(verified, eligible),
        "strict_rsr_check": strict_from_summary,  # same value from summarize_repairs
        "e2e_rsr": _rate(verified, len(executed)),
        # Inferential estimate: cases are the unit (repetitions averaged within a case).
        "e2e_rsr_case_level": case_level_rates(executed),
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
        "llm_load_ms_per_trial": _dist(
            [float(r.llm_load_ms) for r in executed if r.llm_load_ms is not None]
        ),
        "llm_provider_total_ms_per_trial": _dist(
            [
                float(r.llm_provider_total_ms)
                for r in executed
                if r.llm_provider_total_ms is not None
            ]
        ),
        "timeouts": {
            "llm_calls": sum(r.llm_timeouts or 0 for r in measured),
            "llm_trials": sum(1 for r in measured if r.llm_timeouts),
            "llm_measured_trials": len(measured),
            "dependency_install_runs": sum(r.install_timeouts for r in executed),
            "test_runs": sum(r.test_timeouts for r in executed),
        },
        "failure_codes": dict(sorted(codes.items())),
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
    """Compare conditions that differ in exactly one factor within one experiment.

    Pairing: same case and repetition index under both conditions (supported, executed trials
    only). Inference uses the CASE as the unit (repetitions are not independent): see
    ``paired_case_comparison``. Holm adjustment per factor family on the case-level p-values.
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
                result = paired_case_comparison(index[a], index[b])
                if result is None:
                    continue
                family.append(
                    {
                        "factor": factor,
                        "a": dict(zip(("model_key", "feedback", "patch_format"), a, strict=True)),
                        "b": dict(zip(("model_key", "feedback", "patch_format"), b, strict=True)),
                        **result,
                    }
                )
        _holm_into(family)
        comparisons += family
    return comparisons


def paired_case_comparison(
    a: Mapping[tuple[str, int], TrialRow], b: Mapping[tuple[str, int], TrialRow]
) -> dict[str, Any] | None:
    """Paired comparison of two conditions on the (case, repetition) units they share.

    - Per case, success is averaged over its shared repetitions (case = statistical unit).
    - ``sign_test_p``: exact two-sided sign test on the cases whose averages differ (with one
      repetition this equals the exact McNemar test on cases).
    - ``difference_ci95``: case-cluster bootstrap of the difference in success.
    - ``trial_level_mcnemar_p``: descriptive only; it treats repetitions as independent.
    """
    shared = sorted(set(a) & set(b))
    if not shared:
        return None
    pairs: dict[str, list[tuple[float, float]]] = defaultdict(list)
    b_trials = c_trials = 0
    for unit in shared:
        sa, sb = a[unit].success, b[unit].success
        pairs[unit[0]].append((float(sa), float(sb)))
        b_trials += int(sa and not sb)
        c_trials += int(sb and not sa)
    case_a = {c: mean(x for x, _ in v) for c, v in pairs.items()}
    case_b = {c: mean(y for _, y in v) for c, v in pairs.items()}
    a_better = sorted(c for c in pairs if case_a[c] > case_b[c])
    b_better = sorted(c for c in pairs if case_b[c] > case_a[c])
    low, high = cluster_bootstrap_difference(pairs)
    rate_a = sum(case_a.values()) / len(pairs)
    rate_b = sum(case_b.values()) / len(pairs)
    return {
        "unit": "case",
        "cases": len(pairs),
        "pairs": len(shared),
        "repetitions_per_case": round(len(shared) / len(pairs), 2),
        "success_a": round(rate_a, 4),
        "success_b": round(rate_b, 4),
        "difference": round(rate_a - rate_b, 4),
        "difference_ci95": [low, high],
        "cases_a_better": a_better,
        "cases_b_better": b_better,
        "sign_test_p": round(mcnemar_exact(len(a_better), len(b_better)), 6),
        "trial_discordant_a_only": b_trials,
        "trial_discordant_b_only": c_trials,
        "trial_level_mcnemar_p": round(mcnemar_exact(b_trials, c_trials), 6),
    }


def _holm_into(family: list[dict[str, Any]]) -> None:
    adjusted = holm({str(n): c["sign_test_p"] for n, c in enumerate(family)})
    for n, comparison in enumerate(family):
        comparison["sign_test_p_holm"] = adjusted[str(n)]


def compare_experiments(rows_a: list[TrialRow], rows_b: list[TrialRow]) -> list[dict[str, Any]]:
    """Paired comparison of two experiments (e.g. context builder v1 vs v2) per condition.

    Conditions are matched by (model, feedback, patch format); units by (case, repetition).
    Trials that are skipped, not run or harness errors stay visible in ``status_a/status_b``
    of the per-case listing. Holm adjustment over the compared conditions.
    """

    def index(rows: list[TrialRow]) -> dict[GroupKey, dict[tuple[str, int], TrialRow]]:
        result: dict[GroupKey, dict[tuple[str, int], TrialRow]] = defaultdict(dict)
        for row in rows:
            result[group_key(row)][(row.case_id, row.repetition)] = row
        return result

    all_a, all_b = index(rows_a), index(rows_b)
    family: list[dict[str, Any]] = []
    for key in sorted(set(all_a) & set(all_b)):

        def executed(group: dict[tuple[str, int], TrialRow]) -> dict[tuple[str, int], TrialRow]:
            return {
                u: r
                for u, r in group.items()
                if r.supported and r.status in {s.value for s in EXECUTED_STATUSES}
            }

        result = paired_case_comparison(executed(all_a[key]), executed(all_b[key]))
        units = sorted(set(all_a[key]) | set(all_b[key]))
        per_case = []
        for unit in units:
            ra, rb = all_a[key].get(unit), all_b[key].get(unit)
            either = ra or rb
            out_a = ra.outcome_class if ra else None
            out_b = rb.outcome_class if rb else None
            per_case.append(
                {
                    "case_id": unit[0],
                    "repetition": unit[1],
                    "supported": either.supported if either else None,
                    "outcome_a": out_a,
                    "outcome_b": out_b,
                    "status_a": ra.status if ra else None,
                    "status_b": rb.status if rb else None,
                    "changed": out_a != out_b,
                }
            )
        family.append(
            {
                "condition": dict(zip(("model_key", "feedback", "patch_format"), key, strict=True)),
                **(result or {"cases": 0, "sign_test_p": 1.0}),
                "changed_units": [c for c in per_case if c["changed"]],
                "units": per_case,
            }
        )
    _holm_into(family)
    return family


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
