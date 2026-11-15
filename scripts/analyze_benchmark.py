"""Recompute reports (metrics, comparisons, CSV/JSONL) for an experiment directory.

python scripts/analyze_benchmark.py data/benchmarks/pilot-20261115T120000-abc123
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.benchmark.dataset import load_benchmark
from app.benchmark.report import write_reports


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Analyse a benchmark experiment.")
    parser.add_argument("directory", type=Path)
    parser.add_argument("--benchmark", type=Path, default=None)
    args = parser.parse_args(argv)
    config = json.loads((args.directory / "config.json").read_bytes())
    benchmark = load_benchmark(args.benchmark or Path(config["benchmark"]))
    summary = write_reports(args.directory, args.directory.name, benchmark)
    print(
        json.dumps(
            {
                "trial_status": summary["trial_status"],
                "overall_supported": summary["overall_supported"],
                "groups": summary["groups"],
            },
            indent=2,
            default=str,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
