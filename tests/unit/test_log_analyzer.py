from __future__ import annotations

from pathlib import Path

import pytest

from app.domain.analysis import Classification
from app.domain.ci import JobLog, WorkflowLogs
from app.domain.enums import ErrorType
from app.services.log_analyzer import LogAnalyzer, category_for, clean_log, to_repo_relative
from tests.helpers import TOKEN

FIXTURES = Path(__file__).parent.parent / "fixtures" / "logs"
E = ErrorType


def _logs(*contents: str, failed: bool = True) -> WorkflowLogs:
    return WorkflowLogs(
        workflow_run_id=1,
        jobs=[JobLog(name=f"job{i}", content=c, failed=failed) for i, c in enumerate(contents)],
        archive_bytes=1,
        uncompressed_bytes=1,
        matched_failed_jobs=failed,
    )


def _classify(text: str) -> Classification:
    return LogAnalyzer().classify(_logs(text))


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


# ------------------------------------------------------------------ positive examples
@pytest.mark.parametrize(
    ("fixture", "category", "file", "line", "symbol"),
    [
        ("syntax_error_collection.log", E.SYNTAX_ERROR, "src/calc.py", 3, None),
        ("module_not_found.log", E.MODULE_NOT_FOUND, "src/app/utils.py", 2, "requessts"),
        ("import_error_plain.log", E.IMPORT_ERROR, "app/main.py", 1, "format_name"),
        ("attribute_error.log", E.ATTRIBUTE_ERROR, "scripts/build.py", 7, "versoin"),
        ("name_error_pytest.log", E.NAME_ERROR, "src/calc.py", 2, "c"),
        ("assertion_pytest.log", E.PYTEST_ASSERTION_FAILURE, "tests/test_calc.py", 9, None),
        ("dependency_conflict.log", E.DEPENDENCY_CONFLICT, "requirements.txt", None, None),
    ],
)
def test_fixture_classification(
    fixture: str, category: ErrorType, file: str, line: int | None, symbol: str | None
) -> None:
    result = LogAnalyzer().classify(_logs(_fixture(fixture)))
    assert result.category is category
    assert not result.ambiguous
    assert result.primary is not None
    assert result.primary.file == file
    assert result.primary.line == line
    assert result.primary.symbol == symbol
    assert result.primary.evidence  # verbatim lines kept as evidence
    assert result.log_excerpt.startswith("## Primary error evidence")


def test_syntax_error_evidence_contains_caret_and_message() -> None:
    result = LogAnalyzer().classify(_logs(_fixture("syntax_error_collection.log")))
    evidence = "\n".join(result.primary.evidence)  # type: ignore[union-attr]
    assert "def add(a, b)" in evidence
    assert "SyntaxError: expected ':'" in evidence


def test_import_error_keeps_module_frame() -> None:
    result = LogAnalyzer().classify(_logs(_fixture("import_error_plain.log")))
    paths = [f.repo_path for f in result.primary.frames]  # type: ignore[union-attr]
    assert "app/helpers.py" in paths  # module named in the message
    assert None in paths  # <frozen runpy> frame stays external


def test_plain_module_not_found_traceback() -> None:
    log = (
        "Traceback (most recent call last):\n"
        '  File "/home/runner/work/r/r/main.py", line 2, in <module>\n'
        "    import yaml\n"
        "ModuleNotFoundError: No module named 'yaml'\n"
    )
    result = _classify(log)
    assert result.category is E.MODULE_NOT_FOUND
    assert result.primary.symbol == "yaml"  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("line", "category"),
    [
        ("IndentationError: unexpected indent", E.SYNTAX_ERROR),
        ("TabError: inconsistent use of tabs", E.SYNTAX_ERROR),
        ("UnboundLocalError: local variable 'x' referenced before assignment", E.NAME_ERROR),
        ("NameError: name 'foo' is not defined", E.NAME_ERROR),
        ("AttributeError: 'Foo' object has no attribute 'bar'", E.ATTRIBUTE_ERROR),
    ],
)
def test_exception_variants(line: str, category: ErrorType) -> None:
    log = f'Traceback (most recent call last):\n  File "pkg/mod.py", line 4, in f\n    x\n{line}\n'
    result = _classify(log)
    assert result.category is category
    assert result.primary.file == "pkg/mod.py"  # type: ignore[union-attr]


@pytest.mark.parametrize(
    "line",
    [
        "ERROR: Could not find a version that satisfies the requirement nosuchpkg==9.9",
        "ERROR: No matching distribution found for nosuchpkg==9.9",
        "flask 3.0.0 requires werkzeug>=3.0.0, but you have werkzeug 2.0.0 which is incompatible.",
        "SolverProblemError: Because demo depends on x (1.0) which doesn't match any versions",
    ],
)
def test_dependency_variants(line: str) -> None:
    result = _classify(f"Collecting stuff\n{line}\n")
    assert result.category is E.DEPENDENCY_CONFLICT


def test_dependency_requirement_extracted() -> None:
    result = _classify("ERROR: No matching distribution found for nosuchpkg==9.9\n")
    assert result.primary.symbol == "nosuchpkg==9.9"  # type: ignore[union-attr]


def test_pytest_summary_only_output() -> None:
    log = (
        "============================= test session starts ==============================\n"
        "collected 3 items\n"
        "FAILED tests/test_a.py::test_x - AssertionError: values differ\n"
        "FAILED tests/test_b.py::test_y - assert 1 == 2\n"
    )
    result = _classify(log)
    assert result.category is E.PYTEST_ASSERTION_FAILURE
    assert {f.file for f in result.findings} == {"tests/test_a.py", "tests/test_b.py"}


# ------------------------------------------------------------------ negative examples
@pytest.mark.parametrize(
    "log",
    [
        "",
        "All good\nRan 10 tests\n",
        "ERROR: something failed\nProcess completed with exit code 1.",
        "Error: Process completed with exit code 137.",  # OOM kill: not a code error
        "RuntimeWarning: coroutine was never awaited",
        "The ImportError while importing test module docs mention",
    ],
)
def test_logs_without_recognizable_errors(log: str) -> None:
    result = _classify(log)
    assert result.category is E.UNKNOWN
    assert result.findings == []
    assert "no recognizable error" in result.reason


def test_plain_assertion_outside_pytest_is_unknown() -> None:
    log = 'Traceback (most recent call last):\n  File "run.py", line 3\nAssertionError: bad state\n'
    result = _classify(log)
    assert result.category is E.UNKNOWN
    assert result.findings[0].exception_type == "AssertionError"


@pytest.mark.parametrize(
    "exc",
    ["TypeError: unsupported operand", "ValueError: bad", "KeyError: 'x'", "ZeroDivisionError: x"],
)
def test_unsupported_exception_types_are_unknown(exc: str) -> None:
    log = f'Traceback (most recent call last):\n  File "a.py", line 1, in f\n{exc}\n'
    result = _classify(log)
    assert result.category is E.UNKNOWN
    assert result.primary is not None
    assert result.reason == "only unsupported exception types were found"


def test_negative_category_mapping() -> None:
    assert category_for("SyntaxWarning", pytest_context=True) is E.UNKNOWN
    assert category_for("AssertionError", pytest_context=False) is E.UNKNOWN
    assert category_for("mypkg.errors.ImportError", pytest_context=False) is E.IMPORT_ERROR


# ------------------------------------------------------------------ multiple errors / priority
def test_root_cause_prioritised_over_downstream_failures() -> None:
    log = (
        _fixture("assertion_pytest.log")
        + "\n"
        + 'Traceback (most recent call last):\n  File "src/x.py", line 1\n'
        + "    def f(\n          ^\nSyntaxError: '(' was never closed\n"
    )
    result = _classify(log)
    assert result.category is E.SYNTAX_ERROR
    assert len(result.findings) == 2
    assert result.findings[1].category is E.PYTEST_ASSERTION_FAILURE
    assert "1 other finding" in result.reason


def test_dependency_conflict_outranks_everything() -> None:
    result = LogAnalyzer().classify(
        _logs(_fixture("name_error_pytest.log"), _fixture("dependency_conflict.log"))
    )
    assert result.category is E.DEPENDENCY_CONFLICT
    assert {f.category for f in result.findings} == {E.DEPENDENCY_CONFLICT, E.NAME_ERROR}


def test_equal_priority_different_categories_is_ambiguous() -> None:
    log = (
        'Traceback (most recent call last):\n  File "a.py", line 1, in f\n'
        "NameError: name 'x' is not defined\n"
        'Traceback (most recent call last):\n  File "b.py", line 2, in g\n'
        "AttributeError: 'C' object has no attribute 'y'\n"
    )
    result = _classify(log)
    assert result.category is E.UNKNOWN
    assert result.ambiguous
    assert len(result.findings) == 2
    assert "ambiguous" in result.reason


def test_same_error_repeated_is_deduplicated_with_count() -> None:
    block = (
        "Traceback (most recent call last):\n"
        '  File "a.py", line 1, in f\n'
        "NameError: name 'x' is not defined\n"
    )
    result = _classify(block * 3)
    assert len(result.findings) == 1
    assert result.findings[0].occurrences == 3


def test_chained_exceptions_keep_both() -> None:
    log = (
        'Traceback (most recent call last):\n  File "a.py", line 1, in f\n'
        "KeyError: 'k'\n\nDuring handling of the above exception, another exception occurred:\n\n"
        'Traceback (most recent call last):\n  File "a.py", line 3, in f\n'
        "NameError: name 'fallback' is not defined\n"
    )
    result = _classify(log)
    assert result.category is E.NAME_ERROR
    assert len(result.findings) == 2


def test_findings_across_multiple_failed_jobs() -> None:
    result = LogAnalyzer().classify(
        _logs(_fixture("module_not_found.log"), _fixture("module_not_found.log"))
    )
    assert result.category is E.MODULE_NOT_FOUND
    assert len(result.findings) == 1
    assert result.findings[0].occurrences == 2


def test_only_failed_jobs_are_analysed_when_matched() -> None:
    logs = WorkflowLogs(
        workflow_run_id=1,
        jobs=[
            JobLog(name="lint", content=_fixture("syntax_error_collection.log"), failed=False),
            JobLog(name="test", content=_fixture("name_error_pytest.log"), failed=True),
        ],
        archive_bytes=1,
        uncompressed_bytes=1,
        matched_failed_jobs=True,
    )
    assert LogAnalyzer().classify(logs).category is E.NAME_ERROR


def test_unmatched_archive_analyses_all_jobs() -> None:
    result = LogAnalyzer().classify(_logs(_fixture("name_error_pytest.log"), failed=False))
    assert result.category is E.NAME_ERROR


def test_job_without_content_uses_steps() -> None:
    from app.domain.ci import StepLog

    logs = WorkflowLogs(
        workflow_run_id=1,
        jobs=[
            JobLog(
                name="t",
                content="",
                steps=[StepLog(number=1, name="run", content=_fixture("attribute_error.log"))],
                failed=True,
            )
        ],
        archive_bytes=1,
        uncompressed_bytes=1,
        matched_failed_jobs=True,
    )
    assert LogAnalyzer().classify(logs).category is E.ATTRIBUTE_ERROR


# ------------------------------------------------------------------ noisy / truncated logs
def test_noise_ansi_timestamps_and_repeats() -> None:
    noise = "2026-01-01T00:00:00.123Z \x1b[32mDownloading...\x1b[0m\n" * 500
    log = (
        noise + "2026-01-01T00:00:01.000Z \x1b[31m" + _fixture("name_error_pytest.log") + "\x1b[0m"
    )
    result = _classify(log)
    assert result.category is E.NAME_ERROR
    cleaned = clean_log(noise)
    assert cleaned == ["Downloading...", "... (previous line repeated 499 more times)"]


def test_truncated_traceback_without_exception_line() -> None:
    log = 'Traceback (most recent call last):\n  File "a.py", line 1, in f\n    x = (\n'
    result = _classify(log)
    assert result.category is E.UNKNOWN


def test_truncated_log_still_classifies_last_complete_error() -> None:
    text = _fixture("module_not_found.log")
    cut = text[: text.index("=========================== short test summary")]
    assert _classify(cut).category is E.MODULE_NOT_FOUND


def test_github_workflow_command_markers_removed() -> None:
    lines = clean_log("##[group]Run tests\n##[error]Process completed\n##[endgroup]")
    assert lines == ["Run tests", "Process completed", ""]


def test_secrets_redacted_in_evidence_and_excerpt() -> None:
    log = (
        f"export GITHUB_TOKEN={TOKEN}\n"
        "Traceback (most recent call last):\n"
        '  File "a.py", line 1, in f\n'
        f"    call('{TOKEN}')\n"
        f"NameError: name 'x' is not defined {TOKEN}\n"
    )
    result = _classify(log)
    dumped = result.model_dump_json()
    assert TOKEN not in dumped


def test_excerpt_is_bounded() -> None:
    long_msg = "x" * 5000
    log = (
        f'Traceback (most recent call last):\n  File "a.py", line 1, in f\nNameError: {long_msg}\n'
    )
    result = LogAnalyzer(excerpt_max_chars=600).classify(_logs(log))
    assert len(result.log_excerpt) <= 600 + len("\n... [log excerpt truncated]")
    assert result.log_excerpt.endswith("[log excerpt truncated]")


# ------------------------------------------------------------------ path mapping
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("/home/runner/work/demo/demo/src/calc.py", "src/calc.py"),
        ("/Users/runner/work/demo/demo/a.py", "a.py"),
        ("D:\\a\\demo\\demo\\src\\calc.py", "src/calc.py"),
        ("/__w/demo/demo/pkg/m.py", "pkg/m.py"),
        ("/github/workspace/m.py", "m.py"),
        ("tests/test_x.py", "tests/test_x.py"),
        ("./tests/test_x.py", "tests/test_x.py"),
        ("/opt/hostedtoolcache/Python/3.13/lib/python3.13/site-packages/x.py", None),
        ("/usr/lib/python3.13/json/__init__.py", None),
        (".venv/lib/x.py", None),
        ("<frozen runpy>", None),
        ("<string>", None),
        ("/etc/passwd", None),
        ("/home/runner/work/demo/demo/../../../etc/passwd", None),
        ("../outside.py", None),
        ("", None),
    ],
)
def test_to_repo_relative(raw: str, expected: str | None) -> None:
    assert to_repo_relative(raw) == expected
