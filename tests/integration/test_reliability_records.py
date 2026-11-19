"""FAZ 8C-1C records: Errata E3 and the deterministic development evaluation are checksummed
and consistent; the original FAZ 8B errata directory is untouched."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
E3 = ROOT / "experiments" / "errata" / "validation-v1-1-e3"
EVAL = ROOT / "experiments" / "dev-eval" / "faz8c1c-reliability-1"


def _verify(folder: Path) -> int:
    entries = (folder / "SHA256SUMS").read_bytes().decode().splitlines()
    for entry in entries:
        digest, name = entry.split(maxsplit=1)
        data = (folder / name.lstrip("*")).read_bytes()
        assert hashlib.sha256(data).hexdigest() == digest, name
    return len(entries)


def test_errata_e3_is_checksummed_and_states_the_observational_finding() -> None:
    assert _verify(E3) == 2
    text = (E3 / "ERRATA-E3.md").read_text("utf-8")
    assert "nedensellik iddias" in text  # observational, no causal claim
    data = json.loads((E3 / "e3_prompt_window.json").read_bytes())
    summary = data["summary"]
    assert summary["analysis_prompts"] == 66
    assert summary["over_num_ctx"] == 18
    assert summary["over_prompt_limit"] == 24
    assert len(summary["cases_over_num_ctx"]) == 3  # corrected: three cases, not four
    assert summary["over_num_ctx_single_call_success"] == 0
    assert summary["within_num_ctx"] == 48
    assert summary["within_num_ctx_single_call_success"] == 44
    assert sum(p["over_num_ctx"] for p in data["prompts"]) == 18


def test_original_errata_directory_is_unchanged() -> None:
    folder = ROOT / "experiments" / "errata" / "validation-v1-1"
    assert _verify(folder) >= 1
    assert b"## E3" not in (folder / "ERRATA.md").read_bytes()


def test_development_evaluation_is_checksummed_and_consistent() -> None:
    assert _verify(EVAL) == 6
    summary = json.loads((EVAL / "summary.json").read_bytes())
    assert summary["budget"]["limit"] == 6144
    validation = summary["prompt_budget"]["validation-v1"]
    for key in ("v2b_analysis", "v2c_analysis"):
        part = validation[key]
        assert part["within_limit_after_budget"] == part["prompts"] == 11
        assert part["critical_lines_kept"] == part["critical_lines_in_context"]
        assert part["max_tokens_final"] <= 6144
    assert validation["v2b_analysis"]["max_tokens_initial"] > 6144  # 3500 alone is not safe
    patch = validation["v2bc_patch"]
    assert patch["max_tokens_final"] <= 6144
    assert patch["refused"] == 0
    replay = summary["patch_replay"]
    assert (
        replay["exact_v1_reproduces_archive"]["same"]
        == replay["exact_v1_reproduces_archive"]["comparable"]
    )
    assert replay["safe_v2"].get("block_outside_shown_context", 0) == 0
    assert replay["safe_v2"]["test_file_forbidden"] == replay["exact_v1"]["test_file_forbidden"]
    assert replay["safe_v2"]["syntax_error_after_patch"] == 5
    analysis = summary["analysis_validation"]
    assert analysis["v1"]["accepted"] == 44
    assert analysis["v2"]["rejected_by_category"]["confidence_out_of_range"] == 18
