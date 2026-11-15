"""Aggregate rates for experiments, kept strictly separate:

* **Patch Generation Rate (PGR)** = patch steps with a schema-valid, non-declined patch /
  patch steps where the model was actually called (``llm_calls >= 1``).
* **Patch Application Rate (PAR)** = patch steps whose patch passed every security check
  and was applied (``applied``) / the same denominator. ``conditional_application_rate``
  divides by generated patches instead.
* **Repair Success Rate (RSR)** = patches verified by the project's tests. Not measurable in
  phase 4 (no test stage yet): reported as ``None`` with an explanatory note, never inferred.

Steps cancelled by the user and steps that never reached the model (workspace / provider
configuration errors) are counted separately and excluded from the denominators.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from app.domain.enums import PatchOutcome
from app.domain.models import AnalysisRecord, PatchRecord

RSR_NOTE = "requires test execution (phase 5); not measured"


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def summarize_patches(records: Iterable[PatchRecord]) -> list[dict[str, Any]]:
    groups: dict[tuple[str | None, str | None, str], list[PatchRecord]] = defaultdict(list)
    for record in records:
        groups[(record.experiment_id, record.model, record.patch_format.value)].append(record)
    summary: list[dict[str, Any]] = []
    for (experiment, model, patch_format), items in sorted(
        groups.items(), key=lambda kv: tuple(str(k) for k in kv[0])
    ):
        attempted = [
            r for r in items if r.llm_calls >= 1 and r.outcome is not PatchOutcome.CANCELLED
        ]
        generated = [r for r in attempted if r.schema_valid and not r.declined]
        applied = [r for r in attempted if r.applied]
        rejection_codes: dict[str, int] = defaultdict(int)
        for r in items:
            if r.rejection_code:
                rejection_codes[r.rejection_code] += 1
        summary.append(
            {
                "experiment_id": experiment,
                "model": model,
                "patch_format": patch_format,
                "patch_steps": len(items),
                "attempted": len(attempted),
                "generated": len(generated),
                "declined": sum(1 for r in attempted if r.declined),
                "applied": len(applied),
                "cancelled": sum(1 for r in items if r.outcome is PatchOutcome.CANCELLED),
                "not_attempted": sum(
                    1 for r in items if r.llm_calls == 0 and r.outcome is not PatchOutcome.CANCELLED
                ),
                "patch_generation_rate": _rate(len(generated), len(attempted)),
                "patch_application_rate": _rate(len(applied), len(attempted)),
                "conditional_application_rate": _rate(len(applied), len(generated)),
                "repair_success_rate": None,
                "repair_success_note": RSR_NOTE,
                "rejection_codes": dict(sorted(rejection_codes.items())),
            }
        )
    return summary


def summarize_analyses(records: Iterable[AnalysisRecord]) -> list[dict[str, Any]]:
    groups: dict[tuple[str | None, str | None], list[AnalysisRecord]] = defaultdict(list)
    for record in records:
        groups[(record.experiment_id, record.model)].append(record)
    result: list[dict[str, Any]] = []
    for (experiment, model), items in sorted(groups.items(), key=lambda kv: tuple(map(str, kv[0]))):
        called = [r for r in items if r.llm_calls >= 1]
        result.append(
            {
                "experiment_id": experiment,
                "model": model,
                "analysis_steps": len(items),
                "llm_called": len(called),
                "schema_valid": sum(1 for r in called if r.schema_valid),
                "analysis_schema_valid_rate": _rate(
                    sum(1 for r in called if r.schema_valid), len(called)
                ),
                "supported": sum(1 for r in called if r.is_supported),
            }
        )
    return result
