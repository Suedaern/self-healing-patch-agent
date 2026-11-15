"""Export measurement records (analysis or patch steps) to CSV/JSONL, or print rate summaries.

Examples::

    python scripts/export_metrics.py --output results/analysis.csv
    python scripts/export_metrics.py --table patch --output results/patches.csv
    python scripts/export_metrics.py --table patch --experiment-id qwen-7b --format jsonl
    python scripts/export_metrics.py --table test --output results/tests.csv
    python scripts/export_metrics.py --table repair --output results/repairs.csv
    python scripts/export_metrics.py --summary   # PGR / PAR / Repair Success Rate per model+format
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TextIO

from pydantic import BaseModel

from app.core.config import get_settings
from app.domain.models import (
    AnalysisRecord,
    PatchRecord,
    PullRequestOperation,
    RepairOutcome,
    Run,
    TestRecord,
)
from app.infrastructure.database.engine import Database
from app.infrastructure.database.migrator import upgrade_database
from app.infrastructure.database.repositories import (
    AnalysisRecordRepository,
    PatchRecordRepository,
    PullRequestOperationRepository,
    RepairOutcomeRepository,
    RunRepository,
    TestRecordRepository,
)
from app.services.metrics_export import write_csv, write_jsonl
from app.services.metrics_summary import (
    summarize_analyses,
    summarize_operations,
    summarize_patches,
    summarize_repairs,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export measurement records.")
    parser.add_argument("--database-url", default=None, help="defaults to DATABASE_URL")
    parser.add_argument(
        "--table",
        choices=("analysis", "patch", "test", "repair", "pr", "run"),
        default="analysis",
    )
    parser.add_argument("--experiment-id", default=None)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--format", choices=("csv", "jsonl"), default="csv")
    parser.add_argument("--output", type=Path, default=None, help="defaults to stdout")
    parser.add_argument("--include-result", action="store_true", help="CSV: add result_json")
    parser.add_argument("--summary", action="store_true", help="print aggregate rates as JSON")
    args = parser.parse_args(argv)

    database = Database(args.database_url or get_settings().database_url)
    try:
        upgrade_database(database.engine)
        with database.session() as session:
            analyses = AnalysisRecordRepository(session).list_records(
                run_id=args.run_id, experiment_id=args.experiment_id
            )
            patches = PatchRecordRepository(session).list_records(
                run_id=args.run_id, experiment_id=args.experiment_id
            )
            tests = TestRecordRepository(session).list_records(
                run_id=args.run_id, experiment_id=args.experiment_id
            )
            repairs = [
                r
                for r in RepairOutcomeRepository(session).list_records(
                    experiment_id=args.experiment_id
                )
                if args.run_id is None or r.run_id == args.run_id
            ]
            operations = [
                o
                for o in PullRequestOperationRepository(session).list_records(
                    experiment_id=args.experiment_id
                )
                if args.run_id is None or o.run_id == args.run_id
            ]
            runs = [
                r
                for r in RunRepository(session).list_all()
                if args.run_id is None or r.id == args.run_id
            ]
    finally:
        database.dispose()

    handle: TextIO
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        handle = args.output.open("w", encoding="utf-8", newline="")
    else:
        handle = sys.stdout
    try:
        if args.summary:
            json.dump(
                {
                    "analysis": summarize_analyses(analyses),
                    "patch": summarize_patches(patches),
                    "repair": summarize_repairs(repairs, analyses),
                    "operations": summarize_operations(repairs, operations, runs),
                },
                handle,
                indent=2,
            )
            handle.write("\n")
            count = len(analyses) + len(patches) + len(repairs)
        else:
            tables: dict[str, tuple[list[BaseModel], type[BaseModel]]] = {
                "analysis": (list(analyses), AnalysisRecord),
                "patch": (list(patches), PatchRecord),
                "test": (list(tests), TestRecord),
                "repair": (list(repairs), RepairOutcome),
                "pr": (list(operations), PullRequestOperation),
                "run": (list(runs), Run),
            }
            records, model = tables[args.table]
            if args.format == "csv":
                count = write_csv(records, handle, include_result=args.include_result, model=model)
            else:
                count = write_jsonl(records, handle)
    finally:
        if args.output:
            handle.close()
    print(f"exported {count} record(s)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
