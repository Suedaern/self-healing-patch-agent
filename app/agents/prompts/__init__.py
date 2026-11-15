"""Versioned prompt templates.

Each version is a directory (e.g. ``analysis-v1``) with ``system.md``, ``user.md`` and
``repair.md``. Templates use ``string.Template`` placeholders (``$name``): substitution is
plain text replacement, so values (logs, code) can never execute or expand further.
A content hash of the three files is recorded with every analysis, so an edited template
is detectable even if the version name was not bumped.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from string import Template

_VERSION_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_FILES = ("system.md", "user.md", "repair.md")


class PromptNotFoundError(LookupError):
    pass


@dataclass(frozen=True, slots=True)
class PromptTemplates:
    version: str
    system: Template
    user: Template
    repair: Template
    sha256: str


@lru_cache(maxsize=16)
def load_prompts(version: str) -> PromptTemplates:
    if not _VERSION_RE.fullmatch(version):
        raise PromptNotFoundError(f"invalid prompt version: {version!r}")
    folder = resources.files(__package__).joinpath(version)
    if not folder.is_dir():
        raise PromptNotFoundError(f"unknown prompt version: {version!r}")
    texts: dict[str, str] = {}
    digest = hashlib.sha256()
    for name in _FILES:
        item = folder.joinpath(name)
        if not item.is_file():
            raise PromptNotFoundError(f"prompt version {version!r} is missing {name}")
        text = item.read_text(encoding="utf-8").replace("\r\n", "\n")
        texts[name] = text
        digest.update(name.encode() + b"\0" + text.encode("utf-8") + b"\0")
    return PromptTemplates(
        version=version,
        system=Template(texts["system.md"]),
        user=Template(texts["user.md"]),
        repair=Template(texts["repair.md"]),
        sha256=digest.hexdigest(),
    )


def available_versions() -> list[str]:
    root = resources.files(__package__)
    return sorted(p.name for p in root.iterdir() if p.is_dir() and _VERSION_RE.fullmatch(p.name))
