from __future__ import annotations

import csv
import io
import json
from datetime import UTC, datetime
from typing import Any

from app.domain.enums import AnalysisOutcome, ErrorType, PatchFormat, RepairOutcomeKind
from app.domain.models import AnalysisRecord, RepairOutcome, TestRecord
from app.domain.testing import RepairVerdict, TestKind, TestRunStatus
from app.services.metrics_export import REPAIR_CSV_COLUMNS, TEST_CSV_COLUMNS, write_csv
from app.services.metrics_summary import summarize_repairs

K = RepairOutcomeKind
NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _outcome(kind: RepairOutcomeKind, n: int, **kw: Any) -> RepairOutcome:
    data: dict[str, Any] = {
        "id": f"o{n}",
        "run_id": f"r{n}",
        "experiment_id": "exp",
        "created_at": NOW,
        "outcome": kind,
        "model": "m",
        "patch_format": PatchFormat.BLOCK_REPLACEMENT,
        "max_attempts": 3,
        "attempts_used": 1,
        "error_category": ErrorType.NAME_ERROR,
        "total_llm_calls": 2,
        "total_repair_ms": 1000,
    }
    data.update(kw)
    return RepairOutcome(**data)


OUTCOMES = [
    _outcome(K.VERIFIED, 1, attempts_to_success=1),
    _outcome(
        K.VERIFIED, 2, attempts_to_success=2, attempts_used=2, error_category=ErrorType.SYNTAX_ERROR
    ),
    _outcome(K.PASSED_UNVERIFIED_BASELINE, 3, attempts_to_success=1),
    _outcome(K.FAILED_MAX_ATTEMPTS, 4, attempts_used=3),
    _outcome(K.MODEL_DECLINED, 5),
    _outcome(K.NOT_REPRODUCED, 6, attempts_used=0),
    _outcome(K.INFRA_ERROR, 7),
    _outcome(K.PROVIDER_ERROR, 8),
    _outcome(K.CANCELLED, 9),
]


def test_rsr_denominator_is_explicit() -> None:
    [group] = summarize_repairs(OUTCOMES)
    assert group["runs_in_loop"] == 9
    assert group["eligible"] == 5  # verified x2, unverified, max attempts, declined
    assert group["repair_success_rate"] == 0.4  # strict: VERIFIED only
    assert group["repair_success_rate_lenient"] == 0.6
    assert group["first_attempt_success_rate"] == 0.2
    assert group["excluded_from_denominator"] == {
        "NOT_REPRODUCED": 1,
        "INFRA_ERROR": 1,
        "PROVIDER_ERROR": 1,
        "CANCELLED": 1,
    }
    assert group["attempts_to_success"]["mean"] == round(4 / 3, 2)
    assert group["by_error_category"]["SYNTAX_ERROR"] == {
        "eligible": 1,
        "verified": 1,
        "repair_success_rate": 1.0,
    }
    assert group["by_error_category"]["NAME_ERROR"]["eligible"] == 4


def test_infrastructure_failures_do_not_lower_rsr() -> None:
    base = [_outcome(K.VERIFIED, 1, attempts_to_success=1)]
    noisy = base + [_outcome(K.INFRA_ERROR, i) for i in range(2, 10)]
    assert (
        summarize_repairs(base)[0]["repair_success_rate"]
        == summarize_repairs(noisy)[0]["repair_success_rate"]
        == 1.0
    )


def test_no_eligible_runs_gives_none_not_zero() -> None:
    [group] = summarize_repairs([_outcome(K.INFRA_ERROR, 1)])
    assert group["eligible"] == 0
    assert group["repair_success_rate"] is None


def test_groups_by_model_and_format_and_counts_pre_loop_endings() -> None:
    other = _outcome(K.VERIFIED, 20, model="m2", attempts_to_success=1)
    analyses = [
        AnalysisRecord(
            id="a1",
            run_id="x",
            created_at=NOW,
            outcome=AnalysisOutcome.UNSUPPORTED_BY_CLASSIFIER,
            classifier_category=ErrorType.UNKNOWN,
            experiment_id="exp",
        ),
        AnalysisRecord(
            id="a2",
            run_id="y",
            created_at=NOW,
            outcome=AnalysisOutcome.SUCCESS,
            classifier_category=ErrorType.NAME_ERROR,
            experiment_id="exp",
        ),
    ]
    groups = summarize_repairs([*OUTCOMES, other], analyses)
    assert [g["model"] for g in groups] == ["m", "m2"]
    assert groups[0]["ended_before_repair_loop"] == {"UNSUPPORTED_BY_CLASSIFIER": 1}


def test_repair_and_test_csv_export() -> None:
    out = io.StringIO()
    write_csv(
        [_outcome(K.VERIFIED, 1, attempt_summaries=[{"attempt": 1, "verdict": "VERIFIED"}])],
        out,
        model=RepairOutcome,
    )
    [row] = list(csv.DictReader(io.StringIO(out.getvalue())))
    assert list(row) == REPAIR_CSV_COLUMNS
    assert row["outcome"] == "VERIFIED"
    assert json.loads(row["attempt_summaries"]) == [{"attempt": 1, "verdict": "VERIFIED"}]

    record = TestRecord(
        id="t1",
        run_id="r1",
        created_at=NOW,
        kind=TestKind.PATCHED,
        status=TestRunStatus.PASSED,
        verdict=RepairVerdict.VERIFIED,
        source_ref="abc",
        runner="docker",
        total=2,
        passed=2,
        limits={"memory": "1g"},
        failure_categories={},
        dependencies=["pytest==8.3.4"],
        output_tail="lots of output",
    )
    out = io.StringIO()
    write_csv([record], out, model=TestRecord)
    [row] = list(csv.DictReader(io.StringIO(out.getvalue())))
    assert list(row) == TEST_CSV_COLUMNS
    assert row["verdict"] == "VERIFIED"
    assert json.loads(row["limits"]) == {"memory": "1g"}
    assert "output_tail" not in row
    assert "dependencies" not in row
