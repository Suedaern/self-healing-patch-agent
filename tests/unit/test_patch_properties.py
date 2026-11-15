"""Property-based tests (Hypothesis) for the diff parser and path policy."""

from __future__ import annotations

import contextlib

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.core.file_policy import UnsafePathError, normalize_repo_path
from app.services.patching.canonical import diff_stats, render_file_diff
from app.services.patching.diff_parser import apply_file_patch, parse_unified_diff
from app.services.patching.models import FileEdit, PatchRejected
from app.services.patching.validator import PatchPolicy, PatchValidator

# One line of text: no surrogates, no control characters (\r, \n, \x0b, \x85, ...) and no
# Unicode line/paragraph separators, all of which str.splitlines() treats as line breaks.
LINE = st.text(
    alphabet=st.characters(exclude_categories=["Cs", "Cc", "Zl", "Zp"]),
    max_size=12,
)


def test_line_ending_only_change_is_normalized_documented_limitation() -> None:
    """Added lines take the file's newline style in UNIFIED_DIFF mode, so a change that only
    converts CRLF to LF cannot be expressed (found by Hypothesis; documented limitation)."""
    diff = render_file_diff(FileEdit("f.py", "a\r\n", "a\n"))
    [patch] = parse_unified_diff(diff)
    assert apply_file_patch("a\r\n", patch) == "a\r\n"


@st.composite
def file_pair(draw: st.DrawFn) -> tuple[str, str]:
    """Two versions of a file with the same newline style (as real edits have)."""
    newline: str = draw(st.sampled_from(["\n", "\r\n"]))
    first: list[str] = draw(st.lists(LINE, max_size=15))
    second: list[str] = draw(st.lists(LINE, max_size=15))
    endings: tuple[bool, bool] = draw(st.tuples(st.booleans(), st.booleans()))

    def render(lines: list[str], trailing: bool) -> str:
        text = newline.join(lines)
        return text + newline if lines and trailing else text

    return render(first, endings[0]), render(second, endings[1])


@settings(max_examples=500, suppress_health_check=[HealthCheck.too_slow])
@given(pair=file_pair())
def test_canonical_diff_roundtrip(pair: tuple[str, str]) -> None:
    """Whatever difflib renders, the strict parser applies exactly back to the new content."""
    original, new = pair
    if original == new:
        return
    diff = render_file_diff(FileEdit("f.py", original, new))
    if not diff:
        return
    [patch] = parse_unified_diff(diff)
    assert apply_file_patch(original, patch) == new


@settings(max_examples=400)
@given(st.text(max_size=400))
def test_parser_never_crashes_on_arbitrary_input(text: str) -> None:
    """Arbitrary input either parses or is rejected with a typed error - nothing else."""
    try:
        patches = parse_unified_diff(text)
    except PatchRejected:
        return
    for patch in patches:
        with contextlib.suppress(PatchRejected):
            apply_file_patch("a\nb\nc\n", patch)


@settings(max_examples=400)
@given(st.text(max_size=80))
def test_path_normalization_is_safe_and_idempotent(raw: str) -> None:
    try:
        path = normalize_repo_path(raw)
    except UnsafePathError:
        return
    parts = path.split("/")
    assert ".." not in parts
    assert "" not in parts
    assert not path.startswith("/")
    assert "\\" not in path
    assert normalize_repo_path(path) == path


@settings(max_examples=300)
@given(
    st.lists(
        st.sampled_from(["..", ".", "", "a", ".git", ".env", "tests", "x.py", "C:", "~"]),
        min_size=1,
        max_size=5,
    )
)
def test_validator_rejects_or_returns_safe_paths(parts: list[str]) -> None:
    validator = PatchValidator(PatchPolicy())
    try:
        path = validator.check_path("/".join(parts))
    except PatchRejected:
        return
    segments = path.split("/")
    assert ".." not in segments
    assert ".git" not in segments
    assert ".env" not in segments
    assert "tests" not in segments[:-1]


@pytest.mark.parametrize(
    ("original", "new", "added", "removed"),
    [
        ("", "++", 1, 0),  # Hypothesis counterexample: rendered as "+++", looked like a header
        ("a\n", "++", 1, 1),
        ("--\n", "x\n", 1, 1),  # removed line rendered as "---"
        ("x\n--- a/f.py\n", "x\n+++ b/f.py\n", 1, 1),
    ],
)
def test_content_lines_that_look_like_headers(
    original: str, new: str, added: int, removed: int
) -> None:
    diff = render_file_diff(FileEdit("f.py", original, new))
    [patch] = parse_unified_diff(diff)
    assert apply_file_patch(original, patch) == new
    stats = diff_stats(diff, files_changed=1)
    assert (stats.lines_added, stats.lines_removed) == (added, removed)
