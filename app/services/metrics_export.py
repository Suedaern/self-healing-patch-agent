"""Export measurement records (analysis / patch) to CSV / JSONL for offline evaluation.

Missing values stay empty: real token counts are never replaced by estimates; the
estimate lives in its own ``estimated_input_tokens`` column and ``token_source`` states
whether ``input_tokens`` / ``output_tokens`` came from the provider.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Iterable, Sequence
from enum import Enum
from typing import Any, TextIO

from pydantic import BaseModel

from app.domain.models import (
    AnalysisRecord,
    PatchRecord,
    PullRequestOperation,
    RepairOutcome,
    Run,
    TestRecord,
)

_CONFIG_KEYS = (
    "temperature",
    "max_output_tokens",
    "seed",
    "response_format",
    "timeout_seconds",
    "num_ctx",
)
# Structured columns are flattened (config) or exported as JSON only on request.
_STRUCTURED = {"model_config_json", "result", "proposal", "warnings", "dependencies", "output_tail"}
_RESULT_FIELD: dict[type[BaseModel], str] = {
    AnalysisRecord: "result",
    PatchRecord: "proposal",
    TestRecord: "comparison",
    RepairOutcome: "attempt_summaries",
}


def csv_columns(model: type[BaseModel]) -> list[str]:
    columns = [name for name in model.model_fields if name not in _STRUCTURED]
    columns += [f"cfg_{key}" for key in _CONFIG_KEYS]
    if "warnings" in model.model_fields:
        columns.append("warnings")
    return columns


CSV_COLUMNS: list[str] = csv_columns(AnalysisRecord)
PATCH_CSV_COLUMNS: list[str] = csv_columns(PatchRecord)
TEST_CSV_COLUMNS: list[str] = csv_columns(TestRecord)
REPAIR_CSV_COLUMNS: list[str] = csv_columns(RepairOutcome)
PR_CSV_COLUMNS: list[str] = csv_columns(PullRequestOperation)
RUN_CSV_COLUMNS: list[str] = csv_columns(Run)


def _cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, dict | list):
        return json.dumps(value, ensure_ascii=False, default=str, sort_keys=True)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def record_to_row(record: BaseModel, *, include_result: bool = False) -> dict[str, Any]:
    data = record.model_dump()
    row = {k: _cell(v) for k, v in data.items() if k not in _STRUCTURED}
    config = data.get("model_config_json") or {}
    for key in _CONFIG_KEYS:
        row[f"cfg_{key}"] = _cell(config.get(key))
    if "warnings" in data:
        row["warnings"] = "|".join(data["warnings"] or [])
    if include_result:
        payload = data.get(_RESULT_FIELD.get(type(record), "result"))
        row["result_json"] = json.dumps(payload, ensure_ascii=False, default=str) if payload else ""
    return row


def write_csv(
    records: Sequence[BaseModel] | Iterable[BaseModel],
    out: TextIO,
    *,
    include_result: bool = False,
    model: type[BaseModel] = AnalysisRecord,
) -> int:
    columns = [*csv_columns(model), *(["result_json"] if include_result else [])]
    writer = csv.DictWriter(out, fieldnames=columns, extrasaction="raise")
    writer.writeheader()
    count = 0
    for record in records:
        writer.writerow(record_to_row(record, include_result=include_result))
        count += 1
    return count


def write_jsonl(records: Iterable[BaseModel], out: TextIO) -> int:
    count = 0
    for record in records:
        out.write(record.model_dump_json() + "\n")
        count += 1
    return count
