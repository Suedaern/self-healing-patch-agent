"""Block replacement apply policy ``safe-v2`` (FAZ 8C-1C).

``exact-v1`` (``block_replacement.py``) stays the default and is unchanged. ``safe-v2`` adds
only deterministic, unambiguous steps and extra refusals:

1. **Exact match first.** One occurrence -> applied; several -> ``block_ambiguous``.
2. **Whole-line normalisations, only if there is no exact occurrence**, each accepted only when
   exactly ONE window of the file matches (several -> ``block_ambiguous``):
   a. trailing whitespace ignored on every line (``match = trailing_whitespace``);
   b. a uniform indentation shift: same stripped lines and the same *relative* indentation
      (spaces only); the new block is shifted by the same amount (``match = indentation``).
   No similarity scores, no partial lines, no reordering, no guessing.
3. **Location check:** the matched lines must lie inside the lines the patch model was shown
   (an excerpt view); otherwise ``block_outside_shown_context`` (the model edited code it never
   saw, e.g. a copy of a log line that happens to exist elsewhere).
4. **No-op check after normalisation:** a change that only alters whitespace -> ``no_op_change``.
5. **Syntax check:** a Python file that parsed before the patch must parse after it, otherwise
   ``syntax_error_after_patch`` (no test run is spent on it).
6. Every applied change records its file, line range and match kind.

Path, test-file, workflow, secret, symlink and binary rules are enforced by the validator
before and after this step exactly as before.
"""

from __future__ import annotations

import ast
import itertools
import warnings
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.services.patching.models import (
    BlockReplacementOutput,
    FileEdit,
    PatchRejected,
    PatchRejectionCode,
)
from app.services.patching.text import dominant_newline

APPLY_POLICIES = ("exact-v1", "safe-v2")

__all__ = ["APPLY_POLICIES", "build_block_edits_safe", "check_syntax"]

R = PatchRejectionCode


@dataclass(frozen=True, slots=True)
class _Match:
    start: int  # character offsets in the original
    end: int
    first_line: int  # 1-based, inclusive
    last_line: int
    kind: str
    new: str


def _to_newline(block: str, newline: str) -> str:
    normalized = block.replace("\r\n", "\n")
    return normalized.replace("\n", newline) if newline != "\n" else normalized


def _occurrences(text: str, needle: str) -> list[int]:
    positions: list[int] = []
    start = text.find(needle)
    while start != -1:
        positions.append(start)
        start = text.find(needle, start + 1)
    return positions


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


class _Lines:
    """The original split into lines with character offsets (newline excluded)."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.bodies: list[str] = []
        self.starts: list[int] = []
        self.ends: list[int] = []  # end of the body (before the newline)
        self.next_starts: list[int] = []  # start of the following line
        offset = 0
        for raw in text.splitlines(keepends=True):
            body = raw.rstrip("\r\n")
            self.bodies.append(body)
            self.starts.append(offset)
            self.ends.append(offset + len(body))
            offset += len(raw)
            self.next_starts.append(offset)

    def line_of(self, offset: int) -> int:
        for index, start in enumerate(self.starts):
            if start > offset:
                return index
        return len(self.starts)


def _locate(original: str, old: str, new: str, path: str, number: int) -> _Match:
    lines = _Lines(original)
    found = _occurrences(original, old)
    if len(found) > 1:
        raise PatchRejected(
            R.BLOCK_AMBIGUOUS, f"{path} change #{number}: old_block occurs {len(found)} times"
        )
    if found:
        start = found[0]
        first = lines.line_of(start)
        last = lines.line_of(start + max(0, len(old) - 1))
        return _Match(start, start + len(old), first, last, "exact", new)

    old_lines = old.replace("\r\n", "\n").split("\n")
    trailing_newline = old_lines[-1] == ""
    if trailing_newline:
        old_lines = old_lines[:-1]
    if not old_lines or not any(line.strip() for line in old_lines):
        raise PatchRejected(
            R.BLOCK_NOT_FOUND, f"{path} change #{number}: old_block does not occur in the base file"
        )
    size = len(old_lines)
    windows = range(len(lines.bodies) - size + 1)

    def span(i: int, kind: str, replacement: str) -> _Match:
        end = lines.next_starts[i + size - 1] if trailing_newline else lines.ends[i + size - 1]
        return _Match(lines.starts[i], end, i + 1, i + size, kind, replacement)

    stripped_old = [line.rstrip() for line in old_lines]
    trailing = [
        i for i in windows if [b.rstrip() for b in lines.bodies[i : i + size]] == stripped_old
    ]
    if len(trailing) > 1:
        raise PatchRejected(
            R.BLOCK_AMBIGUOUS,
            f"{path} change #{number}: old_block matches {len(trailing)} places when trailing "
            "whitespace is ignored",
        )
    if trailing:
        return span(trailing[0], "trailing_whitespace", new)

    if any("\t" in line[: _indent(line) + 1] for line in old_lines if line.strip()):
        raise PatchRejected(
            R.BLOCK_NOT_FOUND, f"{path} change #{number}: old_block does not occur in the base file"
        )
    shape = _shape(old_lines)
    shifted = [i for i in windows if _shape(lines.bodies[i : i + size]) == shape]
    if len(shifted) > 1:
        raise PatchRejected(
            R.BLOCK_AMBIGUOUS,
            f"{path} change #{number}: old_block matches {len(shifted)} places with a different "
            "indentation",
        )
    if not shifted:
        raise PatchRejected(
            R.BLOCK_NOT_FOUND, f"{path} change #{number}: old_block does not occur in the base file"
        )
    i = shifted[0]
    delta = _base_indent(lines.bodies[i : i + size]) - _base_indent(old_lines)
    return span(i, "indentation", _shift(new, delta, path, number))


def _base_indent(block: Sequence[str]) -> int:
    return min((_indent(line) for line in block if line.strip()), default=0)


def _shape(block: Sequence[str]) -> list[tuple[int, str]] | None:
    """Relative indentation and content of each line; ``None`` if tabs indent a line."""
    base = _base_indent(block)
    result: list[tuple[int, str]] = []
    for line in block:
        if not line.strip():
            result.append((0, ""))
            continue
        if "\t" in line[: _indent(line) + 1]:
            return None
        result.append((_indent(line) - base, line.strip()))
    return result


def _shift(block: str, delta: int, path: str, number: int) -> str:
    if delta == 0:
        return block
    out: list[str] = []
    for line in block.split("\n"):
        if not line.strip():
            out.append(line)
        elif delta > 0:
            out.append(" " * delta + line)
        elif _indent(line) >= -delta:
            out.append(line[-delta:])
        else:
            raise PatchRejected(
                R.BLOCK_NOT_FOUND,
                f"{path} change #{number}: new_block cannot be re-indented consistently",
            )
    return "\n".join(out)


def _inside(first: int, last: int, ranges: Sequence[tuple[int, int]]) -> bool:
    return all(any(a <= n <= b for a, b in ranges) for n in range(first, last + 1))


def check_syntax(path: str, original: str, updated: str) -> None:
    """A Python file that parsed before the patch must still parse after it."""
    if not path.endswith(".py"):
        return
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            ast.parse(original)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            return  # already broken (e.g. a SYNTAX_ERROR case): nothing to compare against
        try:
            ast.parse(updated)
        except SyntaxError as exc:
            raise PatchRejected(
                R.SYNTAX_ERROR_AFTER_PATCH,
                f"{path}: patched file does not parse ({exc.msg} at line {exc.lineno})",
            ) from exc
        except (ValueError, RecursionError, MemoryError) as exc:
            raise PatchRejected(
                R.SYNTAX_ERROR_AFTER_PATCH, f"{path}: patched file does not parse ({exc})"
            ) from exc


def build_block_edits_safe(
    output: BlockReplacementOutput,
    bases: Mapping[str, str],
    *,
    shown_ranges: Mapping[str, Sequence[tuple[int, int]]] | None = None,
) -> list[FileEdit]:
    grouped: dict[str, list[tuple[str, str]]] = {}
    for change in output.changes:
        path = change.path.strip()
        if path not in bases:
            raise PatchRejected(R.FILE_NOT_IN_CONTEXT, f"{path} was not provided as editable")
        grouped.setdefault(path, []).append((change.old_block, change.new_block))

    edits: list[FileEdit] = []
    for path, changes in grouped.items():
        original = bases[path]
        newline = dominant_newline(original)
        matches: list[tuple[int, _Match]] = []
        for number, (old_raw, new_raw) in enumerate(changes, start=1):
            old = _to_newline(old_raw, newline)
            new = _to_newline(new_raw, newline)
            if old == new:
                raise PatchRejected(
                    R.NO_OP_CHANGE, f"{path} change #{number}: old and new are equal"
                )
            match = _locate(original, old, new, path, number)
            current = original[match.start : match.end]
            if [x.rstrip() for x in match.new.splitlines()] == [
                x.rstrip() for x in current.splitlines()
            ]:
                raise PatchRejected(
                    R.NO_OP_CHANGE, f"{path} change #{number}: only whitespace would change"
                )
            ranges = (shown_ranges or {}).get(path)
            if ranges is not None and not _inside(match.first_line, match.last_line, ranges):
                raise PatchRejected(
                    R.BLOCK_OUTSIDE_SHOWN_CONTEXT,
                    f"{path} change #{number}: matched lines {match.first_line}-"
                    f"{match.last_line} were not shown to the model",
                )
            matches.append((number, match))
        matches.sort(key=lambda item: item[1].start)
        for (_n1, first), (_n2, second) in itertools.pairwise(matches):
            if second.start < first.end:
                raise PatchRejected(R.OVERLAPPING_CHANGES, f"{path}: changes overlap")
        updated = original
        for _number, match in reversed(matches):
            updated = updated[: match.start] + match.new + updated[match.end :]
        check_syntax(path, original, updated)
        records = tuple(
            {
                "change": number,
                "start_line": match.first_line,
                "end_line": match.last_line,
                "match": match.kind,
            }
            for number, match in sorted(matches)
        )
        edits.append(FileEdit(path=path, original=original, new=updated, matches=records))
    return edits
