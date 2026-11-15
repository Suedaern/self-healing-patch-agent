from __future__ import annotations

import itertools

import pytest

from app.core.exceptions import InvalidStateTransition
from app.domain import state_machine as sm
from app.domain.enums import RunStatus as S

HAPPY_PATH = [
    S.RECEIVED,
    S.VALIDATING,
    S.FETCHING_CONTEXT,
    S.ANALYZING,
    S.PATCH_GENERATED,
    S.PATCH_APPLIED,
    S.TESTING,
    S.VERIFIED,
    S.PR_CREATED,
]

REPAIR_LOOP = [
    S.ANALYZING,
    S.PATCH_GENERATED,
    S.PATCH_APPLIED,
    S.TESTING,
    S.REPAIRING,
    S.PATCH_GENERATED,
    S.REPAIRING,  # invalid patch goes straight back to the agent
    S.PATCH_GENERATED,
    S.PATCH_APPLIED,
    S.TESTING,
    S.VERIFIED,
    S.PR_CREATED,
]


def _walk(path: list[S]) -> None:
    for current, target in itertools.pairwise(path):
        sm.ensure_transition(current, target)


def test_happy_path_is_allowed() -> None:
    _walk(HAPPY_PATH)


def test_repair_loop_is_allowed() -> None:
    _walk(REPAIR_LOOP)


def test_test_verified_repair_loop_is_allowed() -> None:
    # baseline runs during ANALYZING; a failed first attempt goes straight to REPAIRING
    _walk([S.ANALYZING, S.REPAIRING, S.PATCH_GENERATED, S.PATCH_APPLIED, S.TESTING, S.VERIFIED])


def test_verified_is_settled_and_only_reached_from_testing() -> None:
    assert not sm.is_terminal(S.VERIFIED)
    assert sm.is_settled(S.VERIFIED)
    sources = {s for s, targets in sm.ALLOWED_TRANSITIONS.items() if S.VERIFIED in targets}
    assert sources == {S.TESTING}
    assert not sm.can_transition(S.PATCH_APPLIED, S.VERIFIED)  # applied is not verified
    assert not sm.is_retryable(S.VERIFIED)
    assert sm.ALLOWED_TRANSITIONS[S.VERIFIED] == {S.PR_CREATED, S.FAILED, S.CANCELLED}
    assert sm.is_cancellable(S.VERIFIED)


def test_every_status_has_a_rule() -> None:
    assert set(sm.ALLOWED_TRANSITIONS) == set(S)


@pytest.mark.parametrize("terminal", sorted(sm.TERMINAL_STATUSES))
def test_terminal_states_have_no_exits(terminal: S) -> None:
    assert sm.is_terminal(terminal)
    assert sm.ALLOWED_TRANSITIONS[terminal] == frozenset()
    for target in S:
        assert not sm.can_transition(terminal, target)


@pytest.mark.parametrize("status", [s for s in S if s not in sm.TERMINAL_STATUSES])
def test_non_terminal_states_can_fail_and_be_cancelled(status: S) -> None:
    assert sm.can_transition(status, S.FAILED)
    assert sm.can_transition(status, S.CANCELLED)
    assert sm.is_cancellable(status)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (S.RECEIVED, S.PR_CREATED),  # cannot skip the pipeline
        (S.RECEIVED, S.TESTING),
        (S.ANALYZING, S.TESTING),  # cannot test without a patch
        (S.PATCH_GENERATED, S.PR_CREATED),  # never open a PR for an untested patch
        (S.PATCH_APPLIED, S.PR_CREATED),
        (S.TESTING, S.PR_CREATED),  # a PR needs a VERIFIED repair
        (S.PR_CREATED, S.CANCELLED),  # cancelling never touches an opened PR
        (S.TESTING, S.PATCH_APPLIED),
        (S.REPAIRING, S.TESTING),
        (S.PR_CREATED, S.FAILED),
        (S.FAILED, S.RECEIVED),  # retry creates a new run instead
        (S.CANCELLED, S.VALIDATING),
        (S.TESTING, S.TESTING),  # self loops are not transitions
    ],
)
def test_invalid_transitions_are_rejected(current: S, target: S) -> None:
    assert not sm.can_transition(current, target)
    with pytest.raises(InvalidStateTransition):
        sm.ensure_transition(current, target)


def test_pr_can_only_be_reached_from_verified() -> None:
    sources = {s for s, targets in sm.ALLOWED_TRANSITIONS.items() if S.PR_CREATED in targets}
    assert sources == {S.VERIFIED}


def test_unsupported_is_reachable_from_analysis_states() -> None:
    sources = {s for s, targets in sm.ALLOWED_TRANSITIONS.items() if S.UNSUPPORTED in targets}
    assert sources == {S.VALIDATING, S.FETCHING_CONTEXT, S.ANALYZING, S.REPAIRING}


def test_retryable_statuses() -> None:
    assert sm.is_retryable(S.FAILED)
    assert sm.is_retryable(S.UNSUPPORTED)
    assert not sm.is_retryable(S.PR_CREATED)
    assert not sm.is_retryable(S.CANCELLED)
    assert not sm.is_retryable(S.TESTING)


def test_all_states_reachable_from_received() -> None:
    seen = {S.RECEIVED}
    frontier = [S.RECEIVED]
    while frontier:
        for target in sm.ALLOWED_TRANSITIONS[frontier.pop()]:
            if target not in seen:
                seen.add(target)
                frontier.append(target)
    assert seen == set(S)
