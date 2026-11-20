"""Freeze the SHPA-v2 A/B/C ablation plan (FAZ 8C-2A; no LLM call, nothing executed).

Writes ``plan.json`` (block plan ``abc-latin-blocks-v1``, checks, per-arm configuration and
schedule hashes, system/component versions, benchmark identity, source commit) and
``schedule_<arm>.json`` (each arm's planned trial order) into ``--out``.

Usage:
    python scripts/freeze_ablation_plan.py --out experiments/plans/shpa-v2-ablation \
        --seed 20261120 [--source-commit <sha>]

FAZ 8C-2B revision r2 (shpa-validation 2.1.0; same design, seed and analysis)::

    python scripts/freeze_ablation_plan.py --out experiments/plans/shpa-v2-ablation-r2 \
        --config-suffix=-r2
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.benchmark.ablation import ANALYSIS_VERSION, Arm, build_plan  # noqa: E402
from app.benchmark.config import expand, load_config, schedule  # noqa: E402
from app.benchmark.dataset import load_benchmark  # noqa: E402


def config_paths(suffix: str = "") -> dict[str, Path]:
    """Arm configurations; ``suffix`` selects a revision (``-r2`` -> ``shpa-v2-a-r2.yaml``)."""
    return {
        label: ROOT / "experiments" / "configs" / f"shpa-v2-{label.lower()}{suffix}.yaml"
        for label in "ABC"
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=20261120)
    parser.add_argument("--source-commit", default=None)
    parser.add_argument("--config-suffix", default="", help="revision suffix, e.g. -r2")
    args = parser.parse_args()
    configs = config_paths(args.config_suffix)
    arms = [
        Arm(label, load_config(path), f"shpa-v2-{label.lower()}{args.config_suffix}-1")
        for label, path in configs.items()
    ]
    benchmark = load_benchmark(ROOT / arms[0].config.benchmark)
    cases = arms[0].config.cases.select(benchmark.cases)
    plan = build_plan(arms, cases, seed=args.seed)
    commit = (
        args.source_commit
        or subprocess.run(  # noqa: S603 - fixed arguments, no shell
            ["git", "-C", str(ROOT), "rev-parse", "HEAD"],  # noqa: S607
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
    )
    frozen = {
        **plan,
        "analysis": ANALYSIS_VERSION,
        "benchmark": {
            "name": benchmark.name,
            "version": benchmark.version,
            "sha256": benchmark.sha256,
            "cases": len(cases),
            "supported": sum(c.meta.supported for c in cases),
            "unsupported": sum(not c.meta.supported for c in cases),
        },
        "config_files": {k: v.relative_to(ROOT).as_posix() for k, v in configs.items()},
        "models": [
            {"key": m.key, "model": m.model, "digest": m.digest} for m in arms[0].config.models
        ],
        "source_commit_at_freeze": commit,
    }
    # plan_sha256 covers the design part; the metadata above is recorded next to it.
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "plan.json").write_text(
        json.dumps(frozen, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    for arm in arms:
        rows = schedule(expand(arm.config, cases, arm.run_id))
        (args.out / f"schedule_{arm.label.lower()}.json").write_text(
            json.dumps(rows, indent=1) + "\n", encoding="utf-8", newline="\n"
        )
    print(
        json.dumps(
            {
                "plan_sha256": plan["plan_sha256"],
                "checks": plan["checks"],
                "arms": {
                    k: {
                        "config_sha256": v["config_sha256"],
                        "schedule_sha256": v["schedule_sha256"],
                    }
                    for k, v in plan["arms"].items()
                },
                "slots": plan["slots"],
            },
            indent=1,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
