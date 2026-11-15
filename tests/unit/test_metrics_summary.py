from __future__ import annotations

import csv
import io
import json
from datetime import UTC, datetime
from typing import Any

import pytest

from app.domain.enums import AnalysisOutcome, ErrorType, PatchFormat, PatchOutcome
from app.domain.models import AnalysisRecord, PatchRecord
from app.services.metrics_export import PATCH_CSV_COLUMNS, write_csv, write_jsonl
from app.services.metrics_summary import RSR_NOTE, summarize_analyses, summarize_patches

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _patch(outcome: PatchOutcome, **kw: Any) -> PatchRecord:
    defaults: dict[str, Any] = {
        "id": kw.pop("id", f"p-{outcome.value}-{len(kw)}"),
        "run_id": "r",
        "created_at": NOW,
        "patch_format": PatchFormat.BLOCK_REPLACEMENT,
        "outcome": outcome,
        "model": "m1",
        "experiment_id": "exp",
        "llm_calls": 1,
    }
    defaults.update(kw)
    return PatchRecord(**defaults)


RECORDS = [
    _patch(PatchOutcome.APPLIED, id="1", schema_valid=True, security_valid=True, applied=True),
    _patch(PatchOutcome.APPLIED, id="2", schema_valid=True, security_valid=True, applied=True),
    _patch(
        PatchOutcome.REJECTED,
        id="3",
        schema_valid=True,
        security_valid=False,
        rejection_code="block_not_found",
    ),
    _patch(PatchOutcome.SCHEMA_INVALID, id="4", rejection_code="llm_invalid_patch_output"),
    _patch(
        PatchOutcome.REJECTED,
        id="5",
        schema_valid=True,
        declined=True,
        rejection_code="model_declined",
    ),
    _patch(PatchOutcome.PROVIDER_ERROR, id="6", llm_calls=0, rejection_code="llm_not_configured"),
    _patch(PatchOutcome.CANCELLED, id="7", schema_valid=True),
    _patch(
        PatchOutcome.APPLIED,
        id="8",
        schema_valid=True,
        applied=True,
        patch_format=PatchFormat.UNIFIED_DIFF,
    ),
]


def test_rates_are_kept_separate() -> None:
    [block, diff] = summarize_patches(RECORDS)
    assert (block["patch_format"], diff["patch_format"]) == ("block_replacement", "unified_diff")
    # attempted = model called and not cancelled: 1,2,3,4,5
    assert block["attempted"] == 5
    assert block["generated"] == 3  # schema-valid and not declined: 1,2,3
    assert block["applied"] == 2
    assert block["declined"] == 1
    assert block["cancelled"] == 1
    assert block["not_attempted"] == 1
    assert block["patch_generation_rate"] == pytest.approx(3 / 5, abs=1e-4)
    assert block["patch_application_rate"] == pytest.approx(2 / 5, abs=1e-4)
    assert block["conditional_application_rate"] == pytest.approx(2 / 3, abs=1e-4)
    assert block["repair_success_rate"] is None
    assert block["repair_success_note"] == RSR_NOTE
    assert block["rejection_codes"] == {
        "block_not_found": 1,
        "llm_invalid_patch_output": 1,
        "llm_not_configured": 1,
        "model_declined": 1,
    }
    assert diff["patch_generation_rate"] == 1.0


def test_empty_denominators_give_none() -> None:
    [summary] = summarize_patches([_patch(PatchOutcome.PROVIDER_ERROR, llm_calls=0)])
    assert summary["patch_generation_rate"] is None
    assert summary["patch_application_rate"] is None
    assert summarize_patches([]) == []


def test_analysis_summary() -> None:
    records = [
        AnalysisRecord(
            id="a",
            run_id="r",
            created_at=NOW,
            outcome=AnalysisOutcome.SUCCESS,
            classifier_category=ErrorType.NAME_ERROR,
            llm_calls=1,
            schema_valid=True,
            is_supported=True,
            model="m",
        ),
        AnalysisRecord(
            id="b",
            run_id="r",
            created_at=NOW,
            outcome=AnalysisOutcome.INVALID_OUTPUT,
            classifier_category=ErrorType.NAME_ERROR,
            llm_calls=2,
            model="m",
        ),
        AnalysisRecord(
            id="c",
            run_id="r",
            created_at=NOW,
            outcome=AnalysisOutcome.UNSUPPORTED_BY_CLASSIFIER,
            classifier_category=ErrorType.UNKNOWN,
            model=None,
        ),
    ]
    summaries = {s["model"]: s for s in summarize_analyses(records)}
    assert summaries["m"]["analysis_schema_valid_rate"] == 0.5
    assert summaries[None]["llm_called"] == 0
    assert summaries[None]["analysis_schema_valid_rate"] is None


def test_patch_csv_and_jsonl_export() -> None:
    record = _patch(
        PatchOutcome.APPLIED,
        schema_valid=True,
        applied=True,
        model_config_json={"temperature": 0.0, "seed": 42},
        proposal={"canonical_diff": "--- a/x\n"},
        input_tokens=None,
        estimated_input_tokens=321,
    )
    buffer = io.StringIO()
    assert write_csv([record], buffer, include_result=True, model=PatchRecord) == 1
    [row] = list(csv.DictReader(io.StringIO(buffer.getvalue())))
    assert list(row) == [*PATCH_CSV_COLUMNS, "result_json"]
    assert row["outcome"] == "APPLIED"
    assert row["patch_format"] == "block_replacement"
    assert row["applied"] == "true"
    assert row["input_tokens"] == ""  # unknown stays unknown
    assert row["estimated_input_tokens"] == "321"
    assert row["cfg_seed"] == "42"
    assert json.loads(row["result_json"])["canonical_diff"] == "--- a/x\n"
    lines = io.StringIO()
    write_jsonl([record], lines)
    assert json.loads(lines.getvalue())["patch_format"] == "block_replacement"
