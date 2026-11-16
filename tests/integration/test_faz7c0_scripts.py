"""FAZ 7C-0 scripts: archive re-analysis, cost estimate, connection probe CLI."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / "experiments" / "archive" / "feedback-ablation-v2-1"


def _tree_hashes(directory: Path) -> dict[str, str]:
    return {
        p.relative_to(directory).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(directory.rglob("*"))
        if p.is_file()
    }


def test_reanalysis_reproduces_the_original_ablation_without_touching_it(tmp_path: Path) -> None:
    from scripts.reanalyze_archive import main

    before = _tree_hashes(ARCHIVE)
    assert main(["--archive", str(ARCHIVE), "--output", str(tmp_path / "out")]) == 0
    assert _tree_hashes(ARCHIVE) == before  # byte-identical archive

    analysis = json.loads((tmp_path / "out" / "strategy_analysis.json").read_bytes())
    (comparison,) = analysis["secondary"]
    assert comparison["contrast"] == "retry_with_feedback - single"
    success = comparison["success"]
    # identical to the originally reported Onay C result
    assert success["difference"] == pytest.approx(0.0612, abs=1e-4)
    assert success["ci95"] == [0.0, 0.1429]
    assert success["p_value"] == 0.25
    assert success["cases_b_better"] == [
        "ast-06-mutable-default",
        "att-01-string-method-typo",
        "att-07-renamed-class-attribute",
    ]
    assert analysis["summary"]["single"]["strict_rsr"]["denominator"] == 47
    assert analysis["summary"]["retry_with_feedback"]["strict_rsr"]["denominator"] == 45
    assert analysis["nondeterminism"]["calls_with_hashes"] == 0  # not recorded before 7C-0
    provenance = json.loads((tmp_path / "out" / "provenance.json").read_bytes())
    assert provenance["source_schema_revision"] == "0008"
    assert provenance["outcome_codes"]["verified"] == 31
    codes = json.loads((tmp_path / "out" / "outcome_codes.json").read_bytes())
    assert len(codes) == 98


def test_reanalysis_refuses_to_write_into_the_archive() -> None:
    from scripts.reanalyze_archive import main

    with pytest.raises(SystemExit, match="refusing"):
        main(["--archive", str(ARCHIVE), "--output", "experiments/archive/x"])


def test_reanalysis_refuses_a_modified_archive(tmp_path: Path) -> None:
    import shutil

    from scripts.reanalyze_archive import main

    copy = tmp_path / "copy"
    shutil.copytree(ARCHIVE, copy)
    (copy / "summary.json").write_bytes(b"{}")
    with pytest.raises(SystemExit, match=r"archive file changed: summary\.json"):
        main(["--archive", str(copy), "--output", str(tmp_path / "out")])


def test_cost_estimate_from_the_archived_ablation(tmp_path: Path) -> None:
    from scripts.estimate_experiment_cost import main

    out = tmp_path / "cost.json"
    assert main(["--trials", str(ARCHIVE / "trials.csv"), "--output", str(out)]) == 0
    result: dict[str, Any] = json.loads(out.read_bytes())
    assert result["paired_cases"] == 49
    assert result["matrix"] == {"cases": 49, "strategies": 3, "repetitions": 3}
    measured = result["variants"]["as_measured"]
    fixed = result["variants"]["fixed_connection"]
    assert measured["trials_per_strategy"] == 147
    assert measured["seconds_per_trial"]["single"] == pytest.approx(29.5, abs=0.1)
    assert fixed["total_hours_central"] < measured["total_hours_central"]
    assert fixed["total_hours_lower"] <= fixed["total_hours_central"]
    assert 2000 < result["median_client_overhead_per_call_ms"] < 2100


def test_probe_cli_writes_the_measurement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import scripts.probe_llm_connection as cli

    monkeypatch.setattr(cli, "probe_connection", lambda url, samples: {"url": url, "n": samples})
    out = tmp_path / "probe.json"
    assert cli.main(["--url", "http://127.0.0.1:1", "--samples", "2", "--output", str(out)]) == 0
    data = json.loads(out.read_bytes())
    assert data["probes"] == [{"url": "http://127.0.0.1:1", "n": 2}]
    assert "fresh" in data["method"]
    assert json.loads(capsys.readouterr().out)["probes"] == data["probes"]
    with pytest.raises(SystemExit):
        cli.main(["--url", "x", "--samples", "0"])


def test_prompt_cache_plan_cap_and_requests(tmp_path: Path) -> None:
    from scripts.diagnose_prompt_cache import HARD_LIMIT, build_request, load_plan, run

    plan_dir = ROOT / "experiments" / "diagnostics" / "prompt-cache-v1"
    plan = load_plan(plan_dir / "plan.json")
    follow = load_plan(plan_dir / "plan-followup.json")
    assert plan["_calls"] + follow["_calls"] == HARD_LIMIT == 24
    analysis = build_request(json.loads((plan_dir / "prompts" / "P.json").read_bytes()))
    assert [m.role for m in analysis.messages] == ["system", "user"]
    assert analysis.json_schema is not None
    warm = build_request(json.loads((plan_dir / "prompts" / "W.json").read_bytes()))
    assert warm.json_schema is None
    assert len(warm.messages) == 1
    with pytest.raises(SystemExit, match="limit"):
        run(plan_dir / "plan.json", tmp_path / "x", max_calls=3)  # refused before any call
    assert not (tmp_path / "x").exists()
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"steps": [{"op": "delete"}]}), encoding="utf-8")
    with pytest.raises(SystemExit, match="unknown step"):
        load_plan(bad)


def test_prompt_cache_summary_of_the_archived_runs(tmp_path: Path) -> None:
    from scripts.summarize_prompt_cache import main

    archive = ROOT / "experiments" / "archive" / "prompt-cache-v1-1"
    out = tmp_path / "s.json"
    assert main([str(archive / "run1"), str(archive / "run2-followup"), "--output", str(out)]) == 0
    assert out.read_bytes() == (archive / "summary.json").read_bytes()
    summary = json.loads(out.read_bytes())
    assert summary["calls"] == 24
    assert summary["per_prompt"]["P"]["distinct_outputs"] == 4
