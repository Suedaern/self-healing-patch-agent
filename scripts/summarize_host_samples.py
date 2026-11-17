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
import itertools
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


def window_cpu_seconds(window: list[dict[str, Any]]) -> float:
    """Processor time of the Ollama processes inside the window, per process: last seen value
    minus the value at the window's first sample (0 for a process that started inside the
    window). Processes that exit inside the window keep the time up to their last sample, so a
    runner unloaded before the window ends is not lost (Ollama 0.40 also starts short-lived
    helper runners). CPU after a process's last sample is not seen (at most one interval)."""
    first: dict[int, float] = {
        p["pid"]: float(p["cpu_s"]) for p in window[0]["ollama"] if p.get("cpu_s") is not None
    }
    last: dict[int, float] = {}
    for sample in window:
        for p in sample["ollama"]:
            if p.get("cpu_s") is not None:
                last[p["pid"]] = float(p["cpu_s"])
    return float(sum(value - first.get(pid, 0.0) for pid, value in last.items()))


def summarize_window(
    samples: list[dict[str, Any]], start: float, end: float, cores: int
) -> dict[str, Any]:
    window = [s for s in samples if start <= s["t"] <= end]
    if len(window) < 2:
        return {"samples": len(window), "available": False}
    first, last = window[0], window[-1]
    elapsed = last["t"] - first["t"]
    busy = window_cpu_seconds(window)
    ws = [sum(p.get("working_set") or 0 for p in s["ollama"]) for s in window]
    private = [sum(p.get("private_bytes") or 0 for p in s["ollama"]) for s in window]
    free = [s["mem_free_kb"] for s in window if s.get("mem_free_kb") is not None]
    avail = [s["mem_available_kb"] for s in window if s.get("mem_available_kb") is not None]
    low = avail or free  # FAZ 7D-1 samples: available memory; FAZ 7D-0 pilot: free memory
    total = next((s["mem_total_kb"] for s in window if s.get("mem_total_kb")), None)
    gpus = [s["gpu"] for s in window if s.get("gpu")]
    pagefile = [s["pagefile_usage_mib"] for s in window if s.get("pagefile_usage_mib") is not None]
    paging = [s["pages_input_per_s"] for s in window if s.get("pages_input_per_s") is not None]
    commit = [s["commit_bytes"] for s in window if s.get("commit_bytes") is not None]
    gaps = sorted(b["t"] - a["t"] for a, b in itertools.pairwise(window))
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
        "system_memory_used_peak_mib": round((total - min(low)) / 1024) if low and total else None,
        "system_memory_free_min_mib": round(min(free) / 1024) if free else None,
        "system_memory_available_min_mib": round(min(avail) / 1024) if avail else None,
        "pagefile_usage_peak_mib": max(pagefile) if pagefile else None,
        "pagefile_usage_start_mib": pagefile[0] if pagefile else None,
        "pages_input_per_s_mean": round(mean(paging), 1) if paging else None,
        "pages_input_per_s_max": max(paging) if paging else None,
        "commit_peak_mib": round(max(commit) / MIB) if commit else None,
        "sample_interval_s_median": round(gaps[len(gaps) // 2], 3),
        "sample_interval_s_max": round(gaps[-1], 3),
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
