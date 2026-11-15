"""Helpers shared by pipeline stages: guarded transitions and typed stage failures."""

from __future__ import annotations

import logging

from app.core.exceptions import ConflictError
from app.core.security import redact_secrets
from app.domain import state_machine
from app.domain.enums import RunStatus
from app.domain.models import RunUpdate
from app.services.run_service import RunService

logger = logging.getLogger(__name__)


class RunNoLongerActive(Exception):  # noqa: N818 - control-flow signal, not an error
    """The run was cancelled (or otherwise finished) concurrently; stop quietly."""


class PipelineStageError(Exception):
    """A stage failed in an expected way; ``code`` becomes the failure-reason prefix."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def advance(
    runs: RunService, run_id: str, target: RunStatus, *, changes: RunUpdate | None = None
) -> None:
    """Transition or raise ``RunNoLongerActive`` if the run became terminal meanwhile."""
    try:
        runs.transition(run_id, target, changes=changes)
    except ConflictError as exc:
        if state_machine.is_terminal(runs.get_run(run_id).status):
            raise RunNoLongerActive from exc
        raise


def ensure_active(runs: RunService, run_id: str) -> None:
    if state_machine.is_terminal(runs.get_run(run_id).status):
        raise RunNoLongerActive


def finish(
    runs: RunService,
    run_id: str,
    target: RunStatus,
    reason: str,
    *,
    changes: RunUpdate | None = None,
) -> None:
    """Move to a terminal status unless the run is already terminal (never overrides)."""
    reason = redact_secrets(reason)[:1000]
    try:
        runs.transition(run_id, target, reason=reason, changes=changes)
    except ConflictError:
        logger.info(
            "run already finished; not overriding",
            extra={"run_id": run_id, "wanted": target.value, "reason": reason},
        )
