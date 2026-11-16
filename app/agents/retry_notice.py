"""Neutral retry notice for the ``retry_no_feedback`` strategy (pre-registered, versioned).

In ``retry_no_feedback`` the model gets the same attempt budget as ``retry_with_feedback`` but
nothing about earlier attempts: no patch, outcome, rejection code or test output. From the
second attempt on, the patch prompt's feedback slot holds this fixed notice instead. It
repeats only the generic rules of the ``patch-v2`` feedback header (start from the base
commit, no repeated patch, no test weakening, decline if unsafe) and says that an earlier
attempt was not accepted, which the model could infer from being asked again anyway.

The notice depends only on the attempt number and the budget, so it cannot leak anything
about why an earlier attempt failed. Its text hash is recorded with the experiment.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from string import Template

DEFAULT_RETRY_NOTICE = "retry-neutral-v1"
_VERSION_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


class RetryNoticeNotFoundError(LookupError):
    pass


@dataclass(frozen=True, slots=True)
class RetryNotice:
    version: str
    template: Template
    sha256: str

    def render(self, *, attempt_number: int, max_attempts: int) -> str:
        return self.template.substitute(
            attempt_number=attempt_number,
            max_attempts=max_attempts,
            remaining=max(0, max_attempts - attempt_number),
        )


@lru_cache(maxsize=8)
def load_retry_notice(version: str = DEFAULT_RETRY_NOTICE) -> RetryNotice:
    if not _VERSION_RE.fullmatch(version):
        raise RetryNoticeNotFoundError(f"invalid retry notice version: {version!r}")
    item = resources.files("app.agents.retry_notices").joinpath(f"{version}.md")
    if not item.is_file():
        raise RetryNoticeNotFoundError(f"unknown retry notice version: {version!r}")
    text = item.read_text(encoding="utf-8").replace("\r\n", "\n")
    return RetryNotice(
        version=version,
        template=Template(text),
        sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
    )
