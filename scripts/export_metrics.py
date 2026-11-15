"""Export analysis measurement records (``analysis_records``) to CSV or JSONL.

Examples::

    python scripts/export_metrics.py --output results/analysis.csv
    python scripts/export_metrics.py --experiment-id qwen-7b-t0 --format jsonl --output qwen.jsonl
    python scripts/export_metrics.py --database-url sqlite:///./data/app.db --include-result
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from app.core.config import get_settings
from app.infrastructure.database.engine import Database
from app.infrastructure.database.repositories import AnalysisRecordRepository
from app.services.metrics_export import write_csv, write_jsonl


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--database-url", default=None, help="defaults to DATABASE_URL")
    parser.add_argument("--experiment-id", default=None)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--format", choices=("csv", "jsonl"), default="csv")
    parser.add_argument("--output", type=Path, default=None, help="defaults to stdout")
    parser.add_argument("--include-result", action="store_true", help="CSV: add result_json")
    args = parser.parse_args(argv)

    database = Database(args.database_url or get_settings().database_url)
    try:
        database.create_schema()
        with database.session() as session:
            records = AnalysisRecordRepository(session).list_records(
                run_id=args.run_id, experiment_id=args.experiment_id
            )
    finally:
        database.dispose()

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        handle = args.output.open("w", encoding="utf-8", newline="")
    else:
        handle = sys.stdout
    try:
        if args.format == "csv":
            count = write_csv(records, handle, include_result=args.include_result)
        else:
            count = write_jsonl(records, handle)
    finally:
        if args.output:
            handle.close()
    print(f"exported {count} record(s)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
