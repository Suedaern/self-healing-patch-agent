"""Snapshot (and compare) the files the context builder selects for every benchmark case.

    G=tests/fixtures/context
    python scripts/context_snapshot.py --version v1 --check $G/context_v1_golden.json
    python scripts/context_snapshot.py --version v2 --output $G/context_v2_golden.json
    python scripts/context_snapshot.py --diff $G/context_v1_golden.json $G/context_v2_golden.json

``--check`` exits with 1 if the current selection differs from the golden file.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, cast

from app.benchmark.context_snapshot import benchmark_snapshot, diff_snapshots
from app.benchmark.dataset import load_benchmark
from app.services.context_builder import CONTEXT_BUILDER_VERSIONS, ContextBuilderVersion


def _dump(data: Any) -> bytes:
    return (json.dumps(data, indent=1, sort_keys=True) + "\n").encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", type=Path, default=Path("benchmark/v1"))
    parser.add_argument("--version", choices=CONTEXT_BUILDER_VERSIONS, default="v1")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--check", type=Path, default=None, metavar="GOLDEN")
    parser.add_argument("--diff", type=Path, nargs=2, default=None, metavar=("OLD", "NEW"))
    args = parser.parse_args(argv)

    if args.diff:
        old, new = (json.loads(p.read_bytes()) for p in args.diff)
        print(json.dumps(diff_snapshots(old, new), indent=2))
        return 0

    version = cast(ContextBuilderVersion, args.version)
    snapshot = benchmark_snapshot(load_benchmark(args.benchmark), version)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(_dump(snapshot))
        print(f"{len(snapshot['cases'])} cases -> {args.output}")
    if args.check:
        golden = json.loads(args.check.read_bytes())
        changes = diff_snapshots(golden, snapshot)
        if golden != snapshot:
            print(json.dumps(changes or {"metadata": "differs"}, indent=2))
            return 1
        print(f"identical to {args.check} ({len(snapshot['cases'])} cases)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
