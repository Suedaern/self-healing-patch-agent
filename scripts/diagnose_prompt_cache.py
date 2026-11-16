"""Controlled prompt-cache / call-order diagnostic against a local Ollama (FAZ 7C-1.5).

    python scripts/diagnose_prompt_cache.py \
        --plan experiments/diagnostics/prompt-cache-v1/plan.json \
        --output data/diagnostics/prompt-cache-v1-1

The plan (pre-registered, committed before running) is a list of steps:

* ``{"op": "unload"}`` - ``POST /api/generate {"model": ..., "keep_alive": 0}`` (no prompt, no
  generation), then ``/api/ps`` is polled until the model is gone. Ollama offers no
  "clear prompt cache" API; unloading the model is the only cold reset used here.
* ``{"op": "call", "prompt": "P"}`` - one generation with the recorded analysis prompt ``P``
  through the production ``OllamaProvider`` (same schema and generation parameters as the
  pilot). Before every call ``/api/ps`` records whether the model is loaded.

A hard cap (``--max-calls``, at most 24) on generation calls is enforced before anything runs.
Nothing is retried; failures are recorded. No patch is applied and no Docker test runs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from app.agents.output_models import analysis_json_schema
from app.benchmark.llm_recording import CallLog, RecordingProvider
from app.llm.base import ChatMessage, GenerationConfig, LLMError, LLMRequest
from app.llm.ollama_provider import OllamaProvider

HARD_LIMIT = 24


def load_plan(path: Path) -> dict[str, Any]:
    plan: dict[str, Any] = json.loads(path.read_text("utf-8"))
    calls = sum(1 for s in plan["steps"] if s["op"] == "call")
    for step in plan["steps"]:
        if step["op"] not in ("call", "unload"):
            raise SystemExit(f"unknown step {step}")
    plan["_calls"] = calls
    return plan


def build_request(prompt: dict[str, Any]) -> LLMRequest:
    """Analysis prompt (system + user, analysis schema) or a raw message list (e.g. the
    executor's warm-up prompt: ``{"messages": [...], "schema": null}``)."""
    if "messages" in prompt:
        return LLMRequest(
            messages=[ChatMessage(**m) for m in prompt["messages"]],
            json_schema=analysis_json_schema() if prompt.get("schema") == "analysis" else None,
        )
    return LLMRequest(
        messages=[
            ChatMessage(role="system", content=prompt["system"]),
            ChatMessage(role="user", content=prompt["user"]),
        ],
        json_schema=analysis_json_schema(),
    )


def loaded_state(client: httpx.Client, model: str) -> dict[str, Any]:
    try:
        models = client.get("/api/ps").json().get("models") or []
    except (httpx.HTTPError, ValueError) as exc:
        return {"loaded": None, "error": type(exc).__name__}
    entry = next((m for m in models if m.get("name") == model or m.get("model") == model), None)
    return {
        "loaded": entry is not None,
        "size_vram": entry.get("size_vram") if entry else None,
        "context_length": entry.get("context_length") if entry else None,
        "expires_at": entry.get("expires_at") if entry else None,
    }


def unload(client: httpx.Client, model: str, timeout: float = 30.0) -> dict[str, Any]:
    started = time.perf_counter()
    client.post("/api/generate", json={"model": model, "keep_alive": 0})
    while time.perf_counter() - started < timeout:
        if loaded_state(client, model)["loaded"] is False:
            return {"unloaded": True, "ms": round((time.perf_counter() - started) * 1000)}
        time.sleep(0.25)
    return {"unloaded": False, "ms": round((time.perf_counter() - started) * 1000)}


def run(plan_path: Path, output: Path, max_calls: int) -> dict[str, Any]:
    plan = load_plan(plan_path)
    if max_calls > HARD_LIMIT or plan["_calls"] > max_calls:
        raise SystemExit(f"plan has {plan['_calls']} calls; limit {min(max_calls, HARD_LIMIT)}")
    prompts = {
        key: json.loads((plan_path.parent / rel).read_text("utf-8"))
        for key, rel in plan["prompts"].items()
    }
    model = plan["model"]
    gen = GenerationConfig(**plan["generation"])
    base_url = plan["ollama_url"]
    output.mkdir(parents=True, exist_ok=False)  # never overwrite a diagnostic run
    client = httpx.Client(base_url=base_url, timeout=60)
    digest = next(
        (
            m.get("digest")
            for m in client.get("/api/tags").json().get("models", [])
            if m.get("name") == model
        ),
        None,
    )
    records: list[dict[str, Any]] = []
    calls = 0
    previous_input: str | None = None
    for index, step in enumerate(plan["steps"]):
        at = datetime.now(UTC).isoformat()
        if step["op"] == "unload":
            records.append({"step": index, "op": "unload", "at": at, **unload(client, model)})
            previous_input = None
            continue
        calls += 1
        prompt = prompts[step["prompt"]]
        request = build_request(prompt)
        state = loaded_state(client, model)
        log = CallLog()
        provider = RecordingProvider(
            OllamaProvider(base_url=base_url, model=model, config=gen), log
        )
        error = None
        try:
            provider.generate(request)
        except LLMError as exc:
            error = exc.code
        finally:
            provider.close()
        call = log.calls[-1]
        timings = call.timings_ms or {}
        records.append(
            {
                "step": index,
                "op": "call",
                "call": calls,
                "at": at,
                "prompt": step["prompt"],
                "case_id": prompt.get("case_id"),
                "input_sha256": call.input_sha256,
                "matches_pilot_input": call.input_sha256 == prompt.get("pilot_input_sha256"),
                "same_input_as_previous_call": call.input_sha256 == previous_input,
                "output_sha256": call.output_sha256,
                "model": model,
                "model_digest": digest,
                "generation": gen.model_dump(mode="json"),
                "loaded_before": state,
                "load_ms": timings.get("load"),
                "prompt_eval_ms": timings.get("prompt_eval"),
                "eval_ms": timings.get("eval"),
                "total_ms": timings.get("total"),
                "latency_ms": call.latency_ms,
                "input_tokens": call.input_tokens,
                "output_tokens": call.output_tokens,
                "error": error,
            }
        )
        previous_input = call.input_sha256
    client.close()
    lines = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
    (output / "calls.jsonl").write_bytes(lines.encode("utf-8"))
    meta = {
        "plan": plan_path.as_posix(),
        "plan_sha256": hashlib.sha256(plan_path.read_bytes()).hexdigest(),
        "model": model,
        "model_digest": digest,
        "ollama_url": base_url,
        "ollama_version": client_version(base_url),
        "generation_calls": calls,
        "finished_at": datetime.now(UTC).isoformat(),
    }
    (output / "run.json").write_bytes((json.dumps(meta, indent=2) + "\n").encode("utf-8"))
    return meta


def client_version(base_url: str) -> str | None:
    try:
        return str(httpx.get(f"{base_url}/api/version", timeout=10).json().get("version"))
    except (httpx.HTTPError, ValueError):
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prompt-cache diagnostic (bounded).")
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-calls", type=int, default=HARD_LIMIT)
    args = parser.parse_args(argv)
    sys.stdout.write(json.dumps(run(args.plan, args.output, args.max_calls), indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
