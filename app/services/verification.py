"""Fail-closed verification policy ``fail-closed-v1`` (FAZ 8C-1A).

A repair may only be called ``VERIFIED`` (and only then published) when every mandatory piece
of evidence is present and consistent. Anything missing, ambiguous or produced by a broken
test infrastructure fails closed: the run ends ``FAILED`` with an explicit code, it is never
reported as a test failure of the patch and never reaches the PR stage.

Two pure checks are defined here and reused by the repair controller (before the VERIFIED
transition), the PR stage (before any push) and crash recovery (VERIFIED runs restored after a
restart):

* :func:`assess_baseline` - may the repair loop start on this baseline test run?
* :func:`check_evidence` - do the stored records prove a verified repair?

Earlier experiments ran under the implicit policy ``verify-v1`` (an unverifiable baseline let
the loop continue and a passing patch became ``PASSED_UNVERIFIED_BASELINE`` + ``VERIFIED``).
Their archived records are not changed or re-evaluated.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from app.domain.enums import PatchOutcome, RepairOutcomeKind, RunStatus
from app.domain.models import PatchRecord, RepairOutcome, Run, TestRecord
from app.domain.testing import RepairVerdict, TestKind, TestRunResult, TestRunStatus

VERIFICATION_POLICY = "fail-closed-v1"
LEGACY_VERIFICATION_POLICY = "verify-v1"  # implicit policy of every run before FAZ 8C-1A

_SHA1 = re.compile(r"^[0-9a-f]{40}$")

# Baseline statuses that reproduce a CI failure (the loop may start). INSTALL_FAILED is a
# deterministic failure of the project's own dependency declaration (e.g. a broken
# requirements file), not an infrastructure problem: those are INFRA_ERROR
# (``install_infra_error``).
_REPRODUCING = frozenset(
    {TestRunStatus.FAILED, TestRunStatus.COLLECTION_ERROR, TestRunStatus.INSTALL_FAILED}
)
# Baseline statuses that show the failure is NOT reproduced (existing NOT_REPRODUCED path).
_NOT_REPRODUCING = frozenset({TestRunStatus.PASSED, TestRunStatus.NO_TESTS})
# Baseline statuses that make verification impossible -> fail closed, explicit code.
_UNVERIFIABLE_CODES = {
    TestRunStatus.INFRA_ERROR: "baseline_infra_error",
    TestRunStatus.TIMEOUT: "baseline_timeout",
}

# Run statuses whose stored state claims a verified repair.
CLAIMS_VERIFIED = frozenset({RunStatus.VERIFIED, RunStatus.PR_CREATED})


@dataclass(frozen=True, slots=True)
class BaselineAssessment:
    """``decision``: ``reproduced`` (start the loop), ``not_reproduced`` or ``unverifiable``."""

    decision: str
    code: str | None = None
    detail: str = ""

    @property
    def reproduced(self) -> bool:
        return self.decision == "reproduced"


def assess_baseline(result: TestRunResult | None, *, expected_ref: str) -> BaselineAssessment:
    """Classify the baseline run of the unpatched base commit (fail closed on doubt)."""
    if result is None:
        return BaselineAssessment("unverifiable", "baseline_missing", "no baseline test result")
    if result.source_ref != expected_ref:
        return BaselineAssessment(
            "unverifiable",
            "baseline_identity_mismatch",
            f"baseline result is for {result.source_ref[:12]!r}, expected {expected_ref[:12]!r}",
        )
    status = result.status
    if status in _UNVERIFIABLE_CODES:
        code = _UNVERIFIABLE_CODES[status]
        detail = (result.infra_error_code or "") + (
            f": {result.infra_error_detail}" if result.infra_error_detail else ""
        )
        return BaselineAssessment("unverifiable", code, detail.strip(": ") or status.value)
    if status in _NOT_REPRODUCING:
        return BaselineAssessment("not_reproduced", None, status.value)
    if status is TestRunStatus.FAILED:
        # A FAILED run must name at least one failing test; otherwise the result is incomplete
        # (e.g. the report was not written) and cannot anchor a before/after comparison.
        if not result.failing or not result.total:
            return BaselineAssessment(
                "unverifiable",
                "baseline_result_incomplete",
                "baseline FAILED without any reported failing test",
            )
        return BaselineAssessment("reproduced")
    if status in (TestRunStatus.COLLECTION_ERROR, TestRunStatus.INSTALL_FAILED):
        return BaselineAssessment("reproduced")
    # CANCELLED is handled by the caller; any other/unknown status is unverifiable.
    return BaselineAssessment("unverifiable", "baseline_status_unknown", status.value)


@dataclass(frozen=True, slots=True)
class EvidenceCheck:
    ok: bool
    code: str | None = None
    detail: str = ""
    evidence: dict[str, Any] = field(default_factory=dict)


def _fail(code: str, detail: str, evidence: dict[str, Any]) -> EvidenceCheck:
    return EvidenceCheck(False, code, detail, evidence)


def check_evidence(
    run: Run,
    patches: Sequence[PatchRecord],
    tests: Sequence[TestRecord],
    *,
    commit_sha: str | None,
    patch_sha256: str | None,
) -> EvidenceCheck:
    """Do the stored records prove that ``commit_sha`` is a verified repair of ``run``?

    Mandatory conditions (all must hold):

    1. exactly one baseline test record, on the run's base commit, that reproduced the failure
       (FAILED with >=1 failing test, or COLLECTION_ERROR) and has no infrastructure error;
    2. a patched test record for exactly ``commit_sha``: status PASSED, verdict VERIFIED, exit
       code 0, >=1 test, no failures/errors, no timeout, no infrastructure error, compared
       against that baseline (baseline available and reproduced), every target fixed, no new
       failure, no removed or newly skipped test;
    3. the APPLIED patch record of that test run, whose result commit is ``commit_sha``, whose
       base commit is the baseline commit and whose patch hash is ``patch_sha256``.
    """
    evidence: dict[str, Any] = {"policy": VERIFICATION_POLICY, "commit_sha": commit_sha}
    if not commit_sha or not _SHA1.match(commit_sha):
        return _fail("verified_commit_missing", "no valid verified commit", evidence)
    if not patch_sha256:
        return _fail("patch_hash_missing", "no patch hash recorded", evidence)

    baselines = [t for t in tests if t.kind is TestKind.BASELINE]
    if len(baselines) != 1:
        return _fail("baseline_record_count", f"{len(baselines)} baseline records", evidence)
    baseline = baselines[0]
    evidence.update({"baseline_record_id": baseline.id, "base_commit_sha": baseline.source_ref})
    if baseline.status not in _REPRODUCING or baseline.infra_error_code:
        return _fail(
            "baseline_not_reproduced", f"baseline status {baseline.status.value}", evidence
        )
    if baseline.status is TestRunStatus.FAILED and not (baseline.failed or baseline.errors):
        return _fail("baseline_result_incomplete", "baseline without failing tests", evidence)
    if run.head_sha and baseline.source_ref != run.head_sha:
        return _fail(
            "baseline_identity_mismatch", "baseline commit is not the run commit", evidence
        )

    patched = [t for t in tests if t.kind is TestKind.PATCHED and t.source_ref == commit_sha]
    if not patched:
        return _fail("patched_record_missing", "no test run of the verified commit", evidence)
    final = patched[-1]
    evidence["patched_record_id"] = final.id
    comparison = final.comparison or {}
    targets = set(comparison.get("target_tests") or [])
    fixed = set(comparison.get("fixed_targets") or [])
    # Same semantics as ``testing.results.compare``: a target that errored in the baseline
    # (e.g. a collection error of a whole module) and no longer exists after the patch is not
    # a removed test. Every other target must now pass.
    errored = {
        str(t.get("nodeid"))
        for t in (baseline.failed_tests or [])
        if isinstance(t, dict) and t.get("outcome") == "error"
    }
    unfixed = targets - fixed - errored
    targets_bad = bool(
        unfixed
        or comparison.get("still_failing_targets")
        or (
            baseline.status is TestRunStatus.FAILED
            and targets
            and not (fixed or targets <= errored)
        )
    )
    problems = [
        name
        for name, bad in (
            ("verdict", final.verdict is not RepairVerdict.VERIFIED),
            ("status", final.status is not TestRunStatus.PASSED),
            ("exit_code", final.exit_code != 0),
            ("no_tests", not final.total),
            ("failures", bool(final.failed or final.errors)),
            ("timed_out", bool(final.timed_out)),
            ("infra_error", bool(final.infra_error_code)),
            ("baseline_link", final.baseline_record_id != baseline.id),
            ("baseline_unavailable", not comparison.get("baseline_available")),
            ("baseline_unreproduced", comparison.get("baseline_reproduced") is not True),
            ("new_failures", bool(comparison.get("new_failures"))),
            ("removed_tests", bool(comparison.get("removed_tests"))),
            ("newly_skipped", bool(comparison.get("newly_skipped"))),
            ("targets_not_fixed", targets_bad),
        )
        if bad
    ]
    if problems:
        return _fail("patched_result_invalid", ",".join(problems), evidence)

    patch = next((p for p in patches if p.id == final.patch_record_id), None)
    if patch is None:
        return _fail("patch_record_missing", "patched test run has no patch record", evidence)
    evidence.update({"patch_record_id": patch.id, "patch_sha256": patch.patch_sha256})
    patch_problems = [
        name
        for name, bad in (
            ("outcome", patch.outcome is not PatchOutcome.APPLIED or not patch.applied),
            ("result_commit", patch.result_commit_sha != commit_sha),
            ("base_commit", patch.base_commit_sha != baseline.source_ref),
            ("patch_hash", patch.patch_sha256 != patch_sha256),
        )
        if bad
    ]
    if patch_problems:
        return _fail("patch_identity_mismatch", ",".join(patch_problems), evidence)
    return EvidenceCheck(True, None, "", evidence)


def check_outcome_evidence(
    run: Run,
    outcome: RepairOutcome | None,
    patches: Sequence[PatchRecord],
    tests: Sequence[TestRecord],
) -> EvidenceCheck:
    """Evidence check for an already recorded outcome (PR stage, crash recovery)."""
    if outcome is None:
        return _fail("outcome_missing", "no repair outcome recorded", {})
    if outcome.outcome is not RepairOutcomeKind.VERIFIED:
        return _fail("outcome_not_verified", f"repair outcome {outcome.outcome.value}", {})
    return check_evidence(
        run,
        patches,
        tests,
        commit_sha=outcome.verified_commit_sha,
        patch_sha256=outcome.final_patch_sha256,
    )


__all__ = [
    "CLAIMS_VERIFIED",
    "LEGACY_VERIFICATION_POLICY",
    "VERIFICATION_POLICY",
    "BaselineAssessment",
    "EvidenceCheck",
    "assess_baseline",
    "check_evidence",
    "check_outcome_evidence",
]
