"""Summarise host resource samples (scripts/sample_host_resources.ps1) per time window.

For the whole run and for every trial of an experiment (``executions.csv``):

* Ollama processes: CPU utilisation (delta processor time / wall time / logical cores and as
  "cores busy"), peak working set and private bytes (sum over Ollama processes);
* system memory: peak used and minimum free physical memory;
* GPU: peak used memory and mean / max utilisation (nvidia-smi).

Windows with fewer than two samples report ``null``; nothing is interpolated or estimated.

Usage::

    python scripts/summarize_host_samples.py --samples host.jsonl \
        --executions data/benchmarks/<id>/executions.csv --out host_summary.json
"""

from __future__ import annotations

import argparse
import csv
import json
import os
from datetime import datetime
from pathlib import Path
from statistics import mean
from typing import Any

MIB = 1024 * 1024


def _ts(value: str) -> float:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def load_samples(path: Path) -> list[dict[str, Any]]:
    samples = []
    for line in path.read_text("utf-8-sig").splitlines():
        if not line.strip():
            continue
        sample = json.loads(line)
        ollama = sample.get("ollama") or []
        if isinstance(ollama, dict):  # ConvertTo-Json collapses one-element arrays
            ollama = [ollama]
        sample["ollama"] = ollama
        sample["t"] = _ts(sample["ts"])
        samples.append(sample)
    samples.sort(key=lambda s: s["t"])
    return samples


def _cpu_seconds(sample: dict[str, Any]) -> dict[int, float]:
    return {p["pid"]: p["cpu_s"] for p in sample["ollama"] if p.get("cpu_s") is not None}


def summarize_window(
    samples: list[dict[str, Any]], start: float, end: float, cores: int
) -> dict[str, Any]:
    window = [s for s in samples if start <= s["t"] <= end]
    if len(window) < 2:
        return {"samples": len(window), "available": False}
    first, last = window[0], window[-1]
    elapsed = last["t"] - first["t"]
    cpu_first, cpu_last = _cpu_seconds(first), _cpu_seconds(last)
    # Processes present at both ends; a process that started inside the window counts from 0.
    busy = sum(cpu_last[p] - cpu_first.get(p, 0.0) for p in cpu_last)
    ws = [sum(p.get("working_set") or 0 for p in s["ollama"]) for s in window]
    private = [sum(p.get("private_bytes") or 0 for p in s["ollama"]) for s in window]
    free = [s["mem_free_kb"] for s in window if s.get("mem_free_kb") is not None]
    total = next((s["mem_total_kb"] for s in window if s.get("mem_total_kb")), None)
    gpus = [s["gpu"] for s in window if s.get("gpu")]
    return {
        "samples": len(window),
        "available": True,
        "seconds": round(elapsed, 1),
        "ollama_cpu_cores_busy": round(busy / elapsed, 2) if elapsed > 0 else None,
        "ollama_cpu_pct_of_machine": round(100 * busy / elapsed / cores, 1)
        if elapsed > 0
        else None,
        "ollama_working_set_peak_mib": round(max(ws) / MIB),
        "ollama_private_bytes_peak_mib": round(max(private) / MIB),
        "system_memory_used_peak_mib": round((total - min(free)) / 1024)
        if free and total
        else None,
        "system_memory_free_min_mib": round(min(free) / 1024) if free else None,
        "gpu_memory_used_peak_mib": max(g["memory_used_mib"] for g in gpus) if gpus else None,
        "gpu_memory_total_mib": gpus[0]["memory_total_mib"] if gpus else None,
        "gpu_utilization_mean_pct": round(mean(g["utilization_pct"] for g in gpus), 1)
        if gpus
        else None,
        "gpu_utilization_max_pct": max(g["utilization_pct"] for g in gpus) if gpus else None,
    }


def summarize(
    samples: list[dict[str, Any]], executions: list[dict[str, str]], cores: int
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "logical_cores": cores,
        "samples": len(samples),
        "run": summarize_window(samples, samples[0]["t"], samples[-1]["t"], cores)
        if samples
        else {"available": False},
        "trials": [],
    }
    for row in executions:
        if not row.get("finished_at"):
            continue
        window = summarize_window(samples, _ts(row["started_at"]), _ts(row["finished_at"]), cores)
        out["trials"].append({"trial_id": row["trial_id"], **window})
    if samples:
        idle = [s for s in samples if executions and s["t"] < _ts(executions[0]["started_at"])]
        out["before_first_trial"] = (
            summarize_window(idle, idle[0]["t"], idle[-1]["t"], cores) if len(idle) > 1 else None
        )
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--samples", type=Path, required=True)
    parser.add_argument("--executions", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cores", type=int, default=os.cpu_count() or 1)
    args = parser.parse_args(argv)
    with args.executions.open(encoding="utf-8", newline="") as handle:
        executions = list(csv.DictReader(handle))
    result = summarize(load_samples(args.samples), executions, args.cores)
    args.out.write_text(json.dumps(result, indent=1) + "\n", "utf-8")
    print(json.dumps(result["run"], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
