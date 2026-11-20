"""Run the frozen SHPA-v2 A/B/C ablation plan block by block (REAL model calls).

Refuses to start without ``--i-have-approval`` (FAZ 8C-2A: the ablation requires a separate,
explicit approval). Checks the frozen plan hash and every arm's configuration hash, then runs
each block with the ordinary resumable executor; guards stop it, a new call resumes it.

Usage:
    python scripts/run_ablation.py --plan experiments/plans/shpa-v2-ablation/plan.json \
        --output data/benchmarks/shpa-v2-ablation --i-have-approval [--max-block-runs N]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.benchmark.ablation import AblationRunner, Arm, plan_sha256  # noqa: E402
from app.benchmark.config import load_config  # noqa: E402
from app.benchmark.executor import BenchmarkExecutor  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-block-runs", type=int, default=None)
    parser.add_argument("--i-have-approval", action="store_true")
    args = parser.parse_args()
    if not args.i_have_approval:
        print("refused: the ablation needs a separate explicit approval (--i-have-approval)")
        return 2
    plan = json.loads(args.plan.read_text("utf-8"))
    design = {
        k: v
        for k, v in plan.items()
        if k in ("design", "seed", "arms", "slots", "runs", "checks", "plan_sha256")
    }
    if plan_sha256(design) != plan["plan_sha256"]:
        print("refused: plan hash mismatch")
        return 2
    arms = [
        Arm(label, load_config(ROOT / plan["config_files"][label]), plan["arms"][label]["run_id"])
        for label in "ABC"
    ]

    def factory(config):  # type: ignore[no-untyped-def]
        return BenchmarkExecutor(config, output_dir=args.output, project_root=ROOT)

    summary = AblationRunner(design, arms, output_dir=args.output, executor_factory=factory).run(
        max_block_runs=args.max_block_runs
    )
    print(
        json.dumps(
            {
                "executed_runs": summary.executed_runs,
                "skipped_runs": summary.skipped_runs,
                "stopped": summary.stopped,
                "stop_reason": summary.stop_reason,
            },
            indent=1,
        )
    )
    return 0 if not summary.stopped or summary.stop_reason == "max_block_runs" else 1


if __name__ == "__main__":
    sys.exit(main())
