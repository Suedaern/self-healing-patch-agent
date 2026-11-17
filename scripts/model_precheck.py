"""Technical pre-check of a model comparison with the REAL models (FAZ 7D-1).

At most ONE LLM call per model: the warm-up request of the isolation procedure
(``WARMUP_PROMPT``; no benchmark case, no success evaluation). Checks, per model in
configuration order:

1. every loaded model is unloaded and ``/api/ps`` is empty afterwards;
2. the installed digest equals the configured digest;
3. the warm-up loads the model; exactly this model with this digest is loaded afterwards;
4. every physical HTTP request of the call is recorded (request id, call id, attempt, status,
   times, tokens, outcome);
5. ``verify_before_trial`` passes;

plus the memory guard: the configured rule evaluated on the real memory reading, and a
self-test with an impossible threshold that must stop (no LLM call involved). Finally all
models are unloaded again. The host sampler (``sample_host_resources.ps1``) runs separately;
the time window of every model is written so its samples can be matched.

Usage::

    python scripts/model_precheck.py --config experiments/configs/model-comparison-v1.yaml \
        --out data/precheck/model-comparison-v1.json
"""

from __future__ import annotations

import argparse
import functools
import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.benchmark.config import MemoryGuard, load_config
from app.benchmark.environment import gpu_reading, ollama_version
from app.benchmark.executor import default_provider_factory
from app.benchmark.llm_recording import warm_up
from app.benchmark.model_isolation import (
    ModelIsolationError,
    ModelManager,
    OllamaModelManager,
    check_memory,
    memory_snapshot,
    switch_model,
    verify_before_trial,
)

REQUIRED_ATTEMPT_FIELDS = (
    "request_id",
    "call_id",
    "attempt",
    "status_code",
    "started_at",
    "finished_at",
    "duration_ms",
    "outcome",
    "retried",
    "retry_reason",
    "input_tokens",
    "output_tokens",
)


def _gpu() -> tuple[int | None, str]:
    reading = gpu_reading()
    return reading.used_bytes, reading.status


def _warm(make: Callable[[], Any]) -> dict[str, Any]:
    return warm_up(make(), now_iso=datetime.now(UTC).isoformat())


def run_precheck(config_path: Path, manager: ModelManager | None = None) -> dict[str, Any]:
    config = load_config(config_path)
    manager = manager or OllamaModelManager(config.ollama_url)
    factory = default_provider_factory(config.ollama_url)
    result: dict[str, Any] = {
        "config": str(config_path.as_posix()),
        "config_sha256": config.sha256(),
        "started_at": datetime.now(UTC).isoformat(),
        "ollama_version": ollama_version(config.ollama_url),
        "llm_calls_budget": len(config.models),
        "models": [],
        "problems": [],
    }
    guard = config.memory_guard
    if guard is not None:
        result["memory_guard"] = {
            "configured": guard.model_dump(),
            "real_reading": check_memory(guard),
            "self_test_impossible_threshold": check_memory(
                MemoryGuard(min_available_mib=1_048_576, rechecks=0)
            ),
        }
        if result["memory_guard"]["self_test_impossible_threshold"]["ok"]:
            result["problems"].append("memory guard self-test did not stop")
    calls = 0
    for spec in config.models:
        entry: dict[str, Any] = {"model_key": spec.key, "model": spec.model}
        provider_factory = factory(spec, spec.seed)
        if provider_factory is None:
            entry["skipped"] = "not an Ollama model"
            result["models"].append(entry)
            continue
        warm = functools.partial(_warm, provider_factory)

        entry["window_start"] = datetime.now(UTC).isoformat()
        try:
            event = switch_model(
                manager, spec, warm_up=warm, memory_probe=memory_snapshot, gpu_probe=_gpu
            )
            calls += 1
            entry["isolation"] = event
            entry["verify_before_trial"] = verify_before_trial(manager, spec)
        except ModelIsolationError as exc:
            entry["error"] = str(exc)
            result["problems"].append(f"{spec.key}: {exc}")
        entry["window_end"] = datetime.now(UTC).isoformat()
        attempts: list[dict[str, Any]] | None = (
            (entry.get("isolation") or {}).get("warmup") or {}
        ).get("http_attempts")
        missing = [f for a in attempts or [] for f in REQUIRED_ATTEMPT_FIELDS if f not in a]
        entry["http_check"] = {
            "requests": len(attempts) if attempts is not None else None,
            "missing_fields": sorted(set(missing)),
            "final_ok": attempts is not None
            and len(attempts) > 0
            and attempts[-1].get("outcome") == "ok",
        }
        if attempts is None or missing or not entry["http_check"]["final_ok"]:
            result["problems"].append(f"{spec.key}: HTTP requests not completely recorded")
        result["models"].append(entry)
    result["final_unload"] = [
        {"model": m.get("name"), **manager.unload(str(m.get("name")))} for m in manager.loaded()
    ]
    result["loaded_after"] = manager.loaded()
    result["llm_calls_made"] = calls
    result["finished_at"] = datetime.now(UTC).isoformat()
    if calls > len(config.models):
        result["problems"].append("more LLM calls than the budget")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    result = run_precheck(args.config)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes((json.dumps(result, indent=1) + "\n").encode())
    print(json.dumps({k: result[k] for k in ("llm_calls_made", "problems", "loaded_after")}))
    return 1 if result["problems"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
