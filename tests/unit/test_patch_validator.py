from __future__ import annotations

import pytest

from app.domain.enums import ErrorType
from app.services.patching.canonical import diff_stats, render_unified_diff
from app.services.patching.models import (
    BlockChange,
    BlockReplacementOutput,
    DiffChange,
    FileEdit,
    PatchRejected,
    PatchRejectionCode,
    UnifiedDiffOutput,
)
from app.services.patching.validator import PatchPolicy, PatchValidator, is_test_path

R = PatchRejectionCode


def _validator(**policy: object) -> PatchValidator:
    return PatchValidator(PatchPolicy(**policy))  # type: ignore[arg-type]


def _code(fn: object) -> PatchRejectionCode:
    with pytest.raises(PatchRejected) as excinfo:
        fn()  # type: ignore[operator]
    return excinfo.value.code


@pytest.mark.parametrize(
    ("path", "code"),
    [
        ("../outside.py", R.PATH_UNSAFE),
        ("src/../../x.py", R.PATH_UNSAFE),
        ("/etc/passwd", R.PATH_UNSAFE),
        ("C:/Windows/x.py", R.PATH_UNSAFE),
        ("src\\calc.py", R.PATH_UNSAFE),
        ("src//calc.py", R.PATH_UNSAFE),
        ("", R.PATH_UNSAFE),
        (".git/config", R.GIT_METADATA),
        ("sub/.git/hooks/pre-commit", R.GIT_METADATA),
        (".gitattributes", R.GIT_METADATA),
        (".gitmodules", R.GIT_METADATA),
        (".github/workflows/ci.yml", R.WORKFLOW_FILE),
        (".GitHub/Workflows/ci.yml", R.WORKFLOW_FILE),
        (".github/actions/setup/action.yml", R.WORKFLOW_FILE),
        (".env", R.SENSITIVE_FILE),
        ("config/.env.production", R.SENSITIVE_FILE),
        ("keys/deploy.pem", R.SENSITIVE_FILE),
        ("id_rsa", R.SENSITIVE_FILE),
        ("credentials.json", R.SENSITIVE_FILE),
        ("tests/test_calc.py", R.TEST_FILE_FORBIDDEN),
        ("src/test_utils.py", R.TEST_FILE_FORBIDDEN),
        ("pkg/conftest.py", R.TEST_FILE_FORBIDDEN),
        ("pkg/calc_test.py", R.TEST_FILE_FORBIDDEN),
    ],
)
def test_path_policy(path: str, code: PatchRejectionCode) -> None:
    assert _code(lambda: _validator().check_path(path)) is code


@pytest.mark.parametrize("path", ["src/calc.py", "app/main.py", "README.md", "requirements.txt"])
def test_allowed_paths(path: str) -> None:
    assert _validator().check_path(path) == path


def test_test_files_allowed_when_configured() -> None:
    assert (
        _validator(allow_test_modification=True).check_path("tests/test_calc.py")
        == "tests/test_calc.py"
    )


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("tests/test_a.py", True),
        ("test/helpers.py", True),
        ("a/testing/x.py", True),
        ("src/test_x.py", True),
        ("src/x_test.py", True),
        ("conftest.py", True),
        ("src/contest.py", False),
        ("src/testament.py", False),
        ("src/calc.py", False),
    ],
)
def test_is_test_path(path: str, expected: bool) -> None:
    assert is_test_path(path) is expected


def test_editable_filters_and_keeps_order() -> None:
    candidates = ["src/b.py", ".env", "tests/test_a.py", "src/a.py", "src/b.py", "../x.py"]
    assert _validator().editable(candidates) == ["src/b.py", "src/a.py"]


def _block_output(paths: list[str], targets: list[str] | None = None) -> BlockReplacementOutput:
    return BlockReplacementOutput(
        patch_format="block_replacement",
        target_files=targets if targets is not None else paths,
        changes=[BlockChange(path=p, old_block="x", new_block="y") for p in paths],
        rationale="r",
        related_error_category=ErrorType.NAME_ERROR,
    )


def test_declared_paths_ok() -> None:
    assert _validator().check_declared(_block_output(["a.py", "b.py"]), ["a.py", "b.py"]) == [
        "a.py",
        "b.py",
    ]


def test_change_outside_editable_set() -> None:
    assert (
        _code(lambda: _validator().check_declared(_block_output(["c.py"]), ["a.py"]))
        is R.FILE_NOT_IN_CONTEXT
    )


def test_target_files_must_match_changes() -> None:
    assert (
        _code(
            lambda: _validator().check_declared(
                _block_output(["a.py"], ["a.py", "b.py"]), ["a.py", "b.py"]
            )
        )
        is R.TARGET_MISMATCH
    )


def test_declared_sensitive_target_rejected_even_without_change() -> None:
    assert (
        _code(
            lambda: _validator().check_declared(_block_output(["a.py"], ["a.py", ".env"]), ["a.py"])
        )
        is R.SENSITIVE_FILE
    )


def test_file_count_limit() -> None:
    files = ["a.py", "b.py", "c.py"]
    assert (
        _code(lambda: _validator(max_files=2).check_declared(_block_output(files), files))
        is R.LIMIT_EXCEEDED
    )


def test_same_file_twice_in_diff_mode() -> None:
    output = UnifiedDiffOutput(
        patch_format="unified_diff",
        target_files=["a.py"],
        changes=[DiffChange(path="a.py", diff="x"), DiffChange(path="a.py", diff="y")],
        rationale="r",
        related_error_category=ErrorType.NAME_ERROR,
    )
    assert _code(lambda: _validator().check_declared(output, ["a.py"])) is R.DIFF_HEADER_MISMATCH


def _check_edits(edits: list[FileEdit], **policy: object) -> None:
    diff = render_unified_diff(edits)
    _validator(**policy).check_edits(edits, diff_stats(diff, len(edits)))


def test_edit_checks_pass() -> None:
    _check_edits([FileEdit("a.py", "x = 1\n", "x = 2\n")])


@pytest.mark.parametrize(
    ("edits", "code"),
    [
        ([], R.NO_OP_CHANGE),
        ([FileEdit("a.py", "x\n", "x\n")], R.NO_OP_CHANGE),
        ([FileEdit("a.py", "x\x00\n", "y\n")], R.BINARY_FILE),
        ([FileEdit("a.py", "x\n", "y\x00\n")], R.BINARY_FILE),
        ([FileEdit("a.py", "x\n", "")], R.UNSUPPORTED_OPERATION),
    ],
)
def test_edit_rejections(edits: list[FileEdit], code: PatchRejectionCode) -> None:
    assert _code(lambda: _check_edits(edits)) is code


def test_changed_lines_limit() -> None:
    big = FileEdit(
        "a.py", "".join(f"x{i}\n" for i in range(50)), "".join(f"y{i}\n" for i in range(50))
    )
    assert _code(lambda: _check_edits([big], max_changed_lines=99)) is R.LIMIT_EXCEEDED
    _check_edits([big], max_changed_lines=100)


def test_patch_bytes_limit() -> None:
    edit = FileEdit("a.py", "x\n", "y" * 2000 + "\n")
    assert _code(lambda: _check_edits([edit], max_patch_bytes=1000)) is R.LIMIT_EXCEEDED
