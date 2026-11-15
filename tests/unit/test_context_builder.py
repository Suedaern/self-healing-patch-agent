from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.domain.analysis import Classification, ErrorFinding, StackFrame
from app.domain.enums import ErrorType
from app.domain.source import (
    SourceBinaryError,
    SourceForbiddenError,
    SourceNotFoundError,
    SourceTooLargeError,
)
from app.infrastructure.source.providers import LocalRepositorySource
from app.services.context_builder import ContextBudget, ContextBuilder, estimate_tokens
from tests.helpers import TOKEN, calc_repo, make_repo

E = ErrorType


def _classification(
    category: ErrorType,
    file: str | None,
    line: int | None = None,
    *,
    frames: list[StackFrame] | None = None,
    extra: list[ErrorFinding] | None = None,
) -> Classification:
    primary = ErrorFinding(
        category=category, message="msg", file=file, line=line, frames=frames or []
    )
    return Classification(
        category=category, primary=primary, findings=[primary, *(extra or [])], reason="test"
    )


@pytest.fixture
def repo(tmp_path: Path) -> LocalRepositorySource:
    return LocalRepositorySource(calc_repo(tmp_path / "repo"))


def _symlinks_supported(tmp_path: Path) -> bool:
    try:
        (tmp_path / "probe-link").symlink_to(tmp_path)
    except (OSError, NotImplementedError):
        return False
    return True


# ------------------------------------------------------------------ local source provider
def test_reads_text_file(repo: LocalRepositorySource) -> None:
    assert "def add" in repo.read_text("src/calc.py")


@pytest.mark.parametrize(
    "path",
    ["../outside.py", "src/../../outside.py", "/etc/passwd", "C:/Windows/win.ini", "src\\calc.py"],
)
def test_traversal_and_absolute_paths_rejected(repo: LocalRepositorySource, path: str) -> None:
    with pytest.raises(SourceForbiddenError):
        repo.read_text(path)


@pytest.mark.parametrize("path", [".env", ".git/config", "keys/id_rsa", "deploy/server.pem"])
def test_sensitive_files_never_read(repo: LocalRepositorySource, path: str) -> None:
    with pytest.raises(SourceForbiddenError, match="sensitive"):
        repo.read_text(path)


def test_missing_and_directory(repo: LocalRepositorySource) -> None:
    with pytest.raises(SourceNotFoundError):
        repo.read_text("src/missing.py")
    with pytest.raises(SourceNotFoundError):
        repo.read_text("src")


def test_binary_and_non_utf8_rejected(tmp_path: Path) -> None:
    source = LocalRepositorySource(
        make_repo(tmp_path, {"img.png": b"\x89PNG\r\n\x1a\n\x00\x00", "latin.py": b"x = '\xe9'\n"})
    )
    with pytest.raises(SourceBinaryError):
        source.read_text("img.png")
    with pytest.raises(SourceBinaryError):
        source.read_text("latin.py")


def test_too_large_rejected(tmp_path: Path) -> None:
    source = LocalRepositorySource(
        make_repo(tmp_path, {"big.py": "x = 1\n" * 1000}), max_file_bytes=100
    )
    with pytest.raises(SourceTooLargeError):
        source.read_text("big.py")


def test_bom_and_crlf_normalized(tmp_path: Path) -> None:
    source = LocalRepositorySource(make_repo(tmp_path, {"a.py": b"\xef\xbb\xbfx = 1\r\ny = 2\r\n"}))
    assert source.read_text("a.py") == "x = 1\ny = 2\n"


def test_symlink_to_outside_file_rejected(tmp_path: Path) -> None:
    if not _symlinks_supported(tmp_path):
        pytest.skip("symlinks not permitted on this system")
    outside = tmp_path / "outside-secret.py"
    outside.write_text("SECRET = 1\n")
    repo_root = make_repo(tmp_path / "repo", {"ok.py": "x = 1\n"})
    (repo_root / "link.py").symlink_to(outside)
    (repo_root / "linkdir").symlink_to(tmp_path, target_is_directory=True)
    source = LocalRepositorySource(repo_root)
    with pytest.raises(SourceForbiddenError, match="symlink"):
        source.read_text("link.py")
    with pytest.raises(SourceForbiddenError, match="symlink"):
        source.read_text("linkdir/outside-secret.py")


def test_symlink_inside_repo_also_rejected(tmp_path: Path) -> None:
    if not _symlinks_supported(tmp_path):
        pytest.skip("symlinks not permitted on this system")
    repo_root = make_repo(tmp_path / "repo", {"real.py": "x = 1\n"})
    (repo_root / "alias.py").symlink_to(repo_root / "real.py")
    with pytest.raises(SourceForbiddenError):
        LocalRepositorySource(repo_root).read_text("alias.py")


@pytest.mark.skipif(os.name != "nt", reason="Windows junction check")
def test_windows_junction_escape_rejected(tmp_path: Path) -> None:
    import subprocess

    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x.py").write_text("SECRET = 1\n")
    repo_root = make_repo(tmp_path / "repo", {"ok.py": "x = 1\n"})
    result = subprocess.run(  # noqa: S603 - fixed arguments, test only
        ["cmd", "/c", "mklink", "/J", str(repo_root / "junction"), str(outside)],  # noqa: S607
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        pytest.skip("cannot create junction")
    with pytest.raises(SourceForbiddenError):
        LocalRepositorySource(repo_root).read_text("junction/x.py")


# ------------------------------------------------------------------ context builder
def test_name_error_context_uses_enclosing_function_and_imports(
    repo: LocalRepositorySource,
) -> None:
    context = ContextBuilder().build(_classification(E.NAME_ERROR, "src/calc.py", 6), repo)
    [function, imports] = sorted(context.snippets, key=lambda s: s.start_line, reverse=True)
    assert (function.start_line, function.end_line) == (5, 6)
    assert "return a + c" in function.content
    assert "enclosing definition" in function.reason
    assert "primary error location" in function.reason
    assert (imports.start_line, imports.end_line) == (1, 2)
    assert imports.reason == "module imports"
    assert context.files == ["src/calc.py"]
    assert context.total_chars == sum(len(s.content) for s in context.snippets)
    assert context.estimated_tokens == estimate_tokens(context.total_chars)


def test_syntax_error_file_uses_line_window(tmp_path: Path) -> None:
    source = LocalRepositorySource(
        make_repo(tmp_path, {"m.py": "\n".join(f"x{i} = {i}" for i in range(60)) + "\ndef f(\n"})
    )
    context = ContextBuilder(ContextBudget(window_lines=5)).build(
        _classification(E.SYNTAX_ERROR, "m.py", 61), source
    )
    [snippet] = context.snippets
    assert (snippet.start_line, snippet.end_line) == (56, 61)


def test_stack_frames_add_more_files(repo: LocalRepositorySource) -> None:
    frames = [
        StackFrame(raw_path="tests/test_calc.py", repo_path="tests/test_calc.py", line=5),
        StackFrame(raw_path="src/calc.py", repo_path="src/calc.py", line=6),
        StackFrame(raw_path="/usr/lib/python3.13/x.py", repo_path=None, line=1),
    ]
    context = ContextBuilder().build(
        _classification(E.NAME_ERROR, "src/calc.py", 6, frames=frames), repo
    )
    assert context.files == ["src/calc.py", "tests/test_calc.py"]
    reasons = [s.reason for s in context.snippets if s.path == "tests/test_calc.py"]
    assert any("stack frame of primary error" in r for r in reasons)


def test_module_not_found_adds_dependency_manifest(repo: LocalRepositorySource) -> None:
    context = ContextBuilder().build(_classification(E.MODULE_NOT_FOUND, "src/calc.py", 1), repo)
    manifest = next(s for s in context.snippets if s.path == "requirements.txt")
    assert "pytest==8.3.0" in manifest.content
    assert "dependency manifest" in manifest.reason
    # Absent manifests (pyproject.toml, setup.cfg, ...) are expected and not reported.
    assert context.omitted == []


def test_assertion_failure_adds_imported_definitions(repo: LocalRepositorySource) -> None:
    context = ContextBuilder().build(
        _classification(E.PYTEST_ASSERTION_FAILURE, "tests/test_calc.py", 9), repo
    )
    definitions = [s for s in context.snippets if s.path == "src/calc.py"]
    assert {"add", "sub"} <= {
        name for s in definitions for name in ("add", "sub") if f"def {name}" in s.content
    }
    assert all("imported by failing test" in s.reason for s in definitions)
    assert not any("def area" in s.content for s in definitions)  # not imported -> not included


def test_missing_source_file_is_omitted_with_reason(repo: LocalRepositorySource) -> None:
    context = ContextBuilder().build(_classification(E.NAME_ERROR, "src/gone.py", 3), repo)
    assert context.snippets == []
    assert [(o.path, o.reason.split(":")[0]) for o in context.omitted] == [
        ("src/gone.py", "not_found")
    ]


def test_sensitive_and_unsafe_references_from_logs_are_omitted(repo: LocalRepositorySource) -> None:
    extra = [
        ErrorFinding(category=E.NAME_ERROR, message="m", file=".env", line=1),
        ErrorFinding(category=E.NAME_ERROR, message="m", file="../../etc/passwd", line=1),
    ]
    context = ContextBuilder().build(
        _classification(E.NAME_ERROR, "src/calc.py", 6, extra=extra), repo
    )
    omitted = {o.path: o.reason for o in context.omitted}
    assert omitted[".env"].startswith("forbidden")
    assert omitted["../../etc/passwd"].startswith("forbidden")
    assert TOKEN not in context.model_dump_json()
    assert context.files == ["src/calc.py"]


def test_max_files_limit(tmp_path: Path) -> None:
    files = {f"m{i}.py": f"x = {i}\n" for i in range(5)}
    source = LocalRepositorySource(make_repo(tmp_path, files))
    extra = [
        ErrorFinding(category=E.NAME_ERROR, message="m", file=f"m{i}.py", line=1)
        for i in range(1, 5)
    ]
    context = ContextBuilder(ContextBudget(max_files=2)).build(
        _classification(E.NAME_ERROR, "m0.py", 1, extra=extra), source
    )
    assert context.files == ["m0.py", "m1.py"]
    assert {o.path for o in context.omitted} == {"m2.py", "m3.py", "m4.py"}
    assert all(o.reason == "max_files limit reached" for o in context.omitted)


def test_token_budget_truncates_and_omits(tmp_path: Path) -> None:
    big = "\n".join(f"line_{i} = '{'y' * 60}'" for i in range(200))
    source = LocalRepositorySource(make_repo(tmp_path, {"a.py": big, "b.py": big}))
    budget = ContextBudget(max_tokens=600, window_lines=150, max_snippet_chars=100_000)
    extra = [ErrorFinding(category=E.NAME_ERROR, message="m", file="b.py", line=100)]
    context = ContextBuilder(budget).build(
        _classification(E.NAME_ERROR, "a.py", 100, extra=extra), source
    )
    assert context.total_chars <= 600 * 4
    assert context.estimated_tokens <= 600
    assert context.snippets[0].truncated
    assert any(o.path == "b.py" and o.reason == "token budget exhausted" for o in context.omitted)


def test_per_snippet_char_limit(tmp_path: Path) -> None:
    source = LocalRepositorySource(
        make_repo(tmp_path, {"a.py": "\n".join("x" * 50 for _ in range(100))})
    )
    context = ContextBuilder(ContextBudget(max_snippet_chars=500, window_lines=50)).build(
        _classification(E.NAME_ERROR, "a.py", 50), source
    )
    assert all(len(s.content) <= 500 for s in context.snippets)
    assert context.snippets[0].truncated


def test_file_over_builder_size_limit_omitted(tmp_path: Path) -> None:
    source = LocalRepositorySource(make_repo(tmp_path, {"a.py": "x = 1\n" * 500}))
    context = ContextBuilder(ContextBudget(max_file_bytes=1000)).build(
        _classification(E.NAME_ERROR, "a.py", 1), source
    )
    assert context.omitted[0].reason.startswith("too_large")


def test_secrets_in_source_are_redacted_and_flagged(tmp_path: Path) -> None:
    source = LocalRepositorySource(
        make_repo(tmp_path, {"cfg.py": f'API_TOKEN = "{TOKEN}"\nprint(undefined_name)\n'})
    )
    context = ContextBuilder().build(_classification(E.NAME_ERROR, "cfg.py", 2), source)
    assert TOKEN not in context.model_dump_json()
    assert context.snippets[0].redacted


def test_overlapping_ranges_merged(repo: LocalRepositorySource) -> None:
    extra = [ErrorFinding(category=E.NAME_ERROR, message="m", file="src/calc.py", line=6)]
    context = ContextBuilder().build(
        _classification(E.NAME_ERROR, "src/calc.py", 6, extra=extra), repo
    )
    ranges = [(s.start_line, s.end_line) for s in context.snippets]
    assert len(ranges) == len(set(ranges))


def test_no_primary_finding_gives_empty_context(repo: LocalRepositorySource) -> None:
    classification = Classification(category=E.UNKNOWN, primary=None, findings=[], reason="none")
    context = ContextBuilder().build(classification, repo)
    assert context.snippets == []
    assert context.total_chars == 0


def test_context_building_is_deterministic(repo: LocalRepositorySource) -> None:
    classification = _classification(E.PYTEST_ASSERTION_FAILURE, "tests/test_calc.py", 9)
    first = ContextBuilder().build(classification, repo)
    second = ContextBuilder().build(classification, repo)
    assert first == second
