"""Experiment reports: trials (CSV/JSONL), group metrics, paired comparisons, summary.

Every planned trial appears in ``trials.csv``, including skipped trials, harness errors and
trials that have not run yet (``outcome_class`` = SKIPPED / HARNESS_ERROR / NOT_RUN), so failed
or missing cases never disappear from the report.
"""

from __future__ import annotations

import csv
import json
from dataclasses import fields
from pathlib import Path
from typing import Any

from app.benchmark.dataset import Benchmark
from app.benchmark.environment import DETERMINISM_NOTE
from app.benchmark.metrics import (
    TrialRow,
    case_level_rates,
    compute_metrics,
    load_records,
    paired_comparisons,
    rows_as_dicts,
    trial_rows,
)
from app.benchmark.model_analysis import analyse_models
from app.benchmark.strategy_analysis import STRATEGY_ALIASES, STRATEGY_ORDER, analyse_strategies
from app.domain.models import (
    AnalysisRecord,
    PatchAttemptDiagnostic,
    PatchRecord,
    RepairOutcome,
    TestRecord,
    TrialExecution,
)
from app.infrastructure.database.engine import Database
from app.infrastructure.database.repositories import (
    AnalysisRecordRepository,
    ExperimentRunRepository,
    PatchAttemptDiagnosticRepository,
    PatchRecordRepository,
    RepairOutcomeRepository,
    TestRecordRepository,
    TrialExecutionRepository,
)
from app.services.metrics_export import write_csv

DB_NAME = "experiment.db"


def _write_json(path: Path, data: Any) -> None:
    path.write_bytes(json.dumps(data, indent=2, default=str, ensure_ascii=False).encode() + b"\n")


def write_trials(directory: Path, rows: list[TrialRow]) -> None:
    names = [f.name for f in fields(TrialRow)]
    with (directory / "trials.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=names)
        writer.writeheader()
        for row in rows_as_dicts(rows):
            writer.writerow({k: "" if v is None else v for k, v in row.items()})
    with (directory / "trials.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows_as_dicts(rows):
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def _flat_metrics(groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    flat = []
    for g in groups:
        flat.append(
            {
                "model_key": g["model_key"],
                "feedback": g["feedback"],
                "patch_format": g["patch_format"],
                "trials_executed": g["trials_executed"],
                "trials_skipped": g["trials_skipped"],
                "strict_rsr": g["strict_rsr"]["rate"],
                "strict_rsr_ci_low": g["strict_rsr"]["ci95"][0],
                "strict_rsr_ci_high": g["strict_rsr"]["ci95"][1],
                "e2e_rsr": g["e2e_rsr"]["rate"],
                "e2e_rsr_ci_low": g["e2e_rsr"]["ci95"][0],
                "e2e_rsr_ci_high": g["e2e_rsr"]["ci95"][1],
                "first_attempt_sr": g["first_attempt_sr"]["rate"],
                "patch_generation_rate": g["patch_generation_rate"],
                "patch_application_rate": g["patch_application_rate"],
                "schema_validation_rate": g["schema_validation_rate"]["rate"],
                "regression_rate": g["regression_rate"]["rate"],
                "mean_attempts_to_success": g["attempts_to_success"]["mean"],
                "median_repair_ms": g["repair_latency_ms"]["median"],
                "p90_repair_ms": g["repair_latency_ms"]["p90"],
                "llm_latency_per_call_ms": g["llm_latency_per_call_ms"],
                "mean_input_tokens": g["input_tokens_per_trial"]["mean"],
                "mean_output_tokens": g["output_tokens_per_trial"]["mean"],
                "median_container_memory_bytes": g["container_peak_memory_bytes"]["median"],
                "median_llm_memory_bytes": g["llm_memory_bytes"]["median"],
                "median_llm_vram_bytes": g["llm_vram_bytes"]["median"]
                if isinstance(g["llm_vram_bytes"], dict)
                else "unavailable",
                "unsupported_acceptable_rate": g["unsupported_cases"]["acceptable_outcome"]["rate"],
                "e2e_rsr_case_level": g["e2e_rsr_case_level"]["e2e_rsr"],
                "e2e_rsr_case_ci_low": g["e2e_rsr_case_level"]["cluster_bootstrap_ci95"][0],
                "e2e_rsr_case_ci_high": g["e2e_rsr_case_level"]["cluster_bootstrap_ci95"][1],
                "median_llm_load_ms": g["llm_load_ms_per_trial"]["median"],
                "llm_timeout_calls": g["timeouts"]["llm_calls"],
                "install_timeout_runs": g["timeouts"]["dependency_install_runs"],
                "test_timeout_runs": g["timeouts"]["test_runs"],
            }
        )
    return flat


def _write_executions(directory: Path, executions: list[TrialExecution]) -> None:
    """Actual execution order (one row per execution, re-executions included)."""
    if not executions:
        return
    names = list(TrialExecution.model_fields)
    with (directory / "executions.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=names)
        writer.writeheader()
        for item in executions:
            data = item.model_dump(mode="json")
            writer.writerow({k: "" if data[k] is None else data[k] for k in names})


def _write_diagnostics(directory: Path, diagnostics: list[PatchAttemptDiagnostic]) -> None:
    """Patch-attempt diagnostics (already redacted and size-limited when recorded)."""
    if not diagnostics:
        return
    with (directory / "patch_diagnostics.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for item in diagnostics:
            fh.write(json.dumps(item.model_dump(mode="json"), ensure_ascii=False) + "\n")


def write_reports(directory: Path, experiment_run_id: str, benchmark: Benchmark) -> dict[str, Any]:
    database = Database(f"sqlite:///{(directory / DB_NAME).as_posix()}")
    try:
        records = load_records(database, experiment_run_id)
        with database.session() as session:
            run = ExperimentRunRepository(session).get(experiment_run_id)
            tables: dict[str, tuple[list[Any], type[Any]]] = {
                "analysis": (
                    AnalysisRecordRepository(session).list_records(experiment_id=experiment_run_id),
                    AnalysisRecord,
                ),
                "patch": (
                    PatchRecordRepository(session).list_records(experiment_id=experiment_run_id),
                    PatchRecord,
                ),
                "test": (
                    TestRecordRepository(session).list_records(experiment_id=experiment_run_id),
                    TestRecord,
                ),
                "repair": (
                    RepairOutcomeRepository(session).list_records(experiment_id=experiment_run_id),
                    RepairOutcome,
                ),
            }
            executions = TrialExecutionRepository(session).list_for_experiment(experiment_run_id)
            diagnostics = PatchAttemptDiagnosticRepository(session).list_records(
                experiment_id=experiment_run_id
            )
    finally:
        database.dispose()
    if run is None:
        raise ValueError(f"no experiment {experiment_run_id} in {directory}")
    acceptable = {c.case_id: list(c.meta.acceptable_outcomes or []) for c in benchmark.cases}
    rows = trial_rows(records)
    metrics = compute_metrics(rows, records, acceptable)
    comparisons = paired_comparisons(rows)
    write_trials(directory, rows)
    _write_json(directory / "metrics.json", metrics)
    flat = _flat_metrics(metrics["groups"])
    if flat:
        with (directory / "metrics.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(flat[0]))
            writer.writeheader()
            writer.writerows([{k: "" if v is None else v for k, v in r.items()} for r in flat])
    _write_json(directory / "comparisons.json", comparisons)
    strategies = {STRATEGY_ALIASES.get(r.feedback, r.feedback) for r in rows}
    if len(strategies & set(STRATEGY_ORDER)) >= 2:
        per_call = {t.id: list((t.llm_metrics or {}).get("per_call") or []) for t in records.trials}
        _write_json(directory / "strategy_analysis.json", analyse_strategies(rows, per_call))
    model_keys = list(dict.fromkeys(m.get("key") for m in (run.config or {}).get("models", [])))
    if len({r.model_key for r in rows}) >= 2 and len(model_keys) == 2:
        switches = list((run.environment or {}).get("model_switches") or [])
        _write_json(directory / "model_analysis.json", analyse_models(rows, model_keys, switches))
    _write_executions(directory, executions)
    _write_diagnostics(directory, diagnostics)
    for table, (items, model) in tables.items():
        with (directory / f"{table}.csv").open("w", encoding="utf-8", newline="") as handle:
            write_csv(items, handle, model=model)
    status_counts: dict[str, int] = {}
    for t in records.trials:
        status_counts[t.status.value] = status_counts.get(t.status.value, 0) + 1
    summary = {
        "experiment_run_id": run.id,
        "name": run.name,
        "status": run.status,
        "config_sha256": run.config_sha256,
        "benchmark": {
            "name": run.benchmark_name,
            "version": run.benchmark_version,
            "sha256": run.benchmark_sha256,
        },
        "git_commit": run.git_commit,
        "git_dirty": run.git_dirty,
        "created_at": run.created_at,
        "finished_at": run.finished_at,
        "wall_clock_seconds": round((run.finished_at - run.created_at).total_seconds(), 1)
        if run.finished_at and run.created_at
        else None,
        "system_version": (run.environment or {}).get("system_version"),
        "warmup": (run.environment or {}).get("warmup"),
        "trials_planned": run.trials_planned,
        "trial_status": status_counts,
        "overall_supported": case_level_rates(rows),
        "groups": flat,
        "environment": run.environment,
        "determinism_note": DETERMINISM_NOTE,
        "oracle_note": "Oracle trials replay the reference fix to validate the harness; they "
        "are an upper bound, not a model result.",
    }
    _write_json(directory / "summary.json", summary)
    return summary
