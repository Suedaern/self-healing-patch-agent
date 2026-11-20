"""Context builder v2 (rules R1-R3) and the v1 freeze.

- v1 must stay byte-for-byte identical to the golden snapshot taken before v2 existed.
- v2 must be deterministic, stay within the budget and the repository, and never read
  benchmark metadata or reference fixes.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.benchmark.context_snapshot import (
    RecordingSource,
    benchmark_snapshot,
    diff_snapshots,
    rules_of,
)
from app.benchmark.dataset import load_benchmark
from app.domain.analysis import Classification, ErrorFinding
from app.domain.enums import ErrorType
from app.infrastructure.source.providers import LocalRepositorySource
from app.services.context_builder import (
    ContextBudget,
    ContextBuilder,
    requirement_includes,
    resolve_include,
)
from tests.helpers import make_repo

E = ErrorType
ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "tests" / "fixtures" / "context"
TARGETS = {
    "ast-04-reversed-sort": ("games/leaderboard.py", "R1"),
    "ast-06-mutable-default": ("todo/items.py", "R1"),
    "ast-07-format-padding": ("orders.py", "R1"),
    "dep-06-constraints-file": ("constraints.txt", "R3"),
}


# ------------------------------------------------------------------ golden snapshots
@pytest.fixture(scope="module")
def benchmark():  # type: ignore[no-untyped-def]
    return load_benchmark(ROOT / "benchmark" / "v1")


@pytest.fixture(scope="module")
def snapshots(benchmark):  # type: ignore[no-untyped-def]
    return {v: benchmark_snapshot(benchmark, v) for v in ("v1", "v2")}


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_selection_matches_golden_snapshot(snapshots, version: str) -> None:  # type: ignore[no-untyped-def]
    golden = json.loads((GOLDEN / f"context_{version}_golden.json").read_bytes())
    assert diff_snapshots(golden, snapshots[version]) == []
    assert golden == snapshots[version]


def test_v1_golden_predates_v2() -> None:
    golden = json.loads((GOLDEN / "context_v1_golden.json").read_bytes())
    assert golden["context_builder"] == "v1"
    assert all(case["rules"] == [] for case in golden["cases"].values())
    assert golden["benchmark"]["sha256"].startswith("7b50d1f3")


def test_v2_changes_only_the_expected_cases(snapshots) -> None:  # type: ignore[no-untyped-def]
    changes = {c["case_id"]: c for c in diff_snapshots(snapshots["v1"], snapshots["v2"])}
    added = {k: c["added_files"] for k, c in changes.items() if c["added_files"]}
    assert added == {case: [path] for case, (path, _rule) in TARGETS.items()}
    for case, (_path, rule) in TARGETS.items():
        assert changes[case]["rules"] == [rule]
    for case_id, change in changes.items():
        assert change["removed_files"] == []  # v2 never drops what v1 selected
        if case_id not in TARGETS:
            # Remaining differences: R2 probes for submodules that do not exist, or the reason
            # text of a file v1 already selected (dep-04 includes requirements-dev.txt).
            assert change["only_reasons_changed"] or not change["snippets_changed"], case_id


def test_v2_is_deterministic(benchmark, snapshots) -> None:  # type: ignore[no-untyped-def]
    assert benchmark_snapshot(benchmark, "v2") == snapshots["v2"]


def test_reads_stay_inside_the_agent_visible_repository(snapshots, benchmark) -> None:  # type: ignore[no-untyped-def]
    for version in ("v1", "v2"):
        for case_id, case in snapshots[version]["cases"].items():
            for path in case["requested_paths"]:
                assert ".." not in path.split("/"), path
                assert not path.startswith("/"), path
                assert not path.startswith(("reference/", "case.yaml", "ci.log")), path
            assert set(case["files"]) <= set(benchmark.by_id()[case_id].repo_files)


def test_unknown_version_rejected() -> None:
    with pytest.raises(ValueError, match="unknown context builder version"):
        ContextBuilder(version="v9")  # type: ignore[arg-type]  # (v4 exists since FAZ 8C-2D-1)


# ------------------------------------------------------------------ R1
def _finding(category: ErrorType, file: str | None, line: int | None = None) -> ErrorFinding:
    return ErrorFinding(category=category, message="m", file=file, line=line)


def _split_assertion(test_file: str = "tests/test_shop.py") -> Classification:
    """The pytest split seen in the benchmark: location-less primary + located secondary."""
    primary = _finding(E.PYTEST_ASSERTION_FAILURE, None)
    located = _finding(E.PYTEST_ASSERTION_FAILURE, test_file, 5)
    return Classification(
        category=E.PYTEST_ASSERTION_FAILURE,
        primary=primary,
        findings=[primary, located],
        reason="t",
    )


SHOP = {
    "shop/__init__.py": "",
    "shop/cart.py": "def total(items):\n    return sum(items) - 1\n",
    "tests/test_shop.py": (
        "from shop.cart import total\n\n\ndef test_total():\n    assert total([1, 2]) == 3\n"
    ),
}


def test_r1_uses_the_located_finding_for_imports(tmp_path: Path) -> None:
    source = LocalRepositorySource(make_repo(tmp_path, SHOP))
    v1 = ContextBuilder().build(_split_assertion(), source)
    v2 = ContextBuilder(version="v2").build(_split_assertion(), source)
    assert v1.files == ["tests/test_shop.py"]
    assert v2.files == ["tests/test_shop.py", "shop/cart.py"]
    assert rules_of(v2) == ["R1"]
    cart = next(s for s in v2.snippets if s.path == "shop/cart.py")
    assert "[total]" in cart.reason
    assert "[R1]" in cart.reason


def test_r1_not_needed_when_primary_has_a_location(tmp_path: Path) -> None:
    source = LocalRepositorySource(make_repo(tmp_path, SHOP))
    primary = _finding(E.PYTEST_ASSERTION_FAILURE, "tests/test_shop.py", 5)
    classification = Classification(
        category=E.PYTEST_ASSERTION_FAILURE, primary=primary, findings=[primary], reason="t"
    )
    v1 = ContextBuilder().build(classification, source)
    v2 = ContextBuilder(version="v2").build(classification, source)
    assert v1 == v2
    assert rules_of(v2) == []


def test_r1_ignores_located_findings_of_another_category(tmp_path: Path) -> None:
    source = LocalRepositorySource(make_repo(tmp_path, SHOP))
    primary = _finding(E.PYTEST_ASSERTION_FAILURE, None)
    other = _finding(E.NAME_ERROR, "tests/test_shop.py", 5)
    classification = Classification(
        category=E.PYTEST_ASSERTION_FAILURE,
        primary=primary,
        findings=[primary, other],
        reason="t",
    )
    v2 = ContextBuilder(version="v2").build(classification, source)
    assert "shop/cart.py" not in v2.files  # no anchor -> no import expansion
    assert rules_of(v2) == []


def test_r1_picks_the_first_located_finding_deterministically(tmp_path: Path) -> None:
    files = {**SHOP, "tests/test_other.py": "from shop import cart\n\n\ndef test_x():\n    pass\n"}
    source = LocalRepositorySource(make_repo(tmp_path, files))
    primary = _finding(E.PYTEST_ASSERTION_FAILURE, None)
    first = _finding(E.PYTEST_ASSERTION_FAILURE, "tests/test_shop.py", 5)
    second = _finding(E.PYTEST_ASSERTION_FAILURE, "tests/test_other.py", 5)
    classification = Classification(
        category=E.PYTEST_ASSERTION_FAILURE,
        primary=primary,
        findings=[primary, first, second],
        reason="t",
    )
    builder = ContextBuilder(version="v2")
    context = builder.build(classification, source)
    assert context.files[0] == "tests/test_shop.py"
    assert builder.build(classification, source) == context


# ------------------------------------------------------------------ R2
def _assertion(test_file: str) -> Classification:
    primary = _finding(E.PYTEST_ASSERTION_FAILURE, test_file, 4)
    return Classification(
        category=E.PYTEST_ASSERTION_FAILURE, primary=primary, findings=[primary], reason="t"
    )


def test_r2_resolves_plain_and_submodule_imports(tmp_path: Path) -> None:
    files = {
        "pkg/__init__.py": "",
        "pkg/alpha.py": "A = 1\n",
        "pkg/beta.py": "B = 2\n",
        "test_pkg.py": (
            "import json\nimport pkg.alpha\nfrom pkg import beta\n\n"
            "def test_x():\n    assert pkg.alpha.A + beta.B == 4\n"
        ),
    }
    source = LocalRepositorySource(make_repo(tmp_path, files))
    v1 = ContextBuilder().build(_assertion("test_pkg.py"), source)
    v2 = ContextBuilder(version="v2").build(_assertion("test_pkg.py"), source)
    assert "pkg/alpha.py" not in v1.files
    assert "pkg/beta.py" not in v1.files
    assert {"pkg/alpha.py", "pkg/beta.py"} <= set(v2.files)
    assert "json.py" not in v2.files  # stdlib/third-party imports do not resolve to the repo
    assert rules_of(v2) == ["R2"]


def test_r2_adds_at_most_three_modules_in_source_order(tmp_path: Path) -> None:
    modules = {f"m{i}.py": f"X{i} = {i}\n" for i in range(5)}
    test = "".join(f"import m{i}\n" for i in range(5)) + "\n\ndef test_x():\n    assert False\n"
    source = LocalRepositorySource(make_repo(tmp_path, {**modules, "test_m.py": test}))
    context = ContextBuilder(version="v2").build(_assertion("test_m.py"), source)
    assert [f for f in context.files if f != "test_m.py"] == ["m0.py", "m1.py", "m2.py"]


def test_r2_does_not_duplicate_v1_imports(tmp_path: Path) -> None:
    source = LocalRepositorySource(make_repo(tmp_path, SHOP))
    context = ContextBuilder(version="v2").build(_assertion("tests/test_shop.py"), source)
    assert context.files == ["tests/test_shop.py", "shop/cart.py"]
    assert rules_of(context) == []


# ------------------------------------------------------------------ R3
def _dependency(category: ErrorType = E.DEPENDENCY_CONFLICT) -> Classification:
    primary = _finding(category, None)
    return Classification(category=category, primary=primary, findings=[primary], reason="t")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("-c constraints.txt\n", [("-c", "constraints.txt")]),
        ("-cconstraints.txt\n", [("-c", "constraints.txt")]),
        ("--constraint=c.txt\n", [("-c", "c.txt")]),
        ("--constraint c.txt  # pinned\n", [("-c", "c.txt")]),
        ("-r base.txt\n--requirement\tdev.txt\n", [("-r", "base.txt"), ("-r", "dev.txt")]),
        ("# -r commented.txt\npytest>=8\n--requirements-foo x\n", []),
        ("-r\n", []),
    ],
)
def test_requirement_include_parsing(text: str, expected: list[tuple[str, str]]) -> None:
    assert requirement_includes(text) == expected


@pytest.mark.parametrize(
    ("including", "target", "expected"),
    [
        ("requirements.txt", "constraints.txt", "constraints.txt"),
        ("requirements/base.txt", "../constraints.txt", "constraints.txt"),
        ("requirements/base.txt", "pins/c.txt", "requirements/pins/c.txt"),
        ("requirements.txt", "./c.txt", "c.txt"),
        ("requirements.txt", "../outside.txt", None),
        ("requirements.txt", "/etc/passwd", None),
        ("requirements.txt", "C:/x.txt", None),
        ("requirements.txt", "dir\\x.txt", None),
        ("requirements.txt", "~/x.txt", None),
        ("requirements.txt", "https://example.invalid/c.txt", None),
        ("requirements.txt", "${HOME}/c.txt", None),
        ("requirements.txt", "%USERPROFILE%/c.txt", None),
        ("requirements.txt", ".env", None),
        ("requirements.txt", "secrets/.npmrc", None),
    ],
)
def test_include_resolution_policy(including: str, target: str, expected: str | None) -> None:
    assert resolve_include(including, target) == expected


def test_r3_follows_include_chain_with_depth_limit(tmp_path: Path) -> None:
    files = {
        "requirements.txt": "-c constraints.txt\npytest>=8\n",
        "constraints.txt": "-r pins/level2.txt\npytest==7.0.0\n",
        "pins/level2.txt": "-r level3.txt\n",
        "pins/level3.txt": "too-deep==1\n",
    }
    source = LocalRepositorySource(make_repo(tmp_path, files))
    v1 = ContextBuilder().build(_dependency(), source)
    v2 = ContextBuilder(version="v2").build(_dependency(), source)
    assert v1.files == ["requirements.txt"]
    assert v2.files == ["requirements.txt", "constraints.txt", "pins/level2.txt"]
    reasons = {s.path: s.reason for s in v2.snippets}
    assert reasons["constraints.txt"] == "constraints file included by requirements.txt (-c) [R3]"
    assert "pins/level3.txt" not in v2.files  # depth > 2


def test_r3_is_cycle_safe(tmp_path: Path) -> None:
    files = {
        "requirements.txt": "-r other.txt\n",
        "other.txt": "-r requirements.txt\n-r other.txt\n",
    }
    source = LocalRepositorySource(make_repo(tmp_path, files))
    context = ContextBuilder(version="v2").build(_dependency(), source)
    assert context.files == ["requirements.txt", "other.txt"]


def test_r3_rejects_unsafe_includes_visibly(tmp_path: Path) -> None:
    files = {
        "requirements.txt": (
            "-c ../escape.txt\n-c /etc/passwd\n-r https://example.invalid/r.txt\n-c .env\n"
        ),
        ".env": "TOKEN=x\n",
    }
    root = make_repo(tmp_path / "repo", files)
    (tmp_path / "escape.txt").write_text("outside\n", encoding="utf-8")
    source = RecordingSource(LocalRepositorySource(root))
    context = ContextBuilder(version="v2").build(_dependency(), source)
    assert context.files == ["requirements.txt"]
    rejected = {o.path for o in context.omitted if "[R3]" in o.reason}
    assert rejected == {"../escape.txt", "/etc/passwd", "https://example.invalid/r.txt", ".env"}
    assert not any(p in source.requested for p in (".env", "../escape.txt", "/etc/passwd"))


def test_r3_missing_include_is_reported(tmp_path: Path) -> None:
    source = LocalRepositorySource(make_repo(tmp_path, {"requirements.txt": "-c gone.txt\n"}))
    context = ContextBuilder(version="v2").build(_dependency(), source)
    assert context.files == ["requirements.txt"]
    assert any(o.path == "gone.txt" and "not_found" in o.reason for o in context.omitted)


def test_r3_only_for_dependency_categories(tmp_path: Path) -> None:
    files = {
        "requirements.txt": "-c constraints.txt\n",
        "constraints.txt": "x==1\n",
        "app.py": "print(undefined)\n",
    }
    source = LocalRepositorySource(make_repo(tmp_path, files))
    primary = _finding(E.NAME_ERROR, "app.py", 1)
    classification = Classification(
        category=E.NAME_ERROR, primary=primary, findings=[primary], reason="t"
    )
    context = ContextBuilder(version="v2").build(classification, source)
    assert context.files == ["app.py"]
    for category in (E.MODULE_NOT_FOUND, E.IMPORT_ERROR):
        assert (
            "constraints.txt"
            in ContextBuilder(version="v2").build(_dependency(category), source).files
        )


# ------------------------------------------------------------------ budgets
def test_v2_additions_respect_max_files(tmp_path: Path) -> None:
    files = {
        "requirements.txt": "-c a.txt\n-c b.txt\n",
        "a.txt": "x==1\n",
        "b.txt": "y==1\n",
    }
    source = LocalRepositorySource(make_repo(tmp_path, files))
    context = ContextBuilder(ContextBudget(max_files=2), version="v2").build(_dependency(), source)
    assert context.files == ["requirements.txt", "a.txt"]
    assert any(o.path == "b.txt" and "max_files" in o.reason for o in context.omitted)


def test_v2_error_location_keeps_priority_in_token_budget(tmp_path: Path) -> None:
    files = {
        **SHOP,
        "shop/cart.py": "def total(items):\n" + "    x = 1\n" * 400 + "    return 0\n",
    }
    source = LocalRepositorySource(make_repo(tmp_path, files))
    budget = ContextBudget(max_tokens=60)
    context = ContextBuilder(budget, version="v2").build(_split_assertion(), source)
    assert context.snippets[0].path == "tests/test_shop.py"
    assert context.total_chars <= budget.max_tokens * 4
    assert any(s.truncated for s in context.snippets) or any(
        "token budget" in o.reason for o in context.omitted
    )
