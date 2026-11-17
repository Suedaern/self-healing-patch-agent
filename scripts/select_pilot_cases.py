"""Pre-registered, outcome-blind selection of pilot cases (FAZ 7D-0).

Rule (fixed before any 7B run, independent of every observed result):

1. Candidates: supported cases of the benchmark, minus the post-hoc cases listed in
   ``--exclude`` (cases added after the oracle analysis).
2. Categories are ranked by ``sha256(f"{salt}|category|{category}")``; the first ``n`` are used.
3. In each chosen category the case with the smallest ``sha256(f"{salt}|case|{case_id}")``
   is selected.

Usage::

    python scripts/select_pilot_cases.py --benchmark benchmark/v1 --salt model-pilot-7b-v1 \
        --n 6 --exclude ast-04-reversed-sort ast-06-mutable-default ast-07-format-padding \
        dep-06-constraints-file
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections.abc import Iterable

from app.benchmark.dataset import BenchmarkCase, load_benchmark


def _rank(salt: str, kind: str, value: str) -> str:
    return hashlib.sha256(f"{salt}|{kind}|{value}".encode()).hexdigest()


def select_cases(
    cases: Iterable[BenchmarkCase], *, salt: str, n: int, exclude: Iterable[str] = ()
) -> list[dict[str, str]]:
    excluded = set(exclude)
    candidates = [c for c in cases if c.meta.supported and c.case_id not in excluded]
    by_category: dict[str, list[BenchmarkCase]] = {}
    for case in candidates:
        by_category.setdefault(str(case.meta.category), []).append(case)
    if n > len(by_category):
        raise ValueError(f"n={n} exceeds the {len(by_category)} available categories")
    categories = sorted(by_category, key=lambda c: _rank(salt, "category", c))[:n]
    chosen = []
    for category in categories:
        case = min(by_category[category], key=lambda c: _rank(salt, "case", c.case_id))
        chosen.append({"case_id": case.case_id, "category": category})
    return chosen


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--benchmark", default="benchmark/v1")
    parser.add_argument("--salt", required=True)
    parser.add_argument("--n", type=int, required=True)
    parser.add_argument("--exclude", nargs="*", default=[])
    args = parser.parse_args(argv)
    benchmark = load_benchmark(args.benchmark)
    chosen = select_cases(benchmark.cases, salt=args.salt, n=args.n, exclude=args.exclude)
    print(
        json.dumps(
            {
                "rule": "outcome-blind stratified hash selection (scripts/select_pilot_cases.py)",
                "benchmark": args.benchmark,
                "salt": args.salt,
                "n": args.n,
                "excluded": sorted(args.exclude),
                "cases": chosen,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
