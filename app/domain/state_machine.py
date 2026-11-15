"""Explicit transition rules for the repair run lifecycle.

This module is the single source of truth for which status changes are legal. It is pure
(no I/O) so that both the services and the tests can rely on it directly.
"""

from __future__ import annotations

from collections.abc import Mapping

from app.core.exceptions import InvalidStateTransition
from app.domain.enums import RunStatus

S = RunStatus

TERMINAL_STATUSES: frozenset[RunStatus] = frozenset(
    {S.PR_CREATED, S.FAILED, S.UNSUPPORTED, S.CANCELLED}
)

# "Settled" but not terminal: the repair is verified and the run may rest here (PR creation
# disabled, or waiting for reconciliation with GitHub). Crash recovery never fails such runs.
SETTLED_STATUSES: frozenset[RunStatus] = frozenset({S.VERIFIED})

# Statuses from which the user may request a new run (``POST /runs/{id}/retry``).
RETRYABLE_STATUSES: frozenset[RunStatus] = frozenset({S.FAILED, S.UNSUPPORTED})

# Every non-terminal status may additionally move to FAILED (unexpected error) or
# CANCELLED (user request); those edges are added below instead of repeated per row.
_FORWARD_TRANSITIONS: Mapping[RunStatus, frozenset[RunStatus]] = {
    S.RECEIVED: frozenset({S.VALIDATING}),
    S.VALIDATING: frozenset({S.FETCHING_CONTEXT, S.UNSUPPORTED}),
    S.FETCHING_CONTEXT: frozenset({S.ANALYZING, S.UNSUPPORTED}),
    # REPAIRING: the first patch attempt produced no usable patch (invalid output) -> retry.
    S.ANALYZING: frozenset({S.PATCH_GENERATED, S.UNSUPPORTED, S.REPAIRING}),
    # A generated patch that fails validation / git apply goes back to the agent.
    S.PATCH_GENERATED: frozenset({S.PATCH_APPLIED, S.REPAIRING}),
    S.PATCH_APPLIED: frozenset({S.TESTING}),
    # VERIFIED: tests confirm the repair. A PR can only be opened for a verified repair.
    S.TESTING: frozenset({S.VERIFIED, S.REPAIRING}),
    # The agent may declare the failure unfixable after seeing test feedback.
    S.REPAIRING: frozenset({S.PATCH_GENERATED, S.UNSUPPORTED}),
    # PR publication (phase 6); FAILED = permanent publication failure, CANCELLED = user.
    S.VERIFIED: frozenset({S.PR_CREATED}),
}

ALLOWED_TRANSITIONS: Mapping[RunStatus, frozenset[RunStatus]] = {
    status: (
        frozenset()
        if status in TERMINAL_STATUSES
        else _FORWARD_TRANSITIONS[status] | {S.FAILED, S.CANCELLED}
    )
    for status in RunStatus
}


def is_terminal(status: RunStatus) -> bool:
    return status in TERMINAL_STATUSES


def is_settled(status: RunStatus) -> bool:
    return status in SETTLED_STATUSES


def can_transition(current: RunStatus, target: RunStatus) -> bool:
    return target in ALLOWED_TRANSITIONS[current]


def ensure_transition(current: RunStatus, target: RunStatus) -> None:
    """Raise ``InvalidStateTransition`` if ``current -> target`` is not allowed."""
    if not can_transition(current, target):
        raise InvalidStateTransition(f"transition {current} -> {target} is not allowed")


def is_cancellable(status: RunStatus) -> bool:
    return can_transition(status, S.CANCELLED)


def is_retryable(status: RunStatus) -> bool:
    return status in RETRYABLE_STATUSES
