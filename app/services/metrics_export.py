"""Export analysis measurement records to CSV / JSONL for offline (academic) evaluation.

Missing values stay empty: real token counts are never replaced by estimates; the
estimate lives in its own ``estimated_input_tokens`` column and ``token_source`` states
whether ``input_tokens`` / ``output_tokens`` came from the provider.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Iterable
from enum import Enum
from typing import Any, TextIO

from app.domain.models import AnalysisRecord

_CONFIG_KEYS = (
    "temperature",
    "max_output_tokens",
    "seed",
    "response_format",
    "timeout_seconds",
    "num_ctx",
)
_EXCLUDED = {"model_config_json", "result", "warnings"}

CSV_COLUMNS: list[str] = [
    *[name for name in AnalysisRecord.model_fields if name not in _EXCLUDED],
    *[f"cfg_{key}" for key in _CONFIG_KEYS],
    "warnings",
]


def _cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, bool):
        return "true" if value else "false"
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def record_to_row(record: AnalysisRecord, *, include_result: bool = False) -> dict[str, Any]:
    data = record.model_dump()
    row = {name: _cell(data[name]) for name in CSV_COLUMNS if name in data and name != "warnings"}
    config = record.model_config_json or {}
    for key in _CONFIG_KEYS:
        row[f"cfg_{key}"] = _cell(config.get(key))
    row["warnings"] = "|".join(record.warnings or [])
    if include_result:
        row["result_json"] = json.dumps(record.result, ensure_ascii=False) if record.result else ""
    return row


def write_csv(
    records: Iterable[AnalysisRecord], out: TextIO, *, include_result: bool = False
) -> int:
    columns = [*CSV_COLUMNS, *(["result_json"] if include_result else [])]
    writer = csv.DictWriter(out, fieldnames=columns, extrasaction="raise")
    writer.writeheader()
    count = 0
    for record in records:
        writer.writerow(record_to_row(record, include_result=include_result))
        count += 1
    return count


def write_jsonl(records: Iterable[AnalysisRecord], out: TextIO) -> int:
    count = 0
    for record in records:
        out.write(record.model_dump_json() + "\n")
        count += 1
    return count
