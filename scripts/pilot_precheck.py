"""LLM-free pre-check of the SHPA-v2 pilot (FAZ 8C-2B). Makes NO model call.

Checks, for the three pilot configurations and their frozen plans:

1. arm isolation: the configurations differ only in component fields (name/description and the
   SHPA components; ``app.benchmark.ablation.ARM_FIELDS``) and test exactly the components of
   the frozen ablation arms;
2. frozen plans: re-expanding each configuration gives the frozen ``schedule.json`` and its
   ``schedule_sha256``; same trials (case x model) in every arm; at most ``--max-trials`` in total;
3. benchmark: the pilot uses only development cases (``benchmark/validation-v1``), none of the
   independent benchmark;
4. models: installed digests (``/api/tags``) equal the configured digests; currently loaded
   models (``/api/ps``) are reported;
5. full prompt limit: arms with ``prompt_budget`` resolve the local Qwen2 tokenizer of every
   model read-only from its GGUF blob and use num_ctx - reserve_output (= 6144);
6. verification policy ``fail-closed-v1`` and model isolation / reset settings in every arm;
7. memory guard: the configured rule on the real reading and a self-test with an impossible
   threshold that must stop.

Usage::

    python scripts/pilot_precheck.py --plans experiments/plans/shpa-v2-pilot \
        --out experiments/plans/shpa-v2-pilot/precheck.json
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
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


def _components(config: Any) -> dict[str, Any]:
    return {k: v for k, v in config.model_dump(mode="json").items() if k in COMPONENTS}


def run(
    plans: Path, max_trials: int, pilot_suffix: str = "", main_suffix: str = "-r2"
) -> dict[str, Any]:
    """``pilot_suffix`` / ``main_suffix`` select a revision (FAZ 8C-2D-1: ``-r3`` / ``-r3``)."""
    problems: list[str] = []
    result: dict[str, Any] = {"started_at": datetime.now(UTC).isoformat(), "llm_calls_made": 0}
    configs = {
        a: load_config(ROOT / f"experiments/configs/shpa-v2-pilot-{a}{pilot_suffix}.yaml")
        for a in "abc"
    }
    mains = {
        a: load_config(ROOT / f"experiments/configs/shpa-v2-{a}{main_suffix}.yaml") for a in "abc"
    }
    if pilot_suffix or main_suffix != "-r2":
        result["configurations"] = {"pilot_suffix": pilot_suffix, "main_suffix": main_suffix}

    # 1. arm isolation
    base = {k: v for k, v in configs["a"].model_dump(mode="json").items() if k not in ARM_FIELDS}
    isolation = {}
    for arm, config in configs.items():
        other = {k: v for k, v in config.model_dump(mode="json").items() if k not in ARM_FIELDS}
        differing = sorted(k for k in set(base) | set(other) if base.get(k) != other.get(k))
        same_as_main = _components(config) == _components(mains[arm])
        isolation[arm] = {
            "config_sha256": config.sha256(),
            "differs_outside_components": differing,
            "components_equal_frozen_ablation_arm": same_as_main,
            "system_version": config.system_version(),
        }
        if differing:
            problems.append(f"pilot {arm}: differs outside components: {differing}")
        if not same_as_main:
            problems.append(f"pilot {arm}: components differ from the frozen ablation arm")
    result["arm_isolation"] = isolation

    # 2./3. frozen plans and benchmark
    independent = {c.case_id for c in load_benchmark(ROOT / mains["a"].benchmark).cases}
    plan_info: dict[str, Any] = {}
    units: dict[str, set[tuple[str, str]]] = {}
    total = 0
    for arm, config in configs.items():
        frozen = json.loads((plans / arm / "plan.json").read_bytes())
        frozen_rows = json.loads((plans / arm / "schedule.json").read_bytes())
        benchmark = load_benchmark(ROOT / config.benchmark)
        cases = config.cases.select(benchmark.cases)
        rows = schedule(expand(config, cases, f"shpa-v2-pilot-{arm}{pilot_suffix}-1"))
        ok = rows == frozen_rows and schedule_sha256(rows) == frozen["schedule_sha256"]
        units[arm] = {(r["case_id"], r["model_key"]) for r in rows}
        total += len(rows)
        overlap = sorted({r["case_id"] for r in rows} & independent)
        plan_info[arm] = {
            "schedule_sha256": frozen["schedule_sha256"],
            "trials": len(rows),
            "matches_frozen_plan": ok,
            "benchmark": f"{benchmark.name} {benchmark.version} ({benchmark.sha256[:12]})",
            "cases_from_independent_benchmark": overlap,
        }
        if not ok:
            problems.append(f"pilot {arm}: planned order differs from the frozen plan")
        if overlap or config.benchmark != "benchmark/validation-v1":
            problems.append(f"pilot {arm}: uses cases of the independent benchmark")
    same_units = units["a"] == units["b"] == units["c"]
    result["plans"] = {
        "arms": plan_info,
        "total_trials": total,
        "max_trials": max_trials,
        "same_trials_in_every_arm": same_units,
    }
    if total > max_trials:
        problems.append(f"{total} planned trials > {max_trials}")
    if not same_units:
        problems.append("arms do not contain the same trials")

    # 4. models
    manager = OllamaModelManager(configs["a"].ollama_url)
    models = []
    for spec in configs["a"].models:
        installed = manager.installed_digest(spec.model)
        models.append(
            {
                "model_key": spec.key,
                "model": spec.model,
                "configured": spec.digest,
                "installed": installed,
                "match": installed == spec.digest,
            }
        )
        if installed != spec.digest:
            problems.append(f"{spec.key}: installed digest {installed} != {spec.digest}")
    result["models"] = models
    result["ollama_version"] = ollama_version(configs["a"].ollama_url)
    result["loaded_models_now"] = manager.loaded()

    # 5. full prompt limit and tokenizer
    budget = {}
    for arm, config in configs.items():
        pb = config.prompt_budget
        entry: dict[str, Any] = {"prompt_budget": None if pb is None else pb.model_dump()}
        if pb is not None or config.prompt_diagnostics:  # both need the exact tokenizer
            if pb is not None:
                entry["max_prompt_tokens"] = pb.num_ctx - pb.reserve_output
                if entry["max_prompt_tokens"] != 6144:
                    problems.append(f"pilot {arm}: full prompt limit is not 6144")
            tokenizers = {}
            for spec in config.models:
                try:
                    tok = BpeTokenizer.from_gguf(
                        resolve_ollama_gguf(spec.model, expected_digest=spec.digest)
                    )
                    tokenizers[spec.key] = tok.name
                except Exception as exc:
                    tokenizers[spec.key] = f"ERROR {exc}"
                    problems.append(f"pilot {arm}: tokenizer for {spec.key}: {exc}")
            entry["tokenizers"] = tokenizers
        budget[arm] = entry
    result["prompt_budget"] = budget

    # 6. verification and isolation settings
    settings = {}
    for arm, config in configs.items():
        sv = config.system_version()
        settings[arm] = {
            "verification": sv.get("verification"),
            "model_isolation": config.model_isolation,
            "llm_reset": config.llm_reset,
            "warmup": config.warmup,
            "runner": config.runner,
            "docker_image": config.docker_image,
        }
        if pilot_suffix:  # FAZ 8C-2D-1 components
            settings[arm].update(
                memory_guard=config.memory_guard.version if config.memory_guard else None,
                prompt_diagnostics=config.prompt_diagnostics,
                patch_marker_escape=config.patch_marker_escape,
            )
        if sv.get("verification") != "fail-closed-v1":
            problems.append(f"pilot {arm}: verification is not fail-closed-v1")
        if not config.model_isolation:
            problems.append(f"pilot {arm}: model isolation is off")
    result["settings"] = settings

    # 7. memory guard
    guard = configs["a"].memory_guard
    if guard is None:
        problems.append("no memory guard configured")
    else:
        impossible = check_memory(MemoryGuard(min_available_mib=1_048_576, rechecks=0))
        result["memory_guard"] = {
            "configured": guard.model_dump(),
            "real_reading": check_memory(guard),
            "self_test_impossible_threshold": impossible,
        }
        if impossible["ok"]:
            problems.append("memory guard self-test did not stop")
    result["problems"] = problems
    result["passed"] = not problems
    result["finished_at"] = datetime.now(UTC).isoformat()
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plans", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--max-trials", type=int, default=30)
    parser.add_argument("--pilot-suffix", default="", help="revision, e.g. -r3")
    parser.add_argument("--main-suffix", default="-r2", help="ablation arms compared, e.g. -r3")
    args = parser.parse_args(argv)
    result = run(args.plans, args.max_trials, args.pilot_suffix, args.main_suffix)
    args.out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"passed": result["passed"], "problems": result["problems"]}, indent=1))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
