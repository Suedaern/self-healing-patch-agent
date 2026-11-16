"""Paired comparison of two finished experiments (e.g. context builder v1 vs v2).

    python scripts/compare_experiments.py \
        --a experiments/archive/oracle-docker-v1-confirm \
        --b experiments/archive/oracle-docker-v2 --output data/comparisons/v1-vs-v2

Each directory must contain ``summary.json`` and ``trials.jsonl`` as written by
``run_benchmark.py``. The comparison is refused if the benchmark hashes differ. Conditions are
matched by (model, feedback, patch format) and units by (case, repetition); the case is the
statistical unit (see ``docs/metrics-definition.md``). Inputs are only read, never modified.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import fields
from pathlib import Path
from typing import Any

from app.benchmark.metrics import TrialRow, compare_experiments


def load_rows(directory: Path) -> list[TrialRow]:
    known = {f.name for f in fields(TrialRow)}
    rows = []
    for line in (directory / "trials.jsonl").read_bytes().decode("utf-8").splitlines():
        if line.strip():
            data = json.loads(line)
            rows.append(TrialRow(**{k: v for k, v in data.items() if k in known}))
    return rows


def provenance(directory: Path) -> dict[str, Any]:
    summary = json.loads((directory / "summary.json").read_bytes())
    environment = summary.get("environment") or {}
    return {
        "directory": directory.as_posix(),
        "experiment_run_id": summary.get("experiment_run_id"),
        "config_sha256": summary.get("config_sha256"),
        "benchmark": summary.get("benchmark"),
        "git_commit": summary.get("git_commit"),
        "git_dirty": summary.get("git_dirty"),
        # FAZ 7A runs predate the field: their system version is implicitly context v1.
        "system_version": environment.get("system_version")
        or {"context_builder": "v1", "classifier": "v1", "implicit": True},
        "created_at": summary.get("created_at"),
        "finished_at": summary.get("finished_at"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--a", type=Path, required=True, help="baseline experiment directory")
    parser.add_argument("--b", type=Path, required=True, help="compared experiment directory")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)

    prov_a, prov_b = provenance(args.a), provenance(args.b)
    if (prov_a["benchmark"] or {}).get("sha256") != (prov_b["benchmark"] or {}).get("sha256"):
        print("refused: the experiments used different benchmark versions", file=sys.stderr)
        return 2
    comparison = compare_experiments(load_rows(args.a), load_rows(args.b))
    args.output.mkdir(parents=True, exist_ok=True)
    report = {"a": prov_a, "b": prov_b, "conditions": comparison}
    (args.output / "comparison.json").write_bytes(
        (json.dumps(report, indent=2, default=str) + "\n").encode("utf-8")
    )
    with (args.output / "changed_cases.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        header = ["model_key", "feedback", "patch_format", "case_id", "repetition"]
        writer.writerow([*header, "outcome_a", "outcome_b"])
        for condition in comparison:
            cond = condition["condition"]
            for unit in condition["changed_units"]:
                writer.writerow(
                    [
                        cond["model_key"],
                        cond["feedback"],
                        cond["patch_format"],
                        unit["case_id"],
                        unit["repetition"],
                        unit["outcome_a"],
                        unit["outcome_b"],
                    ]
                )
    for condition in comparison:
        cond = condition["condition"]
        print(
            f"{cond['patch_format']:<18} cases={condition.get('cases')} "
            f"a={condition.get('success_a')} b={condition.get('success_b')} "
            f"diff={condition.get('difference')} ci95={condition.get('difference_ci95')} "
            f"sign_p={condition.get('sign_test_p')} changed={len(condition['changed_units'])}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
