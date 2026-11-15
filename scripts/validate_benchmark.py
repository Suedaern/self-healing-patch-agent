"""Validate a benchmark: schema, integrity hashes, uniqueness and (optionally) execution.

    python scripts/validate_benchmark.py                    # structure + hashes only
    python scripts/validate_benchmark.py --execute docker   # + baseline fails / reference passes
    python scripts/validate_benchmark.py --execute local    # same on the host (trusted cases only)

Exit code 0 only if every check passes. The category distribution is printed.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from app.benchmark.dataset import BenchmarkError, load_benchmark
from app.benchmark.local_runner import LocalPytestRunner
from app.benchmark.validation import check_cases
from app.domain.testing import ProjectTestRunner
from app.infrastructure.docker.test_runner import DockerRunnerConfig, DockerTestRunner


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a benchmark version.")
    parser.add_argument("--root", type=Path, default=Path("benchmark/v1"))
    parser.add_argument("--execute", choices=("none", "docker", "local"), default="none")
    parser.add_argument("--image", default="self-healing-test-runner:py3.13")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args(argv)
    try:
        benchmark = load_benchmark(args.root)
    except BenchmarkError as exc:
        for problem in exc.problems:
            print(f"ERROR {problem}", file=sys.stderr)
        return 1
    distribution = Counter((c.meta.category.value, c.meta.supported) for c in benchmark.cases)
    print(
        json.dumps(
            {
                "benchmark": benchmark.name,
                "version": benchmark.version,
                "sha256": benchmark.sha256,
                "cases": len(benchmark.cases),
                "distribution": {
                    f"{cat}{'' if sup else ' (unsupported)'}": n
                    for (cat, sup), n in sorted(distribution.items())
                },
                "warnings": benchmark.warnings,
            },
            indent=2,
        )
    )
    if args.execute == "none":
        return 0

    def factory() -> ProjectTestRunner:
        if args.execute == "docker":
            return DockerTestRunner(DockerRunnerConfig(image=args.image, test_timeout_seconds=120))
        return LocalPytestRunner()

    checks = check_cases(benchmark.cases, factory, workers=args.workers)
    failed = [c for c in checks if not c.ok]
    for check in failed:
        for problem in check.problems:
            print(f"ERROR {problem}", file=sys.stderr)
    print(f"execution checks: {len(checks) - len(failed)}/{len(checks)} cases valid")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
