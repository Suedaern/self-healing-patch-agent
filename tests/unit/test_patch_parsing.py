from __future__ import annotations

import pytest

from app.domain.enums import ErrorType
from app.services.patching.block_replacement import build_block_edits
from app.services.patching.builder import build_edits
from app.services.patching.canonical import diff_stats, render_file_diff, render_unified_diff
from app.services.patching.diff_parser import apply_file_patch, build_diff_edits, parse_unified_diff
from app.services.patching.models import (
    BlockChange,
    BlockReplacementOutput,
    DiffChange,
    FileEdit,
    PatchRejected,
    PatchRejectionCode,
    UnifiedDiffOutput,
)

R = PatchRejectionCode
CALC = "def add(a, b):\n    return a + c\n\n\ndef sub(a, b):\n    return a + b\n"
FIXED = "def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a - b\n"


def _blocks(*changes: tuple[str, str, str]) -> BlockReplacementOutput:
    return BlockReplacementOutput(
        patch_format="block_replacement",
        target_files=sorted({c[0] for c in changes}),
        changes=[BlockChange(path=p, old_block=o, new_block=n) for p, o, n in changes],
        rationale="fix",
        related_error_category=ErrorType.NAME_ERROR,
    )


def _code(fn: object) -> PatchRejectionCode:
    with pytest.raises(PatchRejected) as excinfo:
        fn()  # type: ignore[operator]
    return excinfo.value.code


# ------------------------------------------------------------------ block replacement
def test_single_block_replacement() -> None:
    [edit] = build_block_edits(_blocks(("m.py", "return a + c", "return a + b")), {"m.py": CALC})
    assert edit.new == CALC.replace("a + c", "a + b")


def test_multiple_non_overlapping_blocks_same_file() -> None:
    output = _blocks(
        ("m.py", "    return a + c\n", "    return a + b\n"),
        ("m.py", "def sub(a, b):\n    return a + b", "def sub(a, b):\n    return a - b"),
    )
    [edit] = build_block_edits(output, {"m.py": CALC})
    assert edit.new == FIXED


def test_multi_file_blocks() -> None:
    edits = build_block_edits(
        _blocks(("a.py", "x = 1", "x = 2"), ("b.py", "y = 1", "y = 3")),
        {"a.py": "x = 1\n", "b.py": "y = 1\n"},
    )
    assert {e.path: e.new for e in edits} == {"a.py": "x = 2\n", "b.py": "y = 3\n"}


def test_block_not_found() -> None:
    assert (
        _code(lambda: build_block_edits(_blocks(("m.py", "return a * c", "x")), {"m.py": CALC}))
        is R.BLOCK_NOT_FOUND
    )


def test_whitespace_must_match_exactly() -> None:
    assert (
        _code(lambda: build_block_edits(_blocks(("m.py", "return  a + c", "x")), {"m.py": CALC}))
        is R.BLOCK_NOT_FOUND
    )


def test_block_ambiguous() -> None:
    assert (
        _code(lambda: build_block_edits(_blocks(("m.py", "(a, b):", "(a, b, c):")), {"m.py": CALC}))
        is R.BLOCK_AMBIGUOUS
    )


def test_overlapping_occurrences_count_as_ambiguous() -> None:
    assert (
        _code(lambda: build_block_edits(_blocks(("m.py", "aa", "b")), {"m.py": "aaa\n"}))
        is R.BLOCK_AMBIGUOUS
    )


def test_overlapping_changes_rejected() -> None:
    output = _blocks(
        ("m.py", "def add(a, b):\n    return a + c", "X"), ("m.py", "return a + c\n\n", "Y")
    )
    assert _code(lambda: build_block_edits(output, {"m.py": CALC})) is R.OVERLAPPING_CHANGES


def test_no_op_change_rejected() -> None:
    assert (
        _code(
            lambda: build_block_edits(
                _blocks(("m.py", "return a + c", "return a + c")), {"m.py": CALC}
            )
        )
        is R.NO_OP_CHANGE
    )


def test_file_not_provided() -> None:
    assert (
        _code(lambda: build_block_edits(_blocks(("other.py", "x", "y")), {"m.py": CALC}))
        is R.FILE_NOT_IN_CONTEXT
    )


def test_crlf_file_keeps_crlf() -> None:
    crlf = CALC.replace("\n", "\r\n")
    [edit] = build_block_edits(
        _blocks(("m.py", "def add(a, b):\n    return a + c", "def add(a, b):\n    return a + b")),
        {"m.py": crlf},
    )
    assert edit.new == crlf.replace("a + c", "a + b")
    assert "\n" not in edit.new.replace("\r\n", "")


def test_deterministic_result() -> None:
    output = _blocks(("m.py", "return a + c", "return a + b"))
    assert build_block_edits(output, {"m.py": CALC}) == build_block_edits(output, {"m.py": CALC})


# ------------------------------------------------------------------ unified diff parsing
DIFF = (
    "--- a/m.py\n+++ b/m.py\n"
    "@@ -1,2 +1,2 @@\n def add(a, b):\n-    return a + c\n+    return a + b\n"
)


def test_valid_diff_applies() -> None:
    [patch] = parse_unified_diff(DIFF)
    assert patch.path == "m.py"
    assert apply_file_patch(CALC, patch) == CALC.replace("a + c", "a + b")


def test_git_style_headers_and_bare_paths() -> None:
    git_style = "diff --git a/m.py b/m.py\nindex 123..456 100644\n" + DIFF
    assert parse_unified_diff(git_style)[0].path == "m.py"
    bare = DIFF.replace("a/m.py", "m.py").replace("b/m.py", "m.py")
    assert parse_unified_diff(bare)[0].path == "m.py"


def test_two_hunks() -> None:
    diff = (
        "--- a/m.py\n+++ b/m.py\n"
        "@@ -2 +2 @@\n-    return a + c\n+    return a + b\n"
        "@@ -6 +6 @@\n-    return a + b\n+    return a - b\n"
    )
    [patch] = parse_unified_diff(diff)
    assert apply_file_patch(CALC, patch) == FIXED


@pytest.mark.parametrize(
    ("diff", "code"),
    [
        ("", R.DIFF_MALFORMED),
        ("not a diff at all", R.DIFF_MALFORMED),
        ("--- a/m.py\n", R.DIFF_MALFORMED),
        ("--- a/m.py\n+++ b/m.py\n", R.DIFF_MALFORMED),  # no hunks
        ("--- a/m.py\n+++ b/m.py\n@@ bad @@\n", R.DIFF_MALFORMED),
        ("--- a/m.py\n+++ b/m.py\n@@ -1,3 +1,3 @@\n def add(a, b):\n", R.DIFF_MALFORMED),  # short
        ("--- a/m.py\n+++ b/m.py\n@@ -1 +1 @@\n x\n y\n", R.DIFF_MALFORMED),  # too many lines
        (
            "--- a/m.py\n+++ b/m.py\n@@ -1,2 +1,2 @@\n def add(a, b):\n\n",
            R.DIFF_MALFORMED,
        ),  # blank w/o space
        ("--- a/m.py\n+++ b/m.py\n@@ -1 +1 @@\n def add(a, b):\n", R.DIFF_MALFORMED),  # no changes
        ("--- /dev/null\n+++ b/new.py\n@@ -0,0 +1 @@\n+x\n", R.UNSUPPORTED_OPERATION),
        ("--- a/m.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n", R.UNSUPPORTED_OPERATION),
        ("--- a/old.py\n+++ b/new.py\n@@ -1 +1 @@\n-x\n+y\n", R.UNSUPPORTED_OPERATION),
        ("diff --git a/m.py b/m.py\nold mode 100644\nnew mode 100755\n", R.UNSUPPORTED_OPERATION),
        ("diff --git a/a b/b\nrename from a\nrename to b\n", R.UNSUPPORTED_OPERATION),
        ("diff --git a/m.py b/m.py\ndeleted file mode 100644\n", R.UNSUPPORTED_OPERATION),
        ("diff --git a/x.png b/x.png\nGIT binary patch\nliteral 5\n", R.BINARY_FILE),
        ("Binary files a/x.png and b/x.png differ\n", R.BINARY_FILE),
        ("diff --git a/other.py b/other.py\n" + DIFF, R.DIFF_HEADER_MISMATCH),
        ('--- "a/m.py"\n+++ "b/m.py"\n@@ -1 +1 @@\n-x\n+y\n', R.DIFF_MALFORMED),
    ],
)
def test_malformed_and_unsupported_diffs(diff: str, code: PatchRejectionCode) -> None:
    assert _code(lambda: parse_unified_diff(diff)) is code


@pytest.mark.parametrize(
    "diff",
    [
        # context does not match
        "--- a/m.py\n+++ b/m.py\n@@ -1,2 +1,2 @@\n"
        " def add(x, y):\n-    return a + c\n+    return a + b\n",
        # right lines, wrong position (offset by one): no offset search
        "--- a/m.py\n+++ b/m.py\n@@ -2,2 +2,2 @@\n"
        " def add(a, b):\n-    return a + c\n+    return a + b\n",
        # indentation differs
        "--- a/m.py\n+++ b/m.py\n@@ -2 +2 @@\n-  return a + c\n+  return a + b\n",
        # beyond end of file
        "--- a/m.py\n+++ b/m.py\n@@ -40 +40 @@\n-x\n+y\n",
    ],
)
def test_context_mismatches_rejected_without_fuzz(diff: str) -> None:
    [patch] = parse_unified_diff(diff)
    code = _code(lambda: apply_file_patch(CALC, patch))
    assert code in (R.DIFF_CONTEXT_MISMATCH, R.DIFF_MALFORMED)


def test_inconsistent_new_start_rejected() -> None:
    diff = "--- a/m.py\n+++ b/m.py\n@@ -2 +5 @@\n-    return a + c\n+    return a + b\n"
    [patch] = parse_unified_diff(diff)
    assert _code(lambda: apply_file_patch(CALC, patch)) is R.DIFF_MALFORMED


def test_overlapping_hunks_rejected() -> None:
    diff = (
        "--- a/m.py\n+++ b/m.py\n"
        "@@ -1,2 +1,2 @@\n def add(a, b):\n-    return a + c\n+    return a + b\n"
        "@@ -2 +2 @@\n-    return a + c\n+    return a\n"
    )
    [patch] = parse_unified_diff(diff)
    assert _code(lambda: apply_file_patch(CALC, patch)) is R.DIFF_MALFORMED


def test_no_newline_at_end_markers() -> None:
    original = "x = 1\ny = 2"
    diff = "--- a/m.py\n+++ b/m.py\n@@ -2 +2 @@\n-y = 2\n\\ No newline at end of file\n+y = 3\n"
    [patch] = parse_unified_diff(diff)
    assert apply_file_patch(original, patch) == "x = 1\ny = 3\n"
    wrong = "--- a/m.py\n+++ b/m.py\n@@ -1 +1 @@\n-x = 1\n\\ No newline at end of file\n+x = 2\n"
    assert (
        _code(lambda: apply_file_patch(original, parse_unified_diff(wrong)[0]))
        is R.DIFF_CONTEXT_MISMATCH
    )


def test_diff_change_must_match_declared_path() -> None:
    assert (
        _code(lambda: build_diff_edits([("other.py", DIFF)], {"other.py": CALC}))
        is R.DIFF_HEADER_MISMATCH
    )
    two_files = DIFF + DIFF.replace("m.py", "n.py")
    assert (
        _code(lambda: build_diff_edits([("m.py", two_files)], {"m.py": CALC}))
        is R.DIFF_HEADER_MISMATCH
    )
    assert _code(lambda: build_diff_edits([("m.py", DIFF)], {})) is R.FILE_NOT_IN_CONTEXT


def test_crlf_file_with_lf_diff() -> None:
    crlf = CALC.replace("\n", "\r\n")
    [patch] = parse_unified_diff(DIFF)
    assert apply_file_patch(crlf, patch) == crlf.replace("a + c", "a + b")


# ------------------------------------------------------------------ canonical diff / equivalence
def test_both_formats_produce_identical_canonical_patch() -> None:
    bases = {"m.py": CALC}
    via_blocks = build_edits(_blocks(("m.py", "return a + c", "return a + b")), bases)
    via_diff = build_edits(
        UnifiedDiffOutput(
            patch_format="unified_diff",
            target_files=["m.py"],
            changes=[DiffChange(path="m.py", diff=DIFF)],
            rationale="fix",
            related_error_category=ErrorType.NAME_ERROR,
        ),
        bases,
    )
    assert via_blocks == via_diff
    first, second = render_unified_diff(via_blocks), render_unified_diff(via_diff)
    assert first == second
    assert diff_stats(first, 1).patch_sha256 == diff_stats(second, 1).patch_sha256


def test_canonical_diff_roundtrips_and_counts() -> None:
    edit = FileEdit(path="m.py", original=CALC, new=FIXED)
    diff = render_file_diff(edit)
    assert diff.startswith("--- a/m.py\n+++ b/m.py\n")
    assert apply_file_patch(CALC, parse_unified_diff(diff)[0]) == FIXED
    stats = diff_stats(diff, 1)
    assert (stats.lines_added, stats.lines_removed, stats.changed_lines) == (2, 2, 4)
    assert stats.patch_bytes == len(diff.encode())


def test_canonical_diff_marks_missing_final_newline() -> None:
    diff = render_file_diff(FileEdit(path="m.py", original="a\nb", new="a\nc"))
    assert "\\ No newline at end of file" in diff
    assert apply_file_patch("a\nb", parse_unified_diff(diff)[0]) == "a\nc"


def test_canonical_diff_sorted_by_path() -> None:
    diff = render_unified_diff([FileEdit("b.py", "x\n", "y\n"), FileEdit("a.py", "x\n", "z\n")])
    assert diff.index("a/a.py") < diff.index("a/b.py")
