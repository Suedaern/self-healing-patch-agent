"""Canonical unified diff rendering (``difflib``) and patch statistics.

Both patch formats end up as ``FileEdit`` objects; the canonical diff is always rendered from
those, so the stored/applied patch is identical for equivalent changes regardless of how the
model expressed them, and ``git apply`` acts as an independent second check.
"""

from __future__ import annotations

import difflib
from collections.abc import Iterable

from app.services.patching.models import FileEdit, PatchStats
from app.services.patching.text import sha256_text

_NO_NEWLINE = "\\ No newline at end of file\n"


def render_file_diff(edit: FileEdit) -> str:
    before = edit.original.splitlines(keepends=True)
    after = edit.new.splitlines(keepends=True)
    out: list[str] = []
    for line in difflib.unified_diff(before, after, f"a/{edit.path}", f"b/{edit.path}", n=3):
        if line.startswith(("---", "+++")):
            out.append(line if line.endswith("\n") else line + "\n")
            continue
        if line.endswith("\n"):
            out.append(line)
        else:  # last line of a file without trailing newline
            out.append(line + "\n" + _NO_NEWLINE)
    return "".join(out)


def render_unified_diff(edits: Iterable[FileEdit]) -> str:
    return "".join(render_file_diff(edit) for edit in sorted(edits, key=lambda e: e.path))


def diff_stats(diff: str, files_changed: int) -> PatchStats:
    added = removed = 0
    for line in diff.splitlines():
        if line.startswith(("+++", "---")):
            continue
        if line.startswith("+"):
            added += 1
        elif line.startswith("-"):
            removed += 1
    return PatchStats(
        files_changed=files_changed,
        lines_added=added,
        lines_removed=removed,
        patch_bytes=len(diff.encode("utf-8")),
        patch_sha256=sha256_text(diff),
    )
