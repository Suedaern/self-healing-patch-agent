"""Run a benchmark experiment matrix (resumable) and write the reports.

    python scripts/run_benchmark.py --config experiments/configs/pilot.yaml --dry-run
    python scripts/run_benchmark.py --config experiments/configs/smoke-oracle.yaml
    python scripts/run_benchmark.py --config experiments/configs/pilot.yaml \
        --resume pilot-20261115T120000-abc123

Models that are not installed in Ollama are never pulled: their trials are recorded as SKIPPED.
Re-running with ``--resume`` continues an interrupted experiment (completed trials are kept).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.benchmark.config import (
    ORDER_ALGORITHMS,
    expand,
    load_config,
    matrix_size,
    order_balance,
    plan_check,
    position_balance,
    schedule,
    schedule_sha256,
)
from app.benchmark.dataset import BenchmarkError
from app.benchmark.environment import ollama_models
from app.benchmark.executor import BenchmarkExecutor, ExperimentConfigMismatchError
from app.benchmark.report import write_reports
from app.benchmark.strategy_analysis import ANALYSIS_VERSION
from app.benchmark.taxonomy import TAXONOMY_VERSION


def write_plan(
    directory: Path, plan: dict[str, object], rows: list[dict[str, object]], order: str
) -> None:
    """Freeze a plan before a main experiment: configuration identity, planned order and the
    analysis versions that will be applied. Refuses to overwrite an existing frozen plan."""
    directory.mkdir(parents=True, exist_ok=False)
    frozen = {
        key: plan[key]
        for key in (
            "experiment",
            "experiment_run_id",
            "config_sha256",
            "benchmark",
            "system_version",
            "trials",
            "schedule_sha256",
            "plan_check",
            "position_balance",
        )
    }
    frozen["order_algorithm"] = ORDER_ALGORITHMS[order]
    frozen["analysis_version"] = ANALYSIS_VERSION
    frozen["taxonomy_version"] = TAXONOMY_VERSION
    (directory / "plan.json").write_bytes((json.dumps(frozen, indent=2) + "\n").encode())
    (directory / "schedule.json").write_bytes((json.dumps(rows, indent=2) + "\n").encode())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a benchmark experiment.")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--resume", default=None, metavar="EXPERIMENT_RUN_ID")
    parser.add_argument("--experiment-run-id", default=None)
    parser.add_argument("--max-trials", type=int, default=None, help="stop after N trials")
    parser.add_argument("--dry-run", action="store_true", help="validate and print the matrix")
    parser.add_argument(
        "--write-plan",
        type=Path,
        default=None,
        metavar="DIR",
        help="with --dry-run: freeze the planned order (plan.json + schedule.json) in DIR",
    )
    parser.add_argument(
        "--expect-schedule-sha256",
        default=None,
        help="refuse to run unless the planned order equals this frozen plan",
    )
    args = parser.parse_args(argv)

    config = load_config(args.config)
    executor = BenchmarkExecutor(config, output_dir=args.output_dir)
    try:
        benchmark, cases = executor.load()
    except BenchmarkError as exc:
        for problem in exc.problems:
            print(f"ERROR {problem}", file=sys.stderr)
        return 1
    size = matrix_size(config, len(cases))
    plan: dict[str, object] = {
        "experiment": config.name,
        "config_sha256": config.sha256(),
        "benchmark": f"{benchmark.name} {benchmark.version} ({benchmark.sha256[:12]})",
        "system_version": config.system_version(),
        "cases": len(cases),
        "models": [m.key for m in config.models],
        "feedback": config.feedback,
        "patch_formats": [f.value for f in config.patch_formats],
        "repetitions": config.repetitions,
        "trials": size,
        "warmup": config.warmup,
        "runner": config.runner,
        "order": config.order,
        "ollama_url": config.ollama_url,
        "llm_connection": config.llm_connection,
    }
    if args.dry_run:
        plan["case_ids"] = [c.case_id for c in cases]
        run_id = args.experiment_run_id or args.resume or "dry-run"
        planned = expand(config, cases, run_id)
        rows = schedule(planned)
        plan["experiment_run_id"] = run_id
        plan["schedule_sha256"] = schedule_sha256(rows)
        plan["plan_check"] = plan_check(planned, config, len(cases))
        plan["position_balance"] = position_balance(planned)
        plan["order_balance"] = order_balance(planned)
        plan["first_trials"] = [
            f"{t.position}:{t.feedback}/r{t.repetition}/{t.case.case_id}" for t in planned[:6]
        ]
        if any(m.provider == "ollama" for m in config.models):
            # Read-only check (GET /api/tags); missing models are reported, never pulled.
            installed = ollama_models(config.ollama_url)
            plan["models_installed"] = {
                m.key: (m.model in installed) if installed else "unknown (Ollama unreachable)"
                for m in config.models
                if m.provider == "ollama"
            }
    print(json.dumps(plan, indent=2))
    if args.dry_run:
        if args.write_plan is not None:
            write_plan(args.write_plan, plan, rows, config.order)
        return 0
    try:
        summary = executor.run(
            experiment_run_id=args.resume or args.experiment_run_id,
            resume=args.resume is not None,
            max_trials=args.max_trials,
            expected_schedule_sha256=args.expect_schedule_sha256,
        )
    except ExperimentConfigMismatchError as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2
    report = write_reports(summary.directory, summary.experiment_run_id, benchmark)
    print(
        json.dumps(
            {
                "experiment_run_id": summary.experiment_run_id,
                "directory": str(summary.directory),
                "trial_status": report["trial_status"],
                "overall_supported": report["overall_supported"],
            },
            indent=2,
            default=str,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
