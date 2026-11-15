"""Versioned prompt templates.

Each version is a directory (e.g. ``analysis-v1``) with ``system.md``, ``user.md`` and
``repair.md`` plus optional extra templates (e.g. ``format_unified_diff.md``). Templates use
``string.Template`` placeholders (``$name``): substitution is plain text replacement, so values
(logs, code) can never execute or expand further. A content hash over all files of a version
is recorded with every LLM step, so an edited template is detectable even if the version name
was not bumped.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources
from string import Template

_VERSION_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_FILES = ("system.md", "user.md", "repair.md")
_SEPARATOR = b"\x00"


class PromptNotFoundError(LookupError):
    pass


@dataclass(frozen=True, slots=True)
class PromptTemplates:
    version: str
    system: Template
    user: Template
    repair: Template
    sha256: str
    extras: Mapping[str, Template] = field(default_factory=dict)

    def named(self, name: str) -> Template:
        """Additional template of this version (e.g. format-specific instructions)."""
        try:
            return self.extras[name]
        except KeyError as exc:
            raise PromptNotFoundError(f"prompt version {self.version!r} has no {name}.md") from exc


@lru_cache(maxsize=16)
def load_prompts(version: str) -> PromptTemplates:
    if not _VERSION_RE.fullmatch(version):
        raise PromptNotFoundError(f"invalid prompt version: {version!r}")
    folder = resources.files(__package__).joinpath(version)
    if not folder.is_dir():
        raise PromptNotFoundError(f"unknown prompt version: {version!r}")
    extra_names = sorted(
        item.name
        for item in folder.iterdir()
        if item.is_file() and item.name.endswith(".md") and item.name not in _FILES
    )
    texts: dict[str, str] = {}
    digest = hashlib.sha256()
    # Required files first, then extras sorted: the hash is stable and covers every file.
    for name in (*_FILES, *extra_names):
        item = folder.joinpath(name)
        if not item.is_file():
            raise PromptNotFoundError(f"prompt version {version!r} is missing {name}")
        text = item.read_text(encoding="utf-8").replace("\r\n", "\n")
        texts[name] = text
        digest.update(name.encode() + _SEPARATOR + text.encode("utf-8") + _SEPARATOR)
    return PromptTemplates(
        version=version,
        system=Template(texts["system.md"]),
        user=Template(texts["user.md"]),
        repair=Template(texts["repair.md"]),
        sha256=digest.hexdigest(),
        extras={name.removesuffix(".md"): Template(texts[name]) for name in extra_names},
    )


def available_versions() -> list[str]:
    root = resources.files(__package__)
    return sorted(p.name for p in root.iterdir() if p.is_dir() and _VERSION_RE.fullmatch(p.name))
