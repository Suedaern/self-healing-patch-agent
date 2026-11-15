"""Repair branch naming rules.

The prefix is a constant, not a setting: the webhook loop guard and the branch-creation
guard both depend on it, and making it configurable would allow disabling either by accident.
"""

from __future__ import annotations

import re

REPAIR_BRANCH_PREFIX = "self-healing/"

# Conservative subset of git ref rules: no "..", no leading/trailing "/" or ".", no "@{", no
# control characters, spaces, "~^:?*[\".
_SAFE_BRANCH_RE = re.compile(r"^(?!.*\.\.)(?!.*//)(?!.*@\{)[A-Za-z0-9._/-]{1,200}$")


def is_repair_branch(name: str | None) -> bool:
    return name is not None and name.startswith(REPAIR_BRANCH_PREFIX)


def is_safe_branch_name(name: str) -> bool:
    return (
        bool(_SAFE_BRANCH_RE.fullmatch(name))
        and not name.startswith(("/", ".", "-"))
        and not name.endswith(("/", ".", ".lock"))
    )


def repair_branch_name(workflow_run_id: int, attempt_suffix: int | None = None) -> str:
    """``self-healing/fix-<workflow_run_id>`` (optionally ``-<n>`` when the name is taken)."""
    if workflow_run_id < 1:
        raise ValueError("workflow_run_id must be positive")
    name = f"{REPAIR_BRANCH_PREFIX}fix-{workflow_run_id}"
    if attempt_suffix is not None:
        if attempt_suffix < 2:
            raise ValueError("attempt_suffix must be >= 2")
        name = f"{name}-{attempt_suffix}"
    return name
