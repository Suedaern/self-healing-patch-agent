"""Diagnostic records of patch attempts (observability only).

Rejected patches used to leave only a rejection code behind, which made it impossible to tell
*why* a model failed (e.g. whether an ``old_block`` was written against a discarded earlier
patch). Every patch attempt now gets one ``PatchAttemptDiagnostic`` row with:

* the raw model output(s) and the parsed proposal, kept apart (the parsed proposal exists only
  if the output passed the JSON schema);
* SHA-256 hashes computed over the ORIGINAL texts (identical outputs stay recognisable for the
  nondeterminism analysis even when the stored text is redacted or clipped);
* the base file versions the model saw (path -> SHA-256 of the verified content);
* the exact variable feedback part the model received (test feedback or neutral notice).

Safety: stored texts pass ``redact_secrets`` and hard size limits; nothing here parses,
imports or executes model text, and nothing reads these rows back into the pipeline. The
patch prompt, the feedback text and the validation rules are unchanged by this module.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.core.security import redact_secrets
from app.domain.models import PatchAttemptDiagnostic

DIAGNOSTICS_VERSION = "patch-diag-v1"
MAX_RAW_CHARS = 20_000
MAX_PARSED_CHARS = 40_000
MAX_FEEDBACK_CHARS = 10_000
_RAW_SEPARATOR = "\n\n----- raw output {n} of {total} -----\n"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def canonical_json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@dataclass(slots=True)
class AttemptDiagnostics:
    """Collected while one patch attempt runs; turned into a record when the attempt ends."""

    feedback_kind: str = "none"  # none / test_feedback / neutral_notice
    feedback_version: str | None = None
    feedback_text: str | None = None
    raw_outputs: list[str] = field(default_factory=list)
    parsed_output: dict[str, Any] | None = None
    base_file_sha256: dict[str, str] | None = None
    patch_sha256: str | None = None


def _clip(text: str, limit: int) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    marker = f"\n... [clipped: {len(text) - limit} of {len(text)} characters omitted]"
    return text[:limit] + marker, True


def _redact_tree(value: Any) -> tuple[Any, bool]:
    """Redact every string leaf of a JSON-like structure."""
    if isinstance(value, str):
        redacted = redact_secrets(value)
        return redacted, redacted != value
    if isinstance(value, list):
        items = [_redact_tree(v) for v in value]
        return [v for v, _ in items], any(c for _, c in items)
    if isinstance(value, dict):
        pairs = {k: _redact_tree(v) for k, v in value.items()}
        return {k: v for k, (v, _) in pairs.items()}, any(c for _, c in pairs.values())
    return value, False


def build_record(
    diag: AttemptDiagnostics,
    *,
    patch_record_id: str,
    run_id: str,
    experiment_id: str | None,
    attempt_number: int | None,
    outcome: str,
    rejection_code: str | None,
    now: datetime,
) -> PatchAttemptDiagnostic:
    redacted_any = False

    raw_text: str | None = None
    raw_sha: str | None = None
    raw_chars: int | None = None
    raw_truncated = False
    if diag.raw_outputs:
        final = diag.raw_outputs[-1]  # the output that decided the attempt
        raw_sha, raw_chars = sha256_text(final), len(final)
        total = len(diag.raw_outputs)
        joined = final
        if total > 1:  # JSON-repair round trips: keep every output, labelled in order
            parts = []
            for i, text in enumerate(diag.raw_outputs, start=1):
                header = _RAW_SEPARATOR.format(n=i, total=total)
                parts.append((header.lstrip("\n") if i == 1 else header) + text)
            joined = "".join(parts)
        redacted = redact_secrets(joined)
        redacted_any |= redacted != joined
        raw_text, raw_truncated = _clip(redacted, MAX_RAW_CHARS)

    parsed: dict[str, Any] | None = None
    parsed_sha: str | None = None
    parsed_truncated = False
    if diag.parsed_output is not None:
        parsed_sha = sha256_text(canonical_json(diag.parsed_output))
        cleaned, changed = _redact_tree(diag.parsed_output)
        redacted_any |= changed
        serialized = canonical_json(cleaned)
        if len(serialized) > MAX_PARSED_CHARS:
            preview, _ = _clip(serialized, MAX_PARSED_CHARS)
            parsed, parsed_truncated = {"_clipped_json": preview}, True
        else:
            parsed = cleaned

    feedback_text: str | None = None
    feedback_sha: str | None = None
    feedback_chars = 0
    if diag.feedback_text:
        feedback_sha, feedback_chars = sha256_text(diag.feedback_text), len(diag.feedback_text)
        redacted = redact_secrets(diag.feedback_text)
        redacted_any |= redacted != diag.feedback_text
        feedback_text, _ = _clip(redacted, MAX_FEEDBACK_CHARS)

    return PatchAttemptDiagnostic(
        id=uuid.uuid4().hex,
        patch_record_id=patch_record_id,
        run_id=run_id,
        experiment_id=experiment_id,
        attempt_number=attempt_number,
        created_at=now,
        diagnostics_version=DIAGNOSTICS_VERSION,
        outcome=outcome,
        rejection_code=rejection_code,
        raw_output=raw_text,
        raw_output_sha256=raw_sha,
        raw_output_chars=raw_chars,
        raw_output_truncated=raw_truncated,
        raw_outputs_count=len(diag.raw_outputs),
        parsed_output=parsed,
        parsed_output_sha256=parsed_sha,
        parsed_output_truncated=parsed_truncated,
        patch_sha256=diag.patch_sha256,
        base_file_sha256=diag.base_file_sha256,
        model_feedback_kind=diag.feedback_kind,
        model_feedback_version=diag.feedback_version,
        model_feedback_text=feedback_text,
        model_feedback_sha256=feedback_sha,
        model_feedback_chars=feedback_chars,
        secrets_redacted=redacted_any,
    )
