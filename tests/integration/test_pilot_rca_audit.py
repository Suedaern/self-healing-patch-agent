"""FAZ 8C-2C: the pilot root-cause audit record and the findings it rests on (no LLM, no tests run
in Docker). The U+200B test pins down the current behaviour of the frozen components; a fix needs
a new component version and approval (docs/faz8c2c-pilot-root-cause-analysis.md, P0-1)."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import tarfile
from pathlib import Path
from typing import Any

from app.agents.analysis_agent import neutralize_markers

ROOT = Path(__file__).resolve().parents[2]
AUDIT = ROOT / "experiments" / "audits" / "shpa-v2-pilot-1-rca"
ERRATA = ROOT / "experiments" / "errata" / "shpa-v2-pilot-1"
PILOT = ROOT / "experiments" / "archive" / "shpa-v2-pilot-1"


def _checksums_hold(directory: Path) -> list[str]:
    names = []
    for entry in (directory / "SHA256SUMS").read_bytes().decode().splitlines():
        digest, filename = entry.split(maxsplit=1)
        name = filename.lstrip("*")
        assert hashlib.sha256((directory / name).read_bytes()).hexdigest() == digest, name
        names.append(name)
    listed = {p.relative_to(directory).as_posix() for p in directory.rglob("*") if p.is_file()}
    assert set(names) == listed - {"SHA256SUMS"}
    return names


def _json(name: str) -> Any:
    return json.loads((AUDIT / name).read_bytes())


def test_audit_errata_and_pilot_archive_are_checksummed() -> None:
    names = _checksums_hold(AUDIT)
    assert "README.md" in names
    assert "scripts/rca_pilot_matrix.py.txt" in names
    for name in names:
        if not name.endswith(".gz"):
            data = (AUDIT / name).read_bytes()
            assert b"\r\n" not in data
            assert b"AppData" not in data
    _checksums_hold(ERRATA)
    _checksums_hold(PILOT)  # the frozen pilot archive is unchanged


def test_run_artifacts_tarball_matches_the_artifact_list() -> None:
    expected = {}
    for line in (AUDIT / "artifacts_sha256.txt").read_text("utf-8").splitlines():
        digest, name = line.split("  ", 1)
        expected[name] = digest
    seen = {}
    with tarfile.open(fileobj=io.BytesIO((AUDIT / "run_artifacts.tar.gz").read_bytes())) as tar:
        for member in tar.getmembers():
            assert member.mtime == 0
            handle = tar.extractfile(member)
            assert handle is not None
            seen[member.name] = hashlib.sha256(handle.read()).hexdigest()
    assert seen == expected
    assert len(seen) == 217


def test_matrix_covers_every_trial_and_reports_the_coded_distribution() -> None:
    matrix = _json("rca_matrix.json")
    assert len(matrix) == 30
    with (PILOT / "a" / "trials.csv").open(encoding="utf-8", newline="") as handle:
        assert len(list(csv.DictReader(handle))) == 10
    supported = [r for r in matrix if r["supported"]]
    assert len(supported) == 24
    assert all(r["analysis_code"] and r["analysis_code_rationale"] for r in supported)
    summary = _json("rca_summary.json")
    assert summary["analysis_codes"]["all_supported"] == {
        "D": 4, "K": 8, "T": 6, "Y": 3, "R": 2, "G": 1,
    }  # fmt: skip
    attempts = summary["patch_attempts"]
    assert attempts["total"] == 52
    assert attempts["applied"] == 11
    assert attempts["applied_fixed_any_target"] == 0
    assert (attempts["zwsp_in_old_block"], attempts["zwsp_in_new_block"]) == (5, 9)
    unsupported = [r for r in matrix if not r["supported"]]
    assert {tuple(r["failure_tags"]) for r in unsupported} == {
        ("dogru_guvenli_ret_siniflandirici",)
    }


def test_arm_a_boltons_prompt_was_truncated_by_the_provider() -> None:
    rows = _json("prompt_token_counts.json")["rows"]
    boltons_a = [r for r in rows if r["arm"] == "A" and r["case"].startswith("boltons")]
    assert {(r["exact_prompt_tokens"], r["provider_first_call_prompt_tokens"])
            for r in boltons_a} == {(8918, 4098)}  # fmt: skip
    others = [r for r in rows if not (r["arm"] == "A" and r["case"].startswith("boltons"))]
    assert all(r["exact_prompt_tokens"] == r["provider_first_call_prompt_tokens"] for r in others)
    assert not any(r["exceeds_6144"] for r in rows if r["arm"] in ("B", "C"))


def test_safe_v2_counterfactual_and_independent_syntax_check() -> None:
    replay = _json("apply_counterfactual.json")
    b_would_apply = [r for r in replay if r["arm"] == "B" and r["recorded"] == "block_not_found"
                     and r["safe_v2_with_shown_ranges"].startswith("applies")]  # fmt: skip
    assert [(r["case"], r["attempt"]) for r in b_would_apply] == [
        ("boltons-research-shared-subtrees", 2), ("boltons-research-shared-subtrees", 3),
    ]  # fmt: skip
    syntax = [a for a in _json("rca_attempts.json")
              if a["rejection_code"] == "syntax_error_after_patch"]  # fmt: skip
    assert len(syntax) == 3
    for attempt in syntax:  # safe-v2's refusals are real syntax errors
        assert all(
            v.startswith("SyntaxError") for v in attempt["independent_syntax_check"].values()
        )


def test_marker_neutralisation_makes_doctest_blocks_uncopyable() -> None:
    """P0-1: the patch prompt shows neutralised text, but old_block must match the file."""
    source = '    """\n    >>> research(root, query)\n    """\n'
    shown = neutralize_markers(source)
    assert shown != source
    assert "​" in shown
    assert source.count(shown) == 0  # a block copied verbatim from the prompt never matches
    assert shown.replace(">>​>", ">>>") == source  # the mapping is exactly reversible


def test_memory_audit_timeline() -> None:
    audit = _json("memory_audit.json")
    assert audit["samples_below_threshold"] == 47
    episodes = audit["episodes"]
    assert len(episodes) == 4
    assert min(e["min_available_mib"] for e in episodes) == 573
    assert all(p["guard_ok"] for p in audit["per_trial"])
    assert min(p["guard_pre_trial_mib"][0] for p in audit["per_trial"]) == 1634
    low_trials = {p["position"] for p in audit["per_trial"] if p["samples_below_threshold"]}
    assert all(
        p["model"] == "qwen2.5-7b"
        for p in audit["per_trial"]
        if p["position"] in low_trials and p["samples_below_threshold"]
    )
