"""Build a benchmark version: generate CI logs from real runs, snapshot commits and manifest.

Run after adding or editing cases (never during an experiment)::

    python scripts/build_benchmark.py                      # Docker runner (default)
    python scripts/build_benchmark.py --regenerate-logs     # re-create all generated logs

CI logs are produced by actually running the buggy snapshot in the Docker test image, so the
agent sees a real failure log. Afterwards ``scripts/validate_benchmark.py`` checks every case.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from app.benchmark.dataset import BenchmarkError
from app.benchmark.local_runner import LocalPytestRunner
from app.benchmark.validation import build_benchmark
from app.domain.testing import ProjectTestRunner
from app.infrastructure.docker.test_runner import DockerRunnerConfig, DockerTestRunner


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build a benchmark version.")
    parser.add_argument("--root", type=Path, default=Path("benchmark/v1"))
    parser.add_argument("--name", default="shpa-bench")
    parser.add_argument("--version", default="1.0.0")
    parser.add_argument("--runner", choices=("docker", "local"), default="docker")
    parser.add_argument("--image", default="self-healing-test-runner:py3.13")
    parser.add_argument("--regenerate-logs", action="store_true")
    args = parser.parse_args(argv)
    runner: ProjectTestRunner = (
        DockerTestRunner(DockerRunnerConfig(image=args.image, test_timeout_seconds=120))
        if args.runner == "docker"
        else LocalPytestRunner()
    )
    try:
        digest = build_benchmark(
            args.root,
            runner,
            name=args.name,
            version=args.version,
            regenerate_logs=args.regenerate_logs,
        )
    except BenchmarkError as exc:
        for problem in exc.problems:
            print(f"ERROR {problem}", file=sys.stderr)
        return 1
    print(f"manifest written; benchmark sha256 {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
