"""Apply policy safe-v2 (FAZ 8C-1C): exact first, unique deterministic normalisations only,
location and syntax checks; exact-v1 unchanged."""

from __future__ import annotations

import pytest

from app.domain.enums import ErrorType
from app.services.patching.builder import build_edits
from app.services.patching.models import (
    BlockChange,
    BlockReplacementOutput,
    DiffChange,
    PatchRejected,
    PatchRejectionCode,
    UnifiedDiffOutput,
)
from app.services.patching.safe_apply import build_block_edits_safe

R = PatchRejectionCode
BASE = (
    "def add(a, b):\n"
    "    total = a + c\n"
    "    return total\n"
    "\n"
    "\n"
    "class K:\n"
    "    def m(self):\n"
    "        value = 1\n"
    "        return value\n"
)


def _out(*changes: tuple[str, str], path: str = "src/calc.py") -> BlockReplacementOutput:
    return BlockReplacementOutput(
        patch_format="block_replacement",
        target_files=[path],
        rationale="r",
        related_error_category=ErrorType.NAME_ERROR,
        changes=[BlockChange(path=path, old_block=o, new_block=n) for o, n in changes],
    )


def _safe(*changes: tuple[str, str], base: str = BASE, ranges=None):  # type: ignore[no-untyped-def]
    return build_block_edits_safe(_out(*changes), {"src/calc.py": base}, shown_ranges=ranges)


def _code(exc: pytest.ExceptionInfo[PatchRejected]) -> PatchRejectionCode:
    return exc.value.code


def test_exact_match_is_applied_and_recorded() -> None:
    [edit] = _safe(("    total = a + c\n", "    total = a + b\n"))
    assert "a + b" in edit.new
    assert edit.matches == ({"change": 1, "start_line": 2, "end_line": 2, "match": "exact"},)


def test_trailing_whitespace_difference_matches_only_when_unique() -> None:
    [edit] = _safe(
        ("    total = a + c   \n    return total  ", "    total = a + b\n    return total")
    )
    assert edit.matches[0]["match"] == "trailing_whitespace"
    assert edit.new.count("a + b") == 1
    duplicated = BASE + "    total = a + c\n    return total\n"
    with pytest.raises(PatchRejected) as exc:
        _safe(("    total = a + c \n    return total", "x = 1"), base=duplicated)
    assert _code(exc) is R.BLOCK_AMBIGUOUS


def test_uniform_indentation_shift_is_reindented() -> None:
    [edit] = _safe(("value = 1\nreturn value", "value = 2\nreturn value"))
    assert edit.matches[0]["match"] == "indentation"
    assert "        value = 2\n        return value\n" in edit.new


def test_relative_indentation_must_match() -> None:
    with pytest.raises(PatchRejected) as exc:
        _safe(("value = 1\n    return value", "value = 2\n    return value"))
    assert _code(exc) is R.BLOCK_NOT_FOUND


def test_exact_ambiguity_is_never_resolved() -> None:
    base = "x = 1\nx = 1\n"
    with pytest.raises(PatchRejected) as exc:
        _safe(("x = 1\n", "x = 2\n"), base=base)
    assert _code(exc) is R.BLOCK_AMBIGUOUS


def test_block_not_in_source_is_rejected() -> None:
    with pytest.raises(PatchRejected) as exc:
        _safe((">       assert omd != {'a': 999}", "assert False"))
    assert _code(exc) is R.BLOCK_NOT_FOUND


def test_match_outside_the_shown_lines_is_rejected() -> None:
    with pytest.raises(PatchRejected) as exc:
        _safe(("        value = 1\n", "        value = 2\n"), ranges={"src/calc.py": [(1, 3)]})
    assert _code(exc) is R.BLOCK_OUTSIDE_SHOWN_CONTEXT
    [edit] = _safe(("    total = a + c\n", "    total = a + b\n"), ranges={"src/calc.py": [(1, 3)]})
    assert edit.matches[0]["start_line"] == 2


def test_whitespace_only_change_is_a_no_op() -> None:
    with pytest.raises(PatchRejected) as exc:
        _safe(("    total = a + c\n", "    total = a + c   \n"))
    assert _code(exc) is R.NO_OP_CHANGE
    with pytest.raises(PatchRejected) as same:
        _safe(("    total = a + c\n", "    total = a + c\n"))
    assert _code(same) is R.NO_OP_CHANGE


def test_patch_that_breaks_the_syntax_is_rejected_before_any_test_run() -> None:
    with pytest.raises(PatchRejected) as exc:
        _safe(("    return total\n", "    return (total\n"))
    assert _code(exc) is R.SYNTAX_ERROR_AFTER_PATCH
    assert "line" in exc.value.detail


def test_already_broken_file_is_not_blocked_by_the_syntax_check() -> None:
    broken = "def f(:\n    return 1\n"
    [edit] = _safe(("def f(:\n", "def f():\n"), base=broken)
    assert edit.new.startswith("def f():")


def test_overlap_and_unknown_file_are_rejected() -> None:
    with pytest.raises(PatchRejected) as exc:
        _safe(("    total = a + c\n    return total\n", "x\n"), ("    return total\n", "y\n"))
    assert _code(exc) is R.OVERLAPPING_CHANGES
    with pytest.raises(PatchRejected) as other:
        build_block_edits_safe(_out(("a", "b"), path="src/other.py"), {"src/calc.py": BASE})
    assert _code(other) is R.FILE_NOT_IN_CONTEXT


def test_crlf_files_keep_their_line_endings() -> None:
    base = BASE.replace("\n", "\r\n")
    [edit] = _safe(("    total = a + c  \n", "    total = a + b\n"), base=base)
    assert "    total = a + b\r\n" in edit.new
    assert "\n" not in edit.new.replace("\r\n", "")


def test_tab_indented_blocks_get_no_indentation_tolerance() -> None:
    base = "def f():\n\tvalue = 1\n\treturn value\n"
    with pytest.raises(PatchRejected) as exc:
        _safe(("    value = 1\n    return value", "x"), base=base)
    assert _code(exc) is R.BLOCK_NOT_FOUND


def test_dispatch_keeps_exact_v1_and_checks_diff_syntax_under_safe_v2() -> None:
    whitespace = _out(("    total = a + c   \n", "    total = a + b\n"))
    with pytest.raises(PatchRejected) as exc:
        build_edits(whitespace, {"src/calc.py": BASE})  # exact-v1: no tolerance
    assert _code(exc) is R.BLOCK_NOT_FOUND
    [edit] = build_edits(whitespace, {"src/calc.py": BASE}, policy="safe-v2")
    assert edit.matches[0]["match"] == "trailing_whitespace"
    diff = UnifiedDiffOutput(
        patch_format="unified_diff",
        target_files=["src/calc.py"],
        rationale="r",
        related_error_category=ErrorType.NAME_ERROR,
        changes=[
            DiffChange(
                path="src/calc.py",
                diff=(
                    "--- a/src/calc.py\n+++ b/src/calc.py\n@@ -3,1 +3,1 @@\n"
                    "-    return total\n+    return (total\n"
                ),
            )
        ],
    )
    assert build_edits(diff, {"src/calc.py": BASE})  # exact-v1: applied as before
    with pytest.raises(PatchRejected) as syntax:
        build_edits(diff, {"src/calc.py": BASE}, policy="safe-v2")
    assert _code(syntax) is R.SYNTAX_ERROR_AFTER_PATCH
    with pytest.raises(ValueError, match="unknown apply policy"):
        build_edits(whitespace, {"src/calc.py": BASE}, policy="fuzzy")
