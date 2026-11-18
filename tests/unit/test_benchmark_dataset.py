"""Benchmark manifest, case schema, integrity hashing and uniqueness rules."""

from __future__ import annotations

import json
import re
import shutil
from collections import Counter
from pathlib import Path

import pytest

from app.benchmark.dataset import (
    BenchmarkError,
    case_tree_sha256,
    load_benchmark,
    load_case,
    load_unverified_cases,
    near_duplicates,
    validate_cases,
    write_manifest,
)
from app.domain.enums import ErrorType

ROOT = Path(__file__).resolve().parents[2] / "benchmark" / "v1"
SUPPORTED = [e for e in ErrorType if e is not ErrorType.UNKNOWN]


@pytest.fixture(scope="module")
def benchmark():  # type: ignore[no-untyped-def]
    return load_benchmark(ROOT)


def test_shipped_benchmark_is_valid_and_balanced(benchmark) -> None:  # type: ignore[no-untyped-def]
    assert benchmark.version == "1.0.0"
    assert len(benchmark.cases) >= 40
    supported = Counter(c.meta.category for c in benchmark.cases if c.meta.supported)
    assert set(supported) == set(SUPPORTED)
    assert min(supported.values()) >= 5  # enough cases per category
    assert sum(1 for c in benchmark.cases if not c.meta.supported) >= 3
    assert benchmark.warnings == []  # no near-duplicate sources


def test_every_case_is_complete(benchmark) -> None:  # type: ignore[no-untyped-def]
    for case in benchmark.cases:
        assert case.ci_log
        assert case.commit_sha is not None
        assert re.fullmatch(r"[0-9a-f]{40}", case.commit_sha)
        assert case.meta.source.license
        assert case.meta.environment.python == "3.13"
        if case.meta.supported:
            assert case.reference_files
            assert case.meta.difficulty in ("easy", "medium", "hard")


def test_families_and_sources_are_distinct(benchmark) -> None:  # type: ignore[no-untyped-def]
    families = [c.meta.family for c in benchmark.cases]
    assert len(families) == len(set(families))
    sources = {"\n".join(sorted(c.repo_files.values())) for c in benchmark.cases}
    assert len(sources) == len(benchmark.cases)
    projects = {c.meta.snapshot.repository for c in benchmark.cases}
    assert len(projects) == len(benchmark.cases)


def test_reference_is_not_part_of_the_agent_input(benchmark) -> None:  # type: ignore[no-untyped-def]
    for case in benchmark.cases:
        for rel, fixed in case.reference_files.items():
            assert case.repo_files[rel] != fixed
            assert not rel.startswith("tests/")
            assert "/test_" not in f"/{rel}"
        assert not any(p.startswith(("reference/", "case.yaml")) for p in case.repo_files)


def _copy(tmp_path: Path) -> Path:
    target = tmp_path / "bench"
    shutil.copytree(ROOT, target, ignore=shutil.ignore_patterns("__pycache__"))
    return target


def test_modified_case_is_refused(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    path = root / "cases" / "nam-01-variable-typo" / "repo" / "cart.py"
    path.write_bytes(path.read_bytes() + b"# tampered\n")
    with pytest.raises(BenchmarkError, match="differs from the manifest"):
        load_benchmark(root)


def test_unlisted_and_missing_cases_are_refused(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    shutil.copytree(root / "cases" / "nam-01-variable-typo", root / "cases" / "extra-case")
    with pytest.raises(BenchmarkError, match="not in the manifest"):
        load_benchmark(root)
    shutil.rmtree(root / "cases" / "extra-case")
    shutil.rmtree(root / "cases" / "nam-02-missing-import")
    with pytest.raises(BenchmarkError, match="missing"):
        load_benchmark(root)


def test_missing_manifest(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    (root / "manifest.json").unlink()
    with pytest.raises(BenchmarkError, match=r"manifest.json"):
        load_benchmark(root)


def test_duplicate_case_id_in_manifest(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    manifest = json.loads((root / "manifest.json").read_bytes())
    manifest["cases"].append(manifest["cases"][0])
    (root / "manifest.json").write_bytes(json.dumps(manifest).encode())
    with pytest.raises(BenchmarkError, match="more than once"):
        load_benchmark(root)


def _edit_yaml(case_dir: Path, old: str, new: str) -> None:
    path = case_dir / "case.yaml"
    text = path.read_bytes().decode()
    assert old in text
    path.write_bytes(text.replace(old, new, 1).encode())


def test_duplicate_case_id_and_family_rejected(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    clone = root / "cases" / "nam-99-clone"
    shutil.copytree(root / "cases" / "nam-01-variable-typo", clone)
    problems = validate_cases(load_unverified_cases(root))
    assert any("duplicate case_id nam-01-variable-typo" in p for p in problems)
    assert any("family name.local_typo already used" in p for p in problems)
    assert any("directory name" in p for p in problems)


@pytest.mark.parametrize(
    ("case_id", "old", "new", "message"),
    [
        (
            "nam-01-variable-typo",
            "test_cart.py::test_cart_total",
            "test_cart.py::test_nope",
            "target test",
        ),
        ("nam-01-variable-typo", "category: NAME_ERROR", "category: UNKNOWN", "supported category"),
        ("uns-01-zero-division", "out_of_scope_reason", "x_out_of_scope_reason", "invalid"),
        ("nam-01-variable-typo", "difficulty: easy", "difficulty: trivial", "invalid"),
        ("nam-01-variable-typo", "license: MIT", "license: ''", "invalid"),
    ],
)
def test_broken_metadata(tmp_path: Path, case_id: str, old: str, new: str, message: str) -> None:
    root = _copy(tmp_path)
    case_dir = root / "cases" / case_id
    _edit_yaml(case_dir, old, new)
    with pytest.raises(BenchmarkError, match=message):
        load_benchmark(root, verify=False)


def test_corrupt_yaml_and_missing_metadata(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    case_dir = root / "cases" / "nam-01-variable-typo"
    (case_dir / "case.yaml").write_bytes(b"case_id: [unclosed\n")
    with pytest.raises(BenchmarkError, match=r"invalid case.yaml"):
        load_case(case_dir)
    (case_dir / "case.yaml").unlink()
    with pytest.raises(BenchmarkError, match=r"case.yaml missing"):
        load_case(case_dir)


def test_reference_rules(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    case_dir = root / "cases" / "nam-01-variable-typo"
    (case_dir / "reference" / "test_cart.py").write_bytes(b"def test_cart_total():\n    pass\n")
    (case_dir / "reference" / "new_module.py").write_bytes(b"x = 1\n")
    problems = validate_cases([load_case(case_dir)])
    assert any("modifies test file" in p for p in problems)
    assert any("creates new file" in p for p in problems)
    shutil.rmtree(case_dir / "reference")
    problems = validate_cases([load_case(case_dir)])
    assert any("without a reference fix" in p for p in problems)


def test_crlf_and_missing_log_rejected(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    case_dir = root / "cases" / "nam-01-variable-typo"
    (case_dir / "ci.log").unlink()
    assert any("ci.log missing" in p for p in validate_cases([load_case(case_dir)]))
    (case_dir / "repo" / "cart.py").write_bytes(b"x = 1\r\n")
    with pytest.raises(BenchmarkError, match="CRLF"):
        load_case(case_dir)


def test_tree_hash_is_content_based(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    case_dir = root / "cases" / "ast-01-off-by-one-range"
    before = case_tree_sha256(case_dir)
    assert before == case_tree_sha256(ROOT / "cases" / "ast-01-off-by-one-range")
    (case_dir / "repo" / "__pycache__").mkdir()
    (case_dir / "repo" / "__pycache__" / "x.pyc").write_bytes(b"\0")
    assert case_tree_sha256(case_dir) == before  # caches are ignored
    (case_dir / "repo" / "series.py").write_bytes(b"def sum_to(n):\n    return 0\n")
    assert case_tree_sha256(case_dir) != before


def test_manifest_round_trip_is_reproducible(tmp_path: Path, benchmark) -> None:  # type: ignore[no-untyped-def]
    commits = {c.case_id: c.commit_sha or "" for c in benchmark.cases}
    digest = write_manifest(tmp_path, benchmark.name, benchmark.version, benchmark.cases, commits)
    assert digest == benchmark.sha256  # same inputs -> byte-identical manifest


def _with(case, case_id: str, files: dict[str, str]):  # type: ignore[no-untyped-def]
    return case.__class__(
        **{
            **{f: getattr(case, f) for f in case.__dataclass_fields__},
            "meta": case.meta.model_copy(update={"case_id": case_id}),
            "repo_files": files,
        }
    )


def test_near_duplicates_of_large_sources_use_the_linear_line_comparison(benchmark) -> None:  # type: ignore[no-untyped-def]
    import time

    case = benchmark.by_id()["nam-01-variable-typo"]
    big = "".join(
        f"def helper_{i}(value):\n    return value * {i} + {i % 7}\n" for i in range(6000)
    )
    assert len(big) > 100_000  # the character-level matcher would not finish in reasonable time
    edited = big.replace("return value * 10 + 3", "return value * 10 - 3")
    other = "".join(f"class Other{i}:\n    size = {i * 3}\n" for i in range(6000))
    cases = [
        _with(case, "big-a", {"lib.py": big, "test_lib.py": "def test_x():\n    pass\n"}),
        _with(case, "big-b", {"lib.py": edited, "test_lib.py": "def test_y():\n    pass\n"}),
        _with(case, "big-c", {"lib.py": other, "test_lib.py": "def test_z():\n    pass\n"}),
    ]
    started = time.perf_counter()
    pairs = near_duplicates(cases)
    assert time.perf_counter() - started < 10
    assert [(a, b) for a, b, _ in pairs] == [("big-a", "big-b")]
    assert pairs[0][2] >= 0.99


def test_near_duplicate_detection(benchmark) -> None:  # type: ignore[no-untyped-def]
    case = benchmark.by_id()["nam-01-variable-typo"]
    assert near_duplicates(
        [
            case,
            case.__class__(
                **{
                    **{f: getattr(case, f) for f in case.__dataclass_fields__},
                    "meta": case.meta.model_copy(update={"case_id": "nam-01-copy"}),
                }
            ),
        ]
    )
