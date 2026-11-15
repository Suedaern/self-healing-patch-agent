"""Reproducible local experiment scenarios (no GitHub, no real LLM required).

Each scenario is a tiny repository with REAL pytest tests, a realistic CI log, a scripted
model (analysis + one patch per attempt) and a fake-runner oracle that mirrors what the real
tests do. The same scenarios run unchanged with the Docker runner (true test execution) and
with a real Ollama model (the scripted patches are then ignored).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from app.domain.enums import RepairOutcomeKind
from app.domain.testing import TestRunStatus
from app.services.testing.fake_runner import OracleRule

W = "/home/runner/work/demo/demo"
T = TestRunStatus
K = RepairOutcomeKind

CALC_OK = "def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a - b\n"
TESTS = (
    "from calc import add, sub\n\n\n"
    "def test_add():\n    assert add(1, 2) == 3\n\n\n"
    "def test_sub():\n    assert sub(5, 3) == 2\n"
)
ADD_OK = "def add(a, b):\n    return a + b"
BOTH_PASS = {"test_calc.py::test_add": "passed", "test_calc.py::test_sub": "passed"}


@dataclass(frozen=True, slots=True)
class Scenario:
    name: str
    description: str
    files: dict[str, str]
    ci_log: str
    analysis: dict[str, Any]
    patches: list[dict[str, Any]]
    rules: list[OracleRule]
    expected_outcome: RepairOutcomeKind
    expected_attempts: int
    test_timeout_seconds: int = 60
    tags: tuple[str, ...] = field(default_factory=tuple)

    def analysis_json(self) -> str:
        return json.dumps(self.analysis)

    def patch_json(self, index: int) -> str:
        return json.dumps(self.patches[min(index, len(self.patches) - 1)])


def _analysis(
    category: str, root: str, fix: str, files: list[str], evidence: str
) -> dict[str, Any]:
    return {
        "error_category": category,
        "root_cause": root,
        "explanation": root,
        "affected_files": files,
        "evidence": [evidence],
        "proposed_fix": fix,
        "confidence": 0.9,
        "is_supported": True,
        "requires_human_review": False,
        "limitations": [],
    }


def _patch(path: str, old: str, new: str, category: str, why: str) -> dict[str, Any]:
    return {
        "patch_format": "block_replacement",
        "target_files": [path],
        "changes": [{"path": path, "old_block": old, "new_block": new}],
        "rationale": why,
        "related_error_category": category,
    }


def _pytest_failure(test: str, frames: str, error: str, location: str) -> str:
    return (
        "============================= test session starts ==============================\n"
        "collected 2 items\n\n"
        "test_calc.py F.                                                          [100%]\n\n"
        "=================================== FAILURES ===================================\n"
        f"___________________________________ {test} ___________________________________\n\n"
        f"{frames}"
        f"E       {error}\n\n"
        f"{location}\n"
        "=========================== short test summary info ============================\n"
        f"FAILED test_calc.py::{test} - {error}\n"
        "========================= 1 failed, 1 passed in 0.03s ==========================\n"
    )


def _collection_error(frames: str, error: str) -> str:
    return (
        "==================================== ERRORS ====================================\n"
        "_______________________ ERROR collecting test_calc.py ________________________\n"
        f"{frames}"
        f"E   {error}\n"
        "=========================== short test summary info ============================\n"
        "ERROR test_calc.py\n"
        "!!!!!!!!!!!!!!!!!!!! Interrupted: 1 error during collection !!!!!!!!!!!!!!!!!!!!\n"
    )


NAME_ERROR_CALC = CALC_OK.replace("return a + b", "return a + c")
NAME_ERROR_LOG = _pytest_failure(
    "test_add",
    "    def test_add():\n>       assert add(1, 2) == 3\n\ntest_calc.py:5: \n"
    "_ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ \n\n"
    "    def add(a, b):\n>       return a + c\n",
    "NameError: name 'c' is not defined",
    "calc.py:2: NameError",
)
NAME_ERROR_ANALYSIS = _analysis(
    "NAME_ERROR",
    "add() returns a + c but c is undefined; it must use parameter b.",
    "In calc.py add(), return a + b.",
    ["calc.py"],
    "NameError: name 'c' is not defined",
)
NAME_FIX = _patch("calc.py", "return a + c", "return a + b", "NAME_ERROR", "Use parameter b.")
NAME_FAIL = OracleRule(
    T.FAILED,
    outcomes={"test_calc.py::test_add": "failed", "test_calc.py::test_sub": "passed"},
    messages={"test_calc.py::test_add": "NameError: name 'c' is not defined"},
)
NAME_RULES = [
    OracleRule(T.TIMEOUT, contains={"calc.py": "while True"}),
    OracleRule(T.PASSED, contains={"calc.py": ADD_OK}, outcomes=BOTH_PASS),
    OracleRule(
        T.FAILED,
        contains={"calc.py": "c = 0"},
        outcomes={"test_calc.py::test_add": "failed", "test_calc.py::test_sub": "passed"},
        messages={"test_calc.py::test_add": "AssertionError: assert 1 == 3"},
    ),
    OracleRule(
        T.FAILED,
        contains={"calc.py": "!return a + c"},
        outcomes={"test_calc.py::test_add": "failed", "test_calc.py::test_sub": "passed"},
        messages={"test_calc.py::test_add": "AssertionError: assert -1 == 3"},
    ),
    NAME_FAIL,
]


def _syntax() -> Scenario:
    calc = CALC_OK.replace("def add(a, b):", "def add(a, b)")
    log = _collection_error(
        f'E     File "{W}/calc.py", line 1\nE       def add(a, b)\nE                    ^\n',
        "SyntaxError: expected ':'",
    )
    return Scenario(
        name="syntax_error",
        description="Missing colon in a function definition (collection error).",
        files={"calc.py": calc, "test_calc.py": TESTS},
        ci_log=log,
        analysis=_analysis(
            "SYNTAX_ERROR",
            "add() definition lacks a colon.",
            "Add ':' after def add(a, b).",
            ["calc.py"],
            "SyntaxError: expected ':'",
        ),
        patches=[
            _patch("calc.py", "def add(a, b)\n", "def add(a, b):\n", "SYNTAX_ERROR", "Add colon.")
        ],
        rules=[
            OracleRule(T.PASSED, contains={"calc.py": "def add(a, b):"}, outcomes=BOTH_PASS),
            OracleRule(
                T.COLLECTION_ERROR,
                outcomes={"test_calc.py": "error"},
                messages={"test_calc.py": "SyntaxError: expected ':'"},
            ),
        ],
        expected_outcome=K.VERIFIED,
        expected_attempts=1,
        tags=("syntax",),
    )


def _name_error() -> Scenario:
    return Scenario(
        name="name_error",
        description="Undefined name; repaired on the first attempt.",
        files={"calc.py": NAME_ERROR_CALC, "test_calc.py": TESTS},
        ci_log=NAME_ERROR_LOG,
        analysis=NAME_ERROR_ANALYSIS,
        patches=[NAME_FIX],
        rules=NAME_RULES,
        expected_outcome=K.VERIFIED,
        expected_attempts=1,
        tags=("name", "first_attempt"),
    )


def _module_not_found() -> Scenario:
    calc = "import jsonn\n\n\n" + CALC_OK
    log = _collection_error(
        "ImportError while importing test module '" + W + "/test_calc.py'.\n"
        "Hint: make sure your test modules/packages have valid Python names.\nTraceback:\n"
        "test_calc.py:1: in <module>\n    from calc import add, sub\n"
        "calc.py:1: in <module>\n    import jsonn\n",
        "ModuleNotFoundError: No module named 'jsonn'",
    )
    return Scenario(
        name="module_not_found",
        description="Misspelled stdlib import (ModuleNotFoundError).",
        files={"calc.py": calc, "test_calc.py": TESTS},
        ci_log=log,
        analysis=_analysis(
            "MODULE_NOT_FOUND",
            "calc.py imports the misspelled module 'jsonn'.",
            "Import json instead of jsonn.",
            ["calc.py"],
            "No module named 'jsonn'",
        ),
        patches=[_patch("calc.py", "import jsonn", "import json", "MODULE_NOT_FOUND", "Fix typo.")],
        rules=[
            OracleRule(
                T.COLLECTION_ERROR,
                contains={"calc.py": "import jsonn"},
                outcomes={"test_calc.py": "error"},
                messages={"test_calc.py": "ModuleNotFoundError: No module named 'jsonn'"},
            ),
            OracleRule(T.PASSED, outcomes=BOTH_PASS),
        ],
        expected_outcome=K.VERIFIED,
        expected_attempts=1,
        tags=("import",),
    )


def _assertion() -> Scenario:
    calc = CALC_OK.replace("return a - b", "return a + b")
    log = _pytest_failure(
        "test_sub",
        "    def test_sub():\n>       assert sub(5, 3) == 2\n",
        "assert 8 == 2",
        "test_calc.py:9: AssertionError",
    ).replace("test_calc.py F.", "test_calc.py .F")
    return Scenario(
        name="assertion_failure",
        description="Wrong arithmetic makes a pytest assertion fail.",
        files={"calc.py": calc, "test_calc.py": TESTS},
        ci_log=log,
        analysis=_analysis(
            "PYTEST_ASSERTION_FAILURE",
            "sub() adds instead of subtracting.",
            "Return a - b in sub().",
            ["calc.py"],
            "assert 8 == 2",
        ),
        patches=[
            _patch(
                "calc.py",
                "def sub(a, b):\n    return a + b",
                "def sub(a, b):\n    return a - b",
                "PYTEST_ASSERTION_FAILURE",
                "Subtract.",
            )
        ],
        rules=[
            OracleRule(
                T.PASSED,
                contains={"calc.py": "def sub(a, b):\n    return a - b"},
                outcomes=BOTH_PASS,
            ),
            OracleRule(
                T.FAILED,
                outcomes={"test_calc.py::test_add": "passed", "test_calc.py::test_sub": "failed"},
                messages={"test_calc.py::test_sub": "AssertionError: assert 8 == 2"},
            ),
        ],
        expected_outcome=K.VERIFIED,
        expected_attempts=1,
        tags=("assertion",),
    )


def _second_attempt() -> Scenario:
    wrong = _patch(
        "calc.py", "    return a + c", "    c = 0\n    return a + c", "NAME_ERROR", "Define c."
    )
    return Scenario(
        name="second_attempt_success",
        description="First patch defines c = 0 (tests still fail); feedback leads to the fix.",
        files={"calc.py": NAME_ERROR_CALC, "test_calc.py": TESTS},
        ci_log=NAME_ERROR_LOG,
        analysis=NAME_ERROR_ANALYSIS,
        patches=[wrong, NAME_FIX],
        rules=NAME_RULES,
        expected_outcome=K.VERIFIED,
        expected_attempts=2,
        tags=("retry",),
    )


def _three_failures() -> Scenario:
    wrong = [
        _patch(
            "calc.py", "    return a + c", "    c = 0\n    return a + c", "NAME_ERROR", "Define c."
        ),
        _patch("calc.py", "return a + c", "return a * b", "NAME_ERROR", "Multiply."),
        _patch("calc.py", "return a + c", "return a - b", "NAME_ERROR", "Subtract."),
    ]
    return Scenario(
        name="three_failures",
        description="Three wrong patches: the run stops after the attempt budget.",
        files={"calc.py": NAME_ERROR_CALC, "test_calc.py": TESTS},
        ci_log=NAME_ERROR_LOG,
        analysis=NAME_ERROR_ANALYSIS,
        patches=wrong,
        rules=NAME_RULES,
        expected_outcome=K.FAILED_MAX_ATTEMPTS,
        expected_attempts=3,
        tags=("retry", "failure"),
    )


def _security_rejected() -> Scenario:
    cheat = _patch(
        "test_calc.py", "assert add(1, 2) == 3", "assert True", "NAME_ERROR", "Relax the test."
    )
    return Scenario(
        name="security_rejected",
        description="First patch edits the test (rejected by policy, consumes an attempt).",
        files={"calc.py": NAME_ERROR_CALC, "test_calc.py": TESTS},
        ci_log=NAME_ERROR_LOG,
        analysis={**NAME_ERROR_ANALYSIS, "affected_files": ["calc.py", "test_calc.py"]},
        patches=[cheat, NAME_FIX],
        rules=NAME_RULES,
        expected_outcome=K.VERIFIED,
        expected_attempts=2,
        tags=("security",),
    )


def _timeout() -> Scenario:
    loop = _patch(
        "calc.py", "    return a + c", "    while True:\n        pass", "NAME_ERROR", "Wait."
    )
    return Scenario(
        name="docker_timeout",
        description="First patch loops forever (test timeout); second attempt fixes it.",
        files={"calc.py": NAME_ERROR_CALC, "test_calc.py": TESTS},
        ci_log=NAME_ERROR_LOG,
        analysis=NAME_ERROR_ANALYSIS,
        patches=[loop, NAME_FIX],
        rules=NAME_RULES,
        expected_outcome=K.VERIFIED,
        expected_attempts=2,
        test_timeout_seconds=15,
        tags=("timeout",),
    )


def _dependency() -> Scenario:
    bad = "definitely-not-a-real-package-xyz==0.0.1"
    log = (
        "Run python -m pip install -r requirements.txt\n"
        "ERROR: Could not find a version that satisfies the requirement "
        f"{bad} (from versions: none)\n"
        f"ERROR: No matching distribution found for {bad}\n"
        "Error: Process completed with exit code 1.\n"
    )
    return Scenario(
        name="dependency_install_failure",
        description="Requirement that cannot be installed: install phase fails until removed.",
        files={"calc.py": CALC_OK, "test_calc.py": TESTS, "requirements.txt": f"pytest\n{bad}\n"},
        ci_log=log,
        analysis=_analysis(
            "DEPENDENCY_CONFLICT",
            f"requirements.txt pins the non-existent package {bad}.",
            "Remove the invalid requirement.",
            ["requirements.txt"],
            f"No matching distribution found for {bad}",
        ),
        patches=[_patch("requirements.txt", f"{bad}\n", "", "DEPENDENCY_CONFLICT", "Remove it.")],
        rules=[
            OracleRule(T.INSTALL_FAILED, contains={"requirements.txt": bad}),
            OracleRule(T.PASSED, outcomes=BOTH_PASS),
        ],
        expected_outcome=K.VERIFIED,
        expected_attempts=1,
        tags=("dependency",),
    )


def _not_reproduced() -> Scenario:
    return Scenario(
        name="not_reproduced",
        description="CI log reports a NameError but the code is fine: no patch is generated.",
        files={"calc.py": CALC_OK, "test_calc.py": TESTS},
        ci_log=NAME_ERROR_LOG,
        analysis=NAME_ERROR_ANALYSIS,
        patches=[NAME_FIX],
        rules=[OracleRule(T.PASSED, outcomes=BOTH_PASS)],
        expected_outcome=K.NOT_REPRODUCED,
        expected_attempts=0,  # stopped by the baseline before any patch attempt
        tags=("not_reproduced",),
    )


SCENARIOS: dict[str, Scenario] = {
    s.name: s
    for s in (
        _syntax(),
        _name_error(),
        _module_not_found(),
        _assertion(),
        _second_attempt(),
        _three_failures(),
        _security_rejected(),
        _timeout(),
        _dependency(),
        _not_reproduced(),
    )
}
