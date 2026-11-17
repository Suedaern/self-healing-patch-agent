"""FAZ 7D-1 scripts: host summary with exiting runners and paging fields; model pre-check."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from scripts.summarize_host_samples import summarize_window, window_cpu_seconds

ROOT = Path(__file__).resolve().parents[2]


def _s(t: float, procs: list[tuple[int, float]], **extra: Any) -> dict[str, Any]:
    return {
        "t": t,
        "ts": "x",
        "ollama": [{"pid": pid, "name": "llama-server", "cpu_s": cpu} for pid, cpu in procs],
        **extra,
    }


def test_cpu_of_a_runner_that_exits_inside_the_window_is_kept() -> None:
    window = [
        _s(0, [(1, 10.0)]),  # old runner, present at the start
        _s(1, [(1, 12.0), (2, 0.5)]),  # new runner starts
        _s(2, [(2, 4.0)]),  # old runner unloaded
        _s(3, [(2, 9.0), (3, 0.1)]),  # short-lived helper
        _s(4, []),  # everything unloaded before the window ends
    ]
    # 2 s of the old runner (from the window start) + 9 s of the new + 0.1 s of the helper
    assert window_cpu_seconds(window) == 11.1


def test_window_reports_available_memory_page_file_and_paging() -> None:
    window = [
        _s(
            0,
            [],
            mem_available_kb=5000 * 1024,
            mem_total_kb=16000 * 1024,
            pagefile_usage_mib=1808,
            pages_input_per_s=0,
            commit_bytes=20 * 2**30,
        ),
        _s(
            1.01,
            [],
            mem_available_kb=1800 * 1024,
            mem_total_kb=16000 * 1024,
            pagefile_usage_mib=2025,
            pages_input_per_s=400,
            commit_bytes=25 * 2**30,
        ),
    ]
    result = summarize_window(window, 0, 2, cores=8)
    assert result["system_memory_available_min_mib"] == 1800
    assert result["system_memory_used_peak_mib"] == 14200
    assert result["system_memory_free_min_mib"] is None  # not reported by the new sampler
    assert result["pagefile_usage_start_mib"] == 1808
    assert result["pagefile_usage_peak_mib"] == 2025
    assert result["pages_input_per_s_max"] == 400
    assert result["commit_peak_mib"] == 25 * 1024
    assert result["sample_interval_s_median"] == 1.01


class _Manager:
    def __init__(self) -> None:
        self.state = ["left-over"]

    def loaded(self) -> list[dict[str, Any]]:
        return [{"name": n, "model": n, "digest": None} for n in self.state]

    def installed_digest(self, model: str) -> str | None:
        return None

    def unload(self, model: str) -> dict[str, Any]:
        self.state.remove(model)
        return {"unloaded": True, "ms": 1}


def test_precheck_makes_no_llm_call_for_non_ollama_models_and_tests_the_guard(
    tmp_path: Path,
) -> None:
    from scripts.model_precheck import run_precheck

    config = ROOT / "experiments" / "configs" / "model-comparison-v1-oracle-validation.yaml"
    manager = _Manager()
    result = run_precheck(config, manager=manager)
    assert result["llm_calls_made"] == 0
    assert [m.get("skipped") for m in result["models"]] == ["not an Ollama model"] * 2
    guard = result["memory_guard"]
    assert guard["configured"]["min_available_mib"] == 768
    assert guard["self_test_impossible_threshold"]["ok"] is False
    assert result["final_unload"][0]["model"] == "left-over"
    assert result["loaded_after"] == []
    json.dumps(result)
