"""Canonical unified diff rendering (``difflib``) and patch statistics.

Both patch formats end up as ``FileEdit`` objects; the canonical diff is always rendered from
those, so the stored/applied patch is identical for equivalent changes regardless of how the
model expressed them, and ``git apply`` acts as an independent second check.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Iterable

from app.services.patching.models import FileEdit, PatchStats
from app.services.patching.text import sha256_text

_NO_NEWLINE = "\\ No newline at end of file\n"
_HUNK_RE = re.compile(r"^@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@")


def render_file_diff(edit: FileEdit) -> str:
    before = edit.original.splitlines(keepends=True)
    after = edit.new.splitlines(keepends=True)
    out: list[str] = []
    for index, line in enumerate(
        difflib.unified_diff(before, after, f"a/{edit.path}", f"b/{edit.path}", n=3)
    ):
        # Only the first two lines are file headers. A content line such as "++" renders as
        # "+++" and must not be mistaken for one (found by property-based testing).
        if index < 2:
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
    old_left = new_left = 0  # lines still expected in the current hunk
    for line in diff.splitlines():
        if line.startswith("\\"):
            continue  # "\ No newline at end of file"
        if old_left > 0 or new_left > 0:
            tag = line[:1]
            if tag == "+":
                added += 1
                new_left -= 1
            elif tag == "-":
                removed += 1
                old_left -= 1
            else:
                old_left -= 1
                new_left -= 1
            continue
        match = _HUNK_RE.match(line)
        if match:  # file headers ("---"/"+++") are only ever outside hunks
            old_left = int(match.group(1)) if match.group(1) is not None else 1
            new_left = int(match.group(2)) if match.group(2) is not None else 1
    return PatchStats(
        files_changed=files_changed,
        lines_added=added,
        lines_removed=removed,
        patch_bytes=len(diff.encode("utf-8")),
        patch_sha256=sha256_text(diff),
    )
