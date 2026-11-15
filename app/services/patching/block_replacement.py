"""BLOCK_REPLACEMENT: deterministic application of (old block -> new block) changes.

Rules (no heuristics):
* every ``old_block`` must occur exactly once in the *original* verified base file
  (overlapping occurrences count, so ``"aa"`` in ``"aaa"`` is ambiguous);
* zero occurrences -> ``block_not_found``; more than one -> ``block_ambiguous``;
* changes to the same file must not overlap; they are applied right-to-left on the original;
* the only normalisation is line endings: blocks are converted to the file's newline style.
"""

from __future__ import annotations

import itertools
from collections.abc import Mapping

from app.services.patching.models import (
    BlockReplacementOutput,
    FileEdit,
    PatchRejected,
    PatchRejectionCode,
)
from app.services.patching.text import dominant_newline


def _occurrences(text: str, needle: str) -> list[int]:
    positions: list[int] = []
    start = text.find(needle)
    while start != -1:
        positions.append(start)
        start = text.find(needle, start + 1)
    return positions


def _to_newline(block: str, newline: str) -> str:
    normalized = block.replace("\r\n", "\n")
    return normalized.replace("\n", newline) if newline != "\n" else normalized


def build_block_edits(output: BlockReplacementOutput, bases: Mapping[str, str]) -> list[FileEdit]:
    """``bases`` maps already policy-checked, normalised paths to verified base content."""
    grouped: dict[str, list[tuple[str, str]]] = {}
    for change in output.changes:
        path = change.path.strip()
        if path not in bases:
            raise PatchRejected(
                PatchRejectionCode.FILE_NOT_IN_CONTEXT, f"{path} was not provided as editable"
            )
        grouped.setdefault(path, []).append((change.old_block, change.new_block))

    edits: list[FileEdit] = []
    for path, changes in grouped.items():
        original = bases[path]
        newline = dominant_newline(original)
        spans: list[tuple[int, int, str]] = []
        for number, (old_raw, new_raw) in enumerate(changes, start=1):
            old = _to_newline(old_raw, newline)
            new = _to_newline(new_raw, newline)
            if old == new:
                raise PatchRejected(
                    PatchRejectionCode.NO_OP_CHANGE,
                    f"{path} change #{number}: old and new are equal",
                )
            found = _occurrences(original, old)
            if not found:
                raise PatchRejected(
                    PatchRejectionCode.BLOCK_NOT_FOUND,
                    f"{path} change #{number}: old_block does not occur in the base file",
                )
            if len(found) > 1:
                raise PatchRejected(
                    PatchRejectionCode.BLOCK_AMBIGUOUS,
                    f"{path} change #{number}: old_block occurs {len(found)} times",
                )
            spans.append((found[0], found[0] + len(old), new))
        spans.sort()
        for (_s1, end1, _n1), (start2, _e2, _n2) in itertools.pairwise(spans):
            if start2 < end1:
                raise PatchRejected(
                    PatchRejectionCode.OVERLAPPING_CHANGES, f"{path}: changes overlap"
                )
        updated = original
        for start, end, new in reversed(spans):
            updated = updated[:start] + new + updated[end:]
        edits.append(FileEdit(path=path, original=original, new=updated))
    return edits
