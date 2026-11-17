"""FAZ 7D-0 scripts: outcome-blind pilot case selection and host resource summaries."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.benchmark.dataset import load_benchmark

ROOT = Path(__file__).resolve().parents[2]
POST_HOC = [
    "ast-04-reversed-sort",
    "ast-06-mutable-default",
    "ast-07-format-padding",
    "dep-06-constraints-file",
]


def test_pilot_selection_is_deterministic_stratified_and_frozen() -> None:
    from scripts.select_pilot_cases import select_cases

    cases = load_benchmark(ROOT / "benchmark" / "v1").cases
    chosen = select_cases(cases, salt="model-pilot-7b-v1", n=6, exclude=POST_HOC)
    assert chosen == select_cases(
        list(reversed(cases)), salt="model-pilot-7b-v1", n=6, exclude=POST_HOC
    )
    assert len({c["category"] for c in chosen}) == 6  # one case per category
    assert not {c["case_id"] for c in chosen} & set(POST_HOC)
    supported = {c.case_id for c in cases if c.meta.supported}
    assert {c["case_id"] for c in chosen} <= supported
    # the frozen plan and the pilot configuration use exactly this selection
    frozen = json.loads(
        (ROOT / "experiments" / "plans" / "model-pilot-7b-v1" / "case_selection.json").read_bytes()
    )
    assert frozen["cases"] == chosen
    from app.benchmark.config import load_config

    config = load_config(ROOT / "experiments" / "configs" / "model-pilot-7b-v1.yaml")
    assert config.cases.ids is not None
    assert sorted(config.cases.ids) == sorted(c["case_id"] for c in chosen)


def test_pilot_selection_depends_on_the_salt_and_rejects_too_many_categories() -> None:
    from scripts.select_pilot_cases import select_cases

    cases = load_benchmark(ROOT / "benchmark" / "v1").cases
    a = select_cases(cases, salt="a", n=6)
    b = select_cases(cases, salt="b", n=6)
    assert a != b
    with pytest.raises(ValueError, match="exceeds"):
        select_cases(cases, salt="a", n=99)


def _sample(ts: str, cpu: float, ws_mib: int, free_mib: int, gpu_mib: int, util: int) -> str:
    return json.dumps(
        {
            "ts": ts,
            # one-element list collapsed to an object, as ConvertTo-Json does
            "ollama": {
                "pid": 7,
                "cpu_s": cpu,
                "working_set": ws_mib * 2**20,
                "private_bytes": 2**20,
            },
            "mem_free_kb": free_mib * 1024,
            "mem_total_kb": 16000 * 1024,
            "gpu": {"memory_used_mib": gpu_mib, "memory_total_mib": 4096, "utilization_pct": util},
        }
    )


def test_host_summary_per_trial_window(tmp_path: Path) -> None:
    from scripts.summarize_host_samples import main

    samples = tmp_path / "host.jsonl"
    samples.write_text(
        "\n".join(
            [
                _sample("2026-11-17T10:00:00Z", 100.0, 30, 6000, 0, 0),
                _sample("2026-11-17T10:00:02Z", 100.0, 30, 6000, 0, 0),
                _sample("2026-11-17T10:00:10Z", 108.0, 3000, 2000, 3900, 80),
                _sample("2026-11-17T10:00:20Z", 116.0, 3100, 1500, 3950, 60),
            ]
        )
        + "\n",
        "utf-8",
    )
    executions = tmp_path / "executions.csv"
    executions.write_text(
        "trial_id,started_at,finished_at\n"
        "t1,2026-11-17T10:00:05Z,2026-11-17T10:00:20Z\n"
        "t2,2026-11-17T10:00:21Z,\n",
        "utf-8",
    )
    out = tmp_path / "summary.json"
    assert (
        main(
            [
                "--samples",
                str(samples),
                "--executions",
                str(executions),
                "--out",
                str(out),
                "--cores",
                "8",
            ]
        )
        == 0
    )
    result = json.loads(out.read_bytes())
    (trial,) = result["trials"]  # unfinished trials are skipped
    assert trial["trial_id"] == "t1"
    assert trial["samples"] == 2
    assert trial["ollama_cpu_cores_busy"] == 0.8  # 8 cpu-s over 10 s
    assert trial["ollama_cpu_pct_of_machine"] == 10.0
    assert trial["ollama_working_set_peak_mib"] == 3100
    assert trial["system_memory_free_min_mib"] == 1500
    assert trial["system_memory_used_peak_mib"] == 14500
    assert trial["gpu_memory_used_peak_mib"] == 3950
    assert trial["gpu_utilization_mean_pct"] == 70.0
    assert result["before_first_trial"]["ollama_cpu_cores_busy"] == 0.0
    assert result["run"]["samples"] == 4


def test_host_summary_never_invents_values(tmp_path: Path) -> None:
    from scripts.summarize_host_samples import summarize

    one = [
        {"t": 1.0, "ts": "x", "ollama": [], "mem_free_kb": None, "mem_total_kb": None, "gpu": None}
    ]
    result = summarize(one, [], cores=8)
    assert result["run"] == {"samples": 1, "available": False}
    two = [dict(one[0]), {**one[0], "t": 2.0}]
    window = summarize(two, [], cores=8)["run"]
    assert window["available"] is True
    assert window["gpu_memory_used_peak_mib"] is None
    assert window["system_memory_free_min_mib"] is None
