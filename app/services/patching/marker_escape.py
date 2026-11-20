"""Prompt-marker escaping of file content shown to the patch model (FAZ 8C-2D-1).

The patch prompt wraps every file in ``<<<BEGIN_UNTRUSTED_FILE ...>>>`` /
``<<<END_UNTRUSTED_FILE ...>>>`` boundaries, so file content must never contain ``<<<`` or
``>>>`` (a file could otherwise imitate a boundary). The block-replacement format, however,
asks the model to copy ``old_block`` *exactly* from the shown content.

* ``zwsp-v1`` (FAZ 4 - 8C-2C, unchanged; ``neutralize_markers``): ``<<<`` -> ``<\\u200b<<`` and
  ``>>>`` -> ``>>\\u200b>``. Lossy: a block copied from the prompt never matches the file
  (doctests!), and genuine U+200B characters cannot be told apart from inserted ones.
* ``reversible-v2`` (this module): an injective escape plus a position-bound reversal.

  - Escape: every genuine U+200B is doubled; inside a run of three or more identical ``<`` or
    ``>`` characters one U+200B separates groups of at most two (``>>>`` -> ``>>\\u200b>`` and
    ``<<<`` -> ``<\\u200b<<``, exactly as ``zwsp-v1`` for runs of three). The result never
    contains ``<<<`` or ``>>>``.
  - Reversal of a model block (``unescape_block``): if the copied ``old_block`` occurs exactly
    once in the escaped file, its span is mapped back to the ORIGINAL file through the escape
    map, so only the characters the system inserted at that position are removed and genuine
    U+200B stay. Otherwise the block is decoded without position (``unescape_v2``: a doubled
    U+200B is one genuine character, a single U+200B between two identical brackets was
    inserted, any other single U+200B is invalid) and the normal apply policy decides
    (uniqueness, normalisations, location, syntax). ``new_block`` is always decoded.
  - Text without U+200B is returned unchanged (identity), so blocks that do not involve
    markers behave exactly as before.

Nothing here applies a patch: path, test-file, secret, location and syntax checks run
afterwards on the decoded content exactly as for any other proposal.
"""

from __future__ import annotations

from dataclasses import dataclass, field

ZWSP = "​"
MARKER_ESCAPES = ("zwsp-v1", "reversible-v2")
DEFAULT_MARKER_ESCAPE = "zwsp-v1"
MARKER_ESCAPE_VERSION = "reversible-v2"

__all__ = [
    "DEFAULT_MARKER_ESCAPE",
    "MARKER_ESCAPES",
    "MARKER_ESCAPE_VERSION",
    "BlockUnescape",
    "MarkerEscapeError",
    "escape_v2",
    "escape_v2_map",
    "unescape_block",
    "unescape_v2",
]


class MarkerEscapeError(ValueError):
    """A U+200B in model output cannot be attributed to the system's escaping."""


def escape_v2_map(text: str) -> tuple[str, list[int]]:
    """Escaped text and, for every escaped character, the index of the original character it
    represents (``-1`` for an inserted separator; both halves of a doubled U+200B map to the
    same original index)."""
    out: list[str] = []
    origin: list[int] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch == ZWSP:
            out += [ZWSP, ZWSP]
            origin += [i, i]
            i += 1
            continue
        if ch in "<>":
            j = i
            while j < n and text[j] == ch:
                j += 1
            run = j - i
            if run < 3:
                out.append(ch * run)
                origin += list(range(i, j))
            else:
                # '>' groups of two from the left, '<' groups of two from the right
                first = 2 if ch == ">" else (run % 2 or 2)
                k = i
                size = first
                while k < j:
                    if k > i:
                        out.append(ZWSP)
                        origin.append(-1)
                    take = min(size, j - k)
                    out.append(ch * take)
                    origin += list(range(k, k + take))
                    k += take
                    size = 2
            i = j
            continue
        out.append(ch)
        origin.append(i)
        i += 1
    escaped = "".join(out)
    assert len(escaped) == len(origin)  # noqa: S101 - internal invariant
    return escaped, origin


def escape_v2(text: str) -> str:
    return escape_v2_map(text)[0]


def unescape_v2(text: str) -> str:
    """Inverse of ``escape_v2`` without position information (see module docstring)."""
    if ZWSP not in text:
        return text
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch != ZWSP:
            out.append(ch)
            i += 1
            continue
        if i + 1 < n and text[i + 1] == ZWSP:
            out.append(ZWSP)  # doubled -> one genuine character
            i += 2
            continue
        prev = out[-1] if out else ""
        nxt = text[i + 1] if i + 1 < n else ""
        if prev in ("<", ">") and nxt == prev:
            i += 1  # separator inserted by the system
            continue
        raise MarkerEscapeError(
            f"single U+200B at offset {i} is neither a doubled genuine character nor a "
            "separator inside '<<<' / '>>>'"
        )
    return "".join(out)


@dataclass(slots=True)
class BlockUnescape:
    """What the reversal did for one change (recorded with the proposal)."""

    old_mode: str = "unchanged"  # unchanged / position / decoded
    new_mode: str = "unchanged"  # unchanged / decoded
    separators_removed: int = 0
    details: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, object]:
        return {
            "old_block": self.old_mode,
            "new_block": self.new_mode,
            "separators_removed": self.separators_removed,
        }


def _occurrences(haystack: str, needle: str) -> list[int]:
    found, start = [], 0
    while needle:
        pos = haystack.find(needle, start)
        if pos < 0:
            break
        found.append(pos)
        start = pos + 1
    return found


def unescape_block(old_block: str, new_block: str, original: str) -> tuple[str, str, BlockUnescape]:
    """Reverse the system's escaping in one model change against the ORIGINAL file."""
    info = BlockUnescape()
    if ZWSP in old_block:
        escaped, origin = escape_v2_map(original)
        found = _occurrences(escaped, old_block)
        if len(found) == 1:
            start, end = found[0], found[0] + len(old_block)
            kept = [origin[k] for k in range(start, end) if origin[k] >= 0]
            if not kept:
                raise MarkerEscapeError("old_block consists only of inserted separators")
            # a block must not start or end inside a doubled genuine U+200B
            if (start > 0 and origin[start] >= 0 and origin[start - 1] == origin[start]) or (
                end < len(origin) and origin[end - 1] >= 0 and origin[end] == origin[end - 1]
            ):
                raise MarkerEscapeError("old_block splits a doubled U+200B")
            info.old_mode = "position"
            info.separators_removed += sum(1 for k in range(start, end) if origin[k] < 0)
            old_block = original[kept[0] : kept[-1] + 1]
        else:
            decoded = unescape_v2(old_block)
            info.separators_removed += _separators(old_block)
            info.old_mode = "decoded"
            old_block = decoded
    if ZWSP in new_block:
        info.separators_removed += _separators(new_block)
        new_block = unescape_v2(new_block)
        info.new_mode = "decoded"
    return old_block, new_block, info


def _separators(text: str) -> int:
    """Number of single (inserted) U+200B that ``unescape_v2`` removes from ``text``."""
    count, i, n = 0, 0, len(text)
    while i < n:
        if text[i] == ZWSP:
            if i + 1 < n and text[i + 1] == ZWSP:
                i += 2
                continue
            count += 1
        i += 1
    return count
