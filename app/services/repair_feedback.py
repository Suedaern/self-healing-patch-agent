"""Structured feedback about earlier attempts for the next patch prompt (bounded, redacted).

The most recent attempt is rendered in full detail; older attempts are summarised to stay
within ``max_chars``. Test output is untrusted data and is fenced by the prompt template.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.core.security import redact_secrets
from app.domain.testing import TestCaseResult, TestComparison, TestRunResult

# Label of this renderer in diagnostics records (the rendering itself is unchanged since
# FAZ 6; bump the label if the text produced here ever changes).
FEEDBACK_RENDER_VERSION = "attempt-feedback-v1"

_MAX_DIFF = 1500
_MAX_TRACE = 700
_MAX_FAILING = 5


@dataclass(frozen=True, slots=True)
class AttemptFeedback:
    number: int
    patch_outcome: str  # APPLIED / REJECTED / SCHEMA_INVALID / APPLY_FAILED / ...
    rejection: str | None = None  # "<code>: <detail>" for rejected / invalid patches
    diff: str | None = None
    rationale: str | None = None
    test_status: str | None = None
    verdict: str | None = None
    counts: str | None = None
    failing: list[TestCaseResult] = field(default_factory=list)
    comparison: TestComparison | None = None

    @classmethod
    def from_test(
        cls,
        number: int,
        *,
        diff: str | None,
        rationale: str | None,
        result: TestRunResult,
        verdict: str,
        comparison: TestComparison,
    ) -> AttemptFeedback:
        counts = (
            f"total={result.total} passed={result.passed} failed={result.failed} "
            f"errors={result.errors} skipped={result.skipped}"
        )
        return cls(
            number=number,
            patch_outcome="APPLIED",
            diff=diff,
            rationale=rationale,
            test_status=result.status.value,
            verdict=verdict,
            counts=counts,
            failing=result.failing[:_MAX_FAILING],
            comparison=comparison,
        )


def _clip(text: str | None, limit: int) -> str:
    if not text:
        return ""
    text = text.strip()
    return (
        text if len(text) <= limit else text[: limit // 3] + "\n...\n" + text[-(2 * limit) // 3 :]
    )


def _detail(entry: AttemptFeedback) -> str:
    lines = [f"## Attempt {entry.number}: patch {entry.patch_outcome}"]
    if entry.rejection:
        lines.append(f"Rejected before testing: {entry.rejection}")
    if entry.rationale:
        lines.append(f"Rationale given: {_clip(entry.rationale, 300)}")
    if entry.diff:
        lines += [
            "Patch (discarded; NOT present in the files above):",
            _clip(entry.diff, _MAX_DIFF),
        ]
    if entry.test_status:
        lines.append(f"Test result: {entry.test_status} / verdict {entry.verdict} ({entry.counts})")
    comparison = entry.comparison
    if comparison is not None and comparison.baseline_available:
        if comparison.still_failing_targets:
            lines.append(
                "Still failing (originally failing): "
                + ", ".join(comparison.still_failing_targets[:5])
            )
        if comparison.new_failures:
            lines.append(
                "REGRESSION - previously passing tests now fail: "
                + ", ".join(comparison.new_failures[:5])
            )
        if comparison.removed_tests:
            lines.append("Tests that disappeared: " + ", ".join(comparison.removed_tests[:5]))
        if comparison.newly_skipped:
            lines.append("Tests that are now skipped: " + ", ".join(comparison.newly_skipped[:5]))
    for case in entry.failing:
        lines.append(f"- {case.nodeid} [{case.outcome}] {case.message or ''}".rstrip())
        if case.traceback:
            lines.append(_clip(case.traceback, _MAX_TRACE))
    return "\n".join(lines)


def _summary(entry: AttemptFeedback) -> str:
    reason = entry.rejection or f"tests {entry.test_status} ({entry.verdict})"
    return f"## Attempt {entry.number}: patch {entry.patch_outcome}; {reason}"


def render_feedback(history: list[AttemptFeedback], *, max_chars: int = 8000) -> str:
    if not history:
        return ""
    *older, latest = history
    latest_text = _detail(latest)
    parts = [_detail(e) for e in older]
    text = "\n\n".join([*parts, latest_text])
    if len(text) > max_chars:
        parts = [_summary(e) for e in older]
        text = "\n".join(parts) + ("\n\n" if parts else "") + latest_text
    if len(text) > max_chars:
        text = text[: max_chars - 30] + "\n... [feedback truncated]"
    return redact_secrets(text)
