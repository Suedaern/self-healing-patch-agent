"""Context builder v3 on every benchmark case (development and validation sets).

- v3 is frozen like v1/v2: the development benchmark selection must match its golden file.
- On every case v3 only reads agent-visible repository files (never ``reference/`` or the
  case metadata), stays within the budget, records every left-out range and is deterministic.
- The LLM-free evaluation module computes the oracle only after the context is built.
"""

from __future__ import annotations

import json
import warnings
from pathlib import Path

import pytest

from app.benchmark.context_eval import (
    case_oracle,
    composition,
    coverage_metrics,
    evaluate_case,
    summarize,
    touched_lines,
)
from app.benchmark.context_snapshot import benchmark_snapshot, build_case_context, diff_snapshots
from app.benchmark.dataset import Benchmark, load_benchmark
from app.services.context_builder import ContextBudget, ContextBuilder
from app.services.token_counter import CharEstimate

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "tests" / "fixtures" / "context" / "context_v3_golden.json"


@pytest.fixture(scope="module")
def dev() -> Benchmark:
    return load_benchmark(ROOT / "benchmark" / "v1")


@pytest.fixture(scope="module")
def validation() -> Benchmark:
    return load_benchmark(ROOT / "benchmark" / "validation-v1")


def test_v3_selection_matches_golden_snapshot(dev: Benchmark) -> None:
    golden = json.loads(GOLDEN.read_bytes())
    current = benchmark_snapshot(dev, "v3")
    assert diff_snapshots(golden, current) == []
    assert golden == current
    assert golden["context_builder"] == "v3"


@pytest.mark.parametrize("which", ["dev", "validation"])
def test_v3_invariants_on_every_case(
    which: str, dev: Benchmark, validation: Benchmark, tmp_path: Path
) -> None:
    benchmark = dev if which == "dev" else validation
    warnings.simplefilter("ignore", SyntaxWarning)
    builder = ContextBuilder(version="v3")
    for case in sorted(benchmark.cases, key=lambda c: c.case_id):
        _cls, first, requested = build_case_context(case, builder, tmp_path / "a")
        _cls, second, _ = build_case_context(case, builder, tmp_path / "b")
        assert first.model_dump() == second.model_dump(), case.case_id
        assert set(requested) <= set(case.repo_files) | _probe_misses(requested, case.repo_files)
        assert not any(p.startswith(("reference/", "case.yaml", "ci.log")) for p in requested)
        assert first.budget_tokens_used is not None
        assert first.budget_tokens_used <= first.budget_tokens, case.case_id
        for snippet in first.snippets:
            lines = case.repo_files[snippet.path].splitlines()
            expected = "\n".join(lines[snippet.start_line - 1 : snippet.end_line])
            assert snippet.content == expected or snippet.redacted, case.case_id


def _probe_misses(requested: list[str], files: dict[str, str]) -> set[str]:
    """Module-path probes that do not exist (e.g. ``src/pkg.py``) are allowed reads."""
    return {p for p in requested if p not in files}


def test_touched_lines_and_metrics() -> None:
    old = ["a", "b", "c", "d"]
    assert touched_lines(old, ["a", "B", "c", "d"]) == [2]
    assert touched_lines(old, ["a", "b", "x", "c", "d"]) == [2, 3]  # insertion: neighbours
    assert touched_lines(old, ["a", "d"]) == [2, 3]


def test_evaluation_on_one_case_uses_the_oracle_only_afterwards(
    validation: Benchmark,
) -> None:
    case = validation.by_id()["boltons-bytes2human-boundary"]
    oracle = case_oracle(case)
    assert oracle.touched == {"boltons/strutils.py": [561, 562, 565]}
    assert any("bytes2human" in s[0] for s in oracle.symbols["boltons/strutils.py"])
    result = evaluate_case(case, ["v2", "v3"], tokenizer=CharEstimate(4.0), repeats=1)
    v2, v3 = result["versions"]["v2"], result["versions"]["v3"]
    assert v2["coverage"]["line_coverage"] == 0.0  # FAZ 8C-0: M1, first 200 lines only
    assert v3["coverage"]["all_touched_lines"] is True
    assert v3["coverage"]["all_symbols_complete"] is True
    assert v3["patch_A1"]["all_touched_lines"] is True
    assert v3["budget"]["silent_truncations"] == 0
    assert v3["analysis_prompt_tokens"] > v3["budget"]["exact_tokens"]
    summary = summarize([result], ["v2", "v3"])
    assert summary["v3"]["cases_all_touched_lines"] == 1
    assert summary["v2"]["cases_all_touched_lines"] == 0


def test_composition_and_coverage_helpers(validation: Benchmark, tmp_path: Path) -> None:
    case = validation.by_id()["docstring-google-union-returns"]
    _cls, context, _ = build_case_context(
        case, ContextBuilder(ContextBudget(max_tokens=6000), version="v3"), tmp_path
    )
    oracle = case_oracle(case)
    ranges: dict[str, list[tuple[int, int]]] = {}
    for s in context.snippets:
        ranges.setdefault(s.path, []).append((s.start_line, s.end_line))
    metrics = coverage_metrics(ranges, oracle)
    assert metrics["all_touched_lines"] is True  # module-level regex (FAZ 8C-0: M4)
    parts = composition(context, oracle)
    assert abs(sum(parts["share"].values()) - 1.0) < 0.01
    assert parts["reference_file_without_relevant_symbol"] == []


def test_recorded_evaluation_is_checksummed_and_consistent() -> None:
    """FAZ 8C-1B: recorded LLM-free evaluation (experiments/context-eval/context-v3-eval-1)."""
    import hashlib

    folder = ROOT / "experiments" / "context-eval" / "context-v3-eval-1"
    entries = (folder / "SHA256SUMS").read_bytes().decode().splitlines()
    assert len(entries) == 17
    for entry in entries:
        digest, filename = entry.split(maxsplit=1)
        data = (folder / filename.lstrip("*")).read_bytes()
        assert hashlib.sha256(data).hexdigest() == digest, filename
    summary = json.loads((folder / "summary_validation-v1.json").read_bytes())
    assert summary["v2"]["cases"] == summary["v3"]["cases"] == 11
    assert summary["v2"]["cases_all_touched_lines"] == 4  # FAZ 8C-0 value reproduced
    assert summary["v3"]["cases_all_touched_lines"] == 10
    assert summary["v3"]["cases_exact_tokens_over_budget"] == 0
    assert summary["v3"]["silent_truncations"] == 0
    dev_summary = json.loads((folder / "summary_v1.json").read_bytes())
    assert (
        dev_summary["v3"]["cases_all_touched_lines"] >= dev_summary["v2"]["cases_all_touched_lines"]
    )
    reproduction = json.loads((folder / "v2_reproduction.json").read_bytes())
    assert len(reproduction) == 11
    assert all(case["snippets_identical"] for case in reproduction.values())
    check = json.loads((folder / "tokenizer_check.json").read_bytes())
    assert check["analysis"]["single_call_exact"] == check["analysis"]["single_call_records"] == 44
    assert check["patch"]["single_call_exact"] == check["patch"]["single_call_records"] == 130
