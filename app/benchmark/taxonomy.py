"""Outcome taxonomy ``outcome-taxonomy-v1`` (FAZ 7C-0): one code per attempt and per trial.

A pure, versioned *relabelling* of records the pipeline already writes (patch records, test
records, repair outcome, analysis records, per-call LLM errors). It changes no stored data and
no metric definition:

* E2E RSR = VERIFIED / all executed supported trials (unchanged);
* Strict RSR = VERIFIED / trials whose repair outcome is in ``ELIGIBLE`` (unchanged:
  VERIFIED, PASSED_UNVERIFIED_BASELINE, FAILED_MAX_ATTEMPTS, MODEL_DECLINED).

``STRICT_DENOMINATOR`` documents which trial codes fall into the Strict denominator; it is
derived from the same repair outcomes, so both views always agree.

Attempt codes (one per patch attempt; the family groups them for reports):

=========================  ==================  ===========================================
code                       family              source
=========================  ==================  ===========================================
verified                   repaired            patched tests VERIFIED
passed_unverified_baseline repaired            patched tests pass, baseline unknown
model_declined_patch       model_declined      patch output ``declined: true``
schema_invalid_patch       schema_invalid      patch output failed the JSON schema
invalid_patch              invalid_patch       policy/validity rejection (test file, no-op,
                                               duplicate, path, limits, ...)
patch_apply_failed         patch_apply_failed  edit cannot be applied to the base file
                                               (block not found/ambiguous, diff mismatch,
                                               git apply / base changed)
test_failure               test_failure        applied patch, tests fail / regression
patched_install_failed     test_failure        applied patch, dependency install fails
test_timeout               test_failure        applied patch, test run timed out
output_truncated           llm_limit           output hit the token limit
llm_timeout                llm_timeout         LLM request timed out
provider_error             provider_error      other LLM provider errors (HTTP 5xx, ...)
infra_error                infrastructure      workspace / Docker / install / test infra
=========================  ==================  ===========================================

Trial codes add the stages before the repair loop (``model_declined_analysis``,
``schema_invalid_analysis``, ``unsupported_by_classifier``, ``not_reproduced``) and the
harness states (``harness_error``, ``skipped``, ``not_run``, ``cancelled``). A trial that
exhausted its budget is labelled with the code of its LAST attempt; all attempt codes stay
available per trial.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.domain.enums import AnalysisOutcome, PatchOutcome, RepairOutcomeKind, TrialStatus
from app.domain.models import AnalysisRecord, BenchmarkTrial, PatchRecord, RepairOutcome, TestRecord
from app.domain.testing import SUCCESS_VERDICTS, RepairVerdict, TestKind, TestRunStatus

TAXONOMY_VERSION = "outcome-taxonomy-v1"

APPLY_CODES = frozenset(
    {
        "block_not_found",
        "block_ambiguous",
        "overlapping_changes",
        "diff_malformed",
        "diff_context_mismatch",
        "diff_header_mismatch",
        "base_changed",
    }
)
FAMILIES: dict[str, str] = {
    "verified": "repaired",
    "passed_unverified_baseline": "repaired",
    "model_declined_patch": "model_declined",
    "model_declined_analysis": "model_declined",
    "schema_invalid_patch": "schema_invalid",
    "schema_invalid_analysis": "schema_invalid",
    "invalid_patch": "invalid_patch",
    "patch_apply_failed": "patch_apply_failed",
    "test_failure": "test_failure",
    "patched_install_failed": "test_failure",
    "test_timeout": "test_failure",
    "output_truncated": "llm_limit",
    "llm_timeout": "llm_timeout",
    "provider_error": "provider_error",
    "infra_error": "infrastructure",
    "not_reproduced": "not_attempted",
    "unsupported_by_classifier": "not_attempted",
    "harness_error": "harness",
    "skipped": "harness",
    "not_run": "harness",
    "cancelled": "harness",
}
# Trial codes whose repair outcome is ELIGIBLE (Strict RSR denominator).
STRICT_DENOMINATOR = frozenset(
    {
        "verified",
        "passed_unverified_baseline",
        "model_declined_patch",
        "schema_invalid_patch",
        "invalid_patch",
        "patch_apply_failed",
        "test_failure",
        "patched_install_failed",
        "test_timeout",
    }
)


def _llm_code(error_code: str | None) -> str:
    if error_code == "llm_output_truncated":
        return "output_truncated"
    if error_code == "llm_timeout":
        return "llm_timeout"
    return "provider_error"


def _test_code(test: TestRecord | None) -> str:
    if test is None or test.verdict is None:
        return "infra_error"
    if test.verdict in SUCCESS_VERDICTS:
        return "verified" if test.verdict is RepairVerdict.VERIFIED else "passed_unverified_baseline"
    if test.verdict is RepairVerdict.INFRA_ERROR:
        return "infra_error"
    if test.status is TestRunStatus.INSTALL_FAILED:
        return "patched_install_failed"
    if test.timed_out or test.status is TestRunStatus.TIMEOUT:
        return "test_timeout"
    return "test_failure"


def attempt_code(patch: PatchRecord, test: TestRecord | None) -> str:
    """Code of one patch attempt (``test`` = the patched test run of that attempt, if any)."""
    outcome, code = patch.outcome, patch.rejection_code
    if outcome is PatchOutcome.APPLIED:
        return _test_code(test)
    if outcome is PatchOutcome.REJECTED and code == "model_declined":
        return "model_declined_patch"
    if outcome is PatchOutcome.SCHEMA_INVALID:
        return "schema_invalid_patch"
    if outcome is PatchOutcome.PROVIDER_ERROR:
        return _llm_code(code)
    if outcome is PatchOutcome.WORKSPACE_ERROR:
        return "infra_error"
    if outcome is PatchOutcome.CANCELLED:
        return "cancelled"
    if outcome is PatchOutcome.APPLY_FAILED or code in APPLY_CODES:
        return "patch_apply_failed"
    return "invalid_patch"  # REJECTED / POST_APPLY_REJECTED by the patch policy


def attempt_codes(patches: Sequence[PatchRecord], tests: Sequence[TestRecord]) -> list[str]:
    patched = {
        t.patch_record_id: t for t in tests if t.kind is TestKind.PATCHED and t.patch_record_id
    }
    ordered = sorted(patches, key=lambda p: (p.attempt_number or 0, p.created_at))
    return [attempt_code(p, patched.get(p.id)) for p in ordered]


def trial_code(
    trial: BenchmarkTrial,
    outcome: RepairOutcome | None,
    analyses: Sequence[AnalysisRecord],
    attempts: Sequence[str],
    llm: Mapping[str, Any] | None = None,
) -> str:
    """Primary code of a trial (see module docstring)."""
    if trial.status is TrialStatus.SKIPPED:
        return "skipped"
    if trial.status is TrialStatus.ERROR:
        return "harness_error"
    if trial.status is not TrialStatus.COMPLETED:
        return "not_run"
    if outcome is None:
        last = analyses[-1] if analyses else None
        if last is None:
            return "infra_error"
        if last.outcome is AnalysisOutcome.UNSUPPORTED_BY_MODEL:
            return "model_declined_analysis"
        if last.outcome is AnalysisOutcome.UNSUPPORTED_BY_CLASSIFIER:
            return "unsupported_by_classifier"
        if last.outcome is AnalysisOutcome.INVALID_OUTPUT:
            return "schema_invalid_analysis"
        if last.outcome is AnalysisOutcome.PROVIDER_ERROR:
            return _llm_code(last.error_code)
        if last.outcome is AnalysisOutcome.CANCELLED:
            return "cancelled"
        return "infra_error"  # analysis succeeded but the loop never recorded an outcome
    kind = outcome.outcome
    if kind is RepairOutcomeKind.VERIFIED:
        return "verified"
    if kind is RepairOutcomeKind.PASSED_UNVERIFIED_BASELINE:
        return "passed_unverified_baseline"
    if kind is RepairOutcomeKind.MODEL_DECLINED:
        return "model_declined_patch"
    if kind is RepairOutcomeKind.NOT_REPRODUCED:
        return "not_reproduced"
    if kind is RepairOutcomeKind.CANCELLED:
        return "cancelled"
    if kind is RepairOutcomeKind.INFRA_ERROR:
        return "infra_error"
    if kind is RepairOutcomeKind.PROVIDER_ERROR:
        if attempts and family(attempts[-1]) in ("llm_limit", "llm_timeout", "provider_error"):
            return attempts[-1]
        errors = sorted((llm or {}).get("errors") or {})
        return _llm_code(errors[0]) if errors else "provider_error"
    # FAILED_MAX_ATTEMPTS: the attempt that exhausted the budget decides
    return attempts[-1] if attempts else "infra_error"


def family(code: str) -> str:
    return FAMILIES.get(code, "other")


__all__ = [
    "STRICT_DENOMINATOR",
    "TAXONOMY_VERSION",
    "attempt_code",
    "attempt_codes",
    "family",
    "trial_code",
]
