"""Freeze manifest and LLM-free pre-check of the final experiments (project closing). NO model call.

Records, before any real trial:

* the source commit and the SHA-256 of every configuration, frozen plan, schedule and the
  outcome-blind evaluation selection;
* the run order (development pilot r3 A, B, C; then independent evaluation A, B, C);
* checks: the pilot r3 and evaluation configurations carry exactly the components of the frozen
  r3 ablation arms and differ between arms only in component fields; re-expanding each
  configuration reproduces its frozen schedule; the evaluation uses only the selected cases of
  shpa-validation 2.1.0 and every arm runs the same (case, model) units; installed model
  digests equal the configured digests; the exact Qwen2 tokenizer of both models is readable
  (prompt diagnostics, 6144 full-prompt limit in B/C); fail-closed-v1, model isolation,
  memory-guard-v2 and reversible-v2 in every arm; total planned trials <= 54.

Usage (project root)::

    python experiments/final-results/scripts/freeze_manifest.py --out <file>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.benchmark.ablation import ARM_FIELDS  # noqa: E402
from app.benchmark.config import (  # noqa: E402
    MemoryGuard,
    expand,
    load_config,
    schedule,
    schedule_sha256,
)
from app.benchmark.dataset import load_benchmark  # noqa: E402
from app.benchmark.environment import ollama_version  # noqa: E402
from app.benchmark.model_isolation import OllamaModelManager, check_memory  # noqa: E402
from app.services.token_counter import BpeTokenizer, resolve_ollama_gguf  # noqa: E402

COMPONENTS = ARM_FIELDS - {"name", "description"}
MAX_TRIALS = 54
EXPERIMENTS = {
    "pilot": ("shpa-v2-pilot-{arm}-r3", "experiments/plans/shpa-v2-pilot-r3/{arm}"),
    "eval": ("shpa-v2-eval-{arm}-r3", "experiments/plans/shpa-v2-eval-r3/{arm}"),
}
SELECTION = "experiments/final-results/freeze/eval_selection.json"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def components(config: Any) -> dict[str, Any]:
    return {k: v for k, v in config.model_dump(mode="json").items() if k in COMPONENTS}


def run() -> dict[str, Any]:
    problems: list[str] = []
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],  # noqa: S607
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout.strip()  # fmt: skip
    dirty = subprocess.run(
        ["git", "status", "--porcelain", "--", "app", "scripts", "experiments/configs"],  # noqa: S607
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout.strip()  # fmt: skip
    result: dict[str, Any] = {
        "created_at": datetime.now(UTC).isoformat(),
        "llm_calls_made": 0,
        "source_commit": head,
        "source_tree_dirty_app_scripts_configs": bool(dirty),
        "max_real_trials": MAX_TRIALS,
    }
    if dirty:
        problems.append(f"uncommitted changes in app/scripts/configs: {dirty}")
    mains = {a: load_config(ROOT / f"experiments/configs/shpa-v2-{a}-r3.yaml") for a in "abc"}
    selection = json.loads((ROOT / SELECTION).read_bytes())
    selected = {c["case_id"] for c in selection["cases"]}
    files: dict[str, str] = {SELECTION: sha(ROOT / SELECTION)}
    for a in "abc":
        rel = f"experiments/configs/shpa-v2-{a}-r3.yaml"
        files[rel] = sha(ROOT / rel)
    experiments: dict[str, Any] = {}
    run_order: list[dict[str, Any]] = []
    total = 0
    for kind, (name_t, plan_t) in EXPERIMENTS.items():
        configs = {a: load_config(ROOT / f"experiments/configs/{name_t.format(arm=a)}.yaml")
                   for a in "abc"}  # fmt: skip
        base = {k: v for k, v in configs["a"].model_dump(mode="json").items()
                if k not in ARM_FIELDS}  # fmt: skip
        units: dict[str, set[tuple[str, str]]] = {}
        arms: dict[str, Any] = {}
        for arm, config in configs.items():
            name = name_t.format(arm=arm)
            plan_dir = ROOT / plan_t.format(arm=arm)
            cfg_rel = f"experiments/configs/{name}.yaml"
            files[cfg_rel] = sha(ROOT / cfg_rel)
            for f in ("plan.json", "schedule.json"):
                files[f"{plan_t.format(arm=arm)}/{f}"] = sha(plan_dir / f)
            other = {k: v for k, v in config.model_dump(mode="json").items()
                     if k not in ARM_FIELDS}  # fmt: skip
            differing = sorted(k for k in set(base) | set(other) if base.get(k) != other.get(k))
            if differing:
                problems.append(f"{name}: differs outside component fields: {differing}")
            if components(config) != components(mains[arm]):
                problems.append(f"{name}: components differ from shpa-v2-{arm}-r3")
            benchmark = load_benchmark(ROOT / config.benchmark)
            cases = config.cases.select(benchmark.cases)
            run_id = f"{name}-1"
            rows = schedule(expand(config, cases, run_id))
            frozen = json.loads((plan_dir / "plan.json").read_bytes())
            frozen_rows = json.loads((plan_dir / "schedule.json").read_bytes())
            ok = rows == frozen_rows and schedule_sha256(rows) == frozen["schedule_sha256"]
            if not ok:
                problems.append(f"{name}: planned order differs from the frozen plan")
            if config.sha256() != frozen["config_sha256"]:
                problems.append(f"{name}: config hash differs from the frozen plan")
            case_ids = {r["case_id"] for r in rows}
            if kind == "pilot" and config.benchmark != "benchmark/validation-v1":
                problems.append(f"{name}: pilot is not on the development cases")
            if kind == "eval" and (
                config.benchmark != "benchmark/validation-v2-1" or case_ids != selected
            ):
                problems.append(f"{name}: evaluation cases differ from the frozen selection")
            sv = config.system_version()
            if sv.get("verification") != "fail-closed-v1":
                problems.append(f"{name}: verification is not fail-closed-v1")
            if not config.model_isolation:
                problems.append(f"{name}: model isolation is off")
            guard = config.memory_guard
            if guard is None or guard.version != "memory-guard-v2":
                problems.append(f"{name}: memory guard is not memory-guard-v2")
            if config.patch_marker_escape != "reversible-v2" or not config.prompt_diagnostics:
                problems.append(f"{name}: reversible-v2 / prompt diagnostics not enabled")
            pb = config.prompt_budget
            limit = None if pb is None else pb.num_ctx - pb.reserve_output
            if arm in "bc" and limit != 6144:
                problems.append(f"{name}: full prompt limit is not 6144")
            if arm == "a" and pb is not None:
                problems.append(f"{name}: arm A must keep no prompt budget")
            units[arm] = {(r["case_id"], r["model_key"]) for r in rows}
            total += len(rows)
            arms[arm] = {
                "config": cfg_rel,
                "config_sha256": config.sha256(),
                "experiment_run_id": run_id,
                "schedule_sha256": frozen["schedule_sha256"],
                "trials": len(rows),
                "benchmark": f"{benchmark.name} {benchmark.version} ({benchmark.sha256[:12]})",
                "cases": sorted(case_ids),
                "full_prompt_limit": limit,
                "system_version": sv,
            }
            run_order.append({"step": len(run_order) + 1, "experiment_run_id": run_id,
                              "trials": len(rows)})  # fmt: skip
        if not units["a"] == units["b"] == units["c"]:
            problems.append(f"{kind}: arms do not contain the same (case, model) units")
        experiments[kind] = {"arms": arms, "same_units_in_every_arm": True}
    if total > MAX_TRIALS:
        problems.append(f"{total} planned trials > {MAX_TRIALS}")
    result["experiments"] = experiments
    result["run_order"] = run_order
    result["total_planned_trials"] = total

    manager = OllamaModelManager(mains["a"].ollama_url)
    models = []
    for spec in mains["a"].models:
        installed = manager.installed_digest(spec.model)
        try:
            gguf = resolve_ollama_gguf(spec.model, expected_digest=spec.digest)
            tokenizer = BpeTokenizer.from_gguf(gguf).name
        except Exception as exc:
            tokenizer = f"ERROR {exc}"
            problems.append(f"{spec.key}: tokenizer: {exc}")
        models.append({"model_key": spec.key, "model": spec.model, "digest": spec.digest,
                       "installed_digest": installed, "match": installed == spec.digest,
                       "tokenizer": tokenizer, "temperature": spec.temperature,
                       "seed": spec.seed, "num_ctx": spec.num_ctx,
                       "max_output_tokens": spec.max_output_tokens})  # fmt: skip
        if installed != spec.digest:
            problems.append(f"{spec.key}: installed digest {installed} != {spec.digest}")
    result["models"] = models
    result["ollama_version"] = ollama_version(mains["a"].ollama_url)
    result["loaded_models_now"] = manager.loaded()
    guard = mains["a"].memory_guard
    if guard is None:
        raise SystemExit("no memory guard in shpa-v2-a-r3")
    impossible = check_memory(MemoryGuard(min_available_mib=1_048_576, rechecks=0))
    result["memory_guard"] = {
        "configured": guard.model_dump(),
        "real_reading": check_memory(guard),
        "self_test_impossible_threshold_stops": not impossible["ok"],
    }
    if impossible["ok"]:
        problems.append("memory guard self-test did not stop")
    result["files_sha256"] = dict(sorted(files.items()))
    result["problems"] = problems
    result["passed"] = not problems
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = run()
    args.out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"passed": result["passed"], "problems": result["problems"],
                      "total": result["total_planned_trials"]}, indent=1))  # fmt: skip
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
