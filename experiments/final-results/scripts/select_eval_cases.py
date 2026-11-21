"""Pre-registered, outcome-blind selection of the final independent evaluation subset.

Rule (fixed before any model call on shpa-validation 2.1.0; uses only manifest metadata):

1. Budget: at most 24 real trials = 4 cases x 3 arms (A/B/C) x 2 models (3B/7B); every
   combination is run on the same cases (fully paired).
2. Strata: 3 supported cases and 1 unsupported case (unsupported cases measure safe rejection).
3. Project = the part of the manifest ``family`` before the first ".". Every chosen case comes
   from a different project.
4. Supported stratum: projects that have a supported case are ranked by
   ``sha256(f"{SALT}|project|{project}")``; the first 3 are used; in each, the supported case
   with the smallest ``sha256(f"{SALT}|case|{case_id}")`` is chosen.
5. Unsupported stratum: projects that have an unsupported case and were not chosen in step 4
   are ranked the same way; in the first, the unsupported case with the smallest case hash is
   chosen.

No case is excluded; no model result of any case is read.

Usage (from the project root)::

    python experiments/final-results/scripts/select_eval_cases.py > selection.json
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.benchmark.dataset import load_benchmark  # noqa: E402

SALT = "shpa-final-eval-1"
BENCHMARK = "benchmark/validation-v2-1"
N_SUPPORTED = 3
N_UNSUPPORTED = 1


def _rank(kind: str, value: str) -> str:
    return hashlib.sha256(f"{SALT}|{kind}|{value}".encode()).hexdigest()


def main() -> int:
    manifest = json.loads((ROOT / BENCHMARK / "manifest.json").read_bytes())
    benchmark = load_benchmark(ROOT / BENCHMARK)
    entries = manifest["cases"]
    project = {e["case_id"]: e["family"].split(".", 1)[0] for e in entries}
    supported = {e["case_id"]: bool(e["supported"]) for e in entries}
    if {c.case_id for c in benchmark.cases} != set(project):
        raise SystemExit("manifest and loaded benchmark disagree")

    def pick(want: bool, n: int, exclude: set[str]) -> list[dict[str, object]]:
        by_project: dict[str, list[str]] = {}
        for case_id in sorted(project):
            if supported[case_id] == want and project[case_id] not in exclude:
                by_project.setdefault(project[case_id], []).append(case_id)
        ranked = sorted(by_project, key=lambda p: _rank("project", p))[:n]
        return [
            {
                "case_id": min(by_project[p], key=lambda c: _rank("case", c)),
                "project": p,
                "supported": want,
                "candidates_in_project": len(by_project[p]),
            }
            for p in ranked
        ]

    chosen_supported = pick(True, N_SUPPORTED, set())
    chosen_unsupported = pick(False, N_UNSUPPORTED, {str(c["project"]) for c in chosen_supported})
    chosen = chosen_supported + chosen_unsupported
    result = {
        "rule": "outcome-blind stratified hash selection "
        "(experiments/final-results/scripts/select_eval_cases.py)",
        "benchmark": f"{benchmark.name} {benchmark.version}",
        "benchmark_manifest_sha256": benchmark.sha256,
        "salt": SALT,
        "strata": {"supported": N_SUPPORTED, "unsupported": N_UNSUPPORTED},
        "pool": {
            "supported_cases": sum(supported.values()),
            "unsupported_cases": sum(not s for s in supported.values()),
            "projects": len(set(project.values())),
        },
        "design": "4 cases x arms A/B/C x models 3B/7B x 1 repetition = 24 trials, fully paired",
        "cases": chosen,
    }
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
