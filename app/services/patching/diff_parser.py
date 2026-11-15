"""Strict unified diff parser and exact applier (UNIFIED_DIFF mode).

Accepted: optional ``diff --git a/P b/P`` and ``index ...`` lines, ``--- a/P`` / ``+++ b/P``
(or both without prefixes), hunks ``@@ -l,s +l,s @@`` with lines starting with ``' '``,
``'-'``, ``'+'`` and ``\\ No newline at end of file`` markers.

Rejected: file creation/deletion (``/dev/null``), renames/copies, mode changes, binary
patches, header/path mismatches, wrong hunk line counts, inconsistent new-side line numbers,
unordered or overlapping hunks, hunks without changes, and any context/removed line that
does not match the base file *at the stated position*. There is no fuzz factor and no offset
search: a hunk applies exactly where it says or the patch is rejected.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from app.services.patching.models import FileEdit, PatchRejected, PatchRejectionCode
from app.services.patching.text import Line, dominant_newline, join_lines, split_lines

_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(?: .*)?$")
_GIT_HEADER_RE = re.compile(r"^diff --git (\S+) (\S+)$")
_NO_NEWLINE = "\\ No newline at end of file"
_FORBIDDEN_HEADERS = (
    "new file mode",
    "deleted file mode",
    "old mode",
    "new mode",
    "rename from",
    "rename to",
    "copy from",
    "copy to",
    "similarity index",
    "dissimilarity index",
)

R = PatchRejectionCode


@dataclass(slots=True)
class HunkLine:
    tag: str  # " ", "-", "+"
    text: str
    no_newline: bool = False
    crlf: bool = False  # the diff line itself ended with CRLF


@dataclass(slots=True)
class Hunk:
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: list[HunkLine] = field(default_factory=list)


@dataclass(slots=True)
class FilePatch:
    path: str
    hunks: list[Hunk]


def _strip_path(raw: str, prefix: str) -> str:
    path = raw.split("\t", 1)[0].strip()
    if path == "/dev/null":
        raise PatchRejected(R.UNSUPPORTED_OPERATION, "file creation/deletion is not supported")
    if path.startswith('"'):
        raise PatchRejected(R.DIFF_MALFORMED, "quoted paths are not supported")
    return path[len(prefix) :] if path.startswith(prefix) else path


def parse_unified_diff(text: str) -> list[FilePatch]:
    if "GIT binary patch" in text or re.search(r"^Binary files .* differ$", text, re.M):
        raise PatchRejected(R.BINARY_FILE, "binary patches are not supported")
    raw_lines = text.split("\n")
    crlf_flags = [line.endswith("\r") for line in raw_lines]
    lines = [line.removesuffix("\r") for line in raw_lines]
    while lines and lines[-1] == "":
        lines.pop()
    index = 0
    patches: list[FilePatch] = []
    git_paths: tuple[str, str] | None = None

    def fail(code: PatchRejectionCode, message: str) -> PatchRejected:
        return PatchRejected(code, f"line {index + 1}: {message}")

    while index < len(lines):
        line = lines[index]
        if not line.strip() and not patches:
            index += 1
            continue
        if match := _GIT_HEADER_RE.match(line):
            git_paths = (match.group(1), match.group(2))
            index += 1
            continue
        if line.startswith(_FORBIDDEN_HEADERS):
            raise fail(R.UNSUPPORTED_OPERATION, f"unsupported header: {line[:60]}")
        if line.startswith("index "):
            index += 1
            continue
        if not line.startswith("--- "):
            raise fail(R.DIFF_MALFORMED, f"expected '--- ' file header, got {line[:60]!r}")
        if index + 1 >= len(lines) or not lines[index + 1].startswith("+++ "):
            raise fail(R.DIFF_MALFORMED, "'--- ' header not followed by '+++ '")
        old_raw, new_raw = line[4:], lines[index + 1][4:]
        prefixed = old_raw.startswith("a/") and new_raw.split("\t")[0].strip().startswith("b/")
        old_path = _strip_path(old_raw, "a/" if prefixed else "")
        new_path = _strip_path(new_raw, "b/" if prefixed else "")
        if old_path != new_path:
            raise fail(R.UNSUPPORTED_OPERATION, f"rename {old_path} -> {new_path} is not supported")
        if git_paths is not None:
            expected = (f"a/{old_path}", f"b/{new_path}")
            if git_paths != expected:
                raise fail(R.DIFF_HEADER_MISMATCH, "diff --git paths differ from ---/+++ paths")
            git_paths = None
        index += 2
        hunks: list[Hunk] = []
        while index < len(lines) and lines[index].startswith("@@"):
            match = _HUNK_RE.match(lines[index])
            if not match:
                raise fail(R.DIFF_MALFORMED, f"invalid hunk header {lines[index][:60]!r}")
            hunk = Hunk(
                old_start=int(match.group(1)),
                old_count=int(match.group(2)) if match.group(2) is not None else 1,
                new_start=int(match.group(3)),
                new_count=int(match.group(4)) if match.group(4) is not None else 1,
            )
            index += 1
            old_seen = new_seen = 0
            while old_seen < hunk.old_count or new_seen < hunk.new_count:
                if index >= len(lines):
                    raise fail(R.DIFF_MALFORMED, "hunk ends before its declared line counts")
                body = lines[index]
                tag = body[:1]
                if tag == " ":
                    old_seen += 1
                    new_seen += 1
                elif tag == "-":
                    old_seen += 1
                elif tag == "+":
                    new_seen += 1
                elif body == _NO_NEWLINE and hunk.lines:
                    hunk.lines[-1].no_newline = True
                    index += 1
                    continue
                else:
                    raise fail(R.DIFF_MALFORMED, f"invalid hunk line {body[:60]!r}")
                if old_seen > hunk.old_count or new_seen > hunk.new_count:
                    raise fail(R.DIFF_MALFORMED, "hunk has more lines than its header declares")
                hunk.lines.append(HunkLine(tag, body[1:], crlf=crlf_flags[index]))
                index += 1
            if index < len(lines) and lines[index] == _NO_NEWLINE and hunk.lines:
                hunk.lines[-1].no_newline = True
                index += 1
            if not any(h.tag in "+-" for h in hunk.lines):
                raise fail(R.DIFF_MALFORMED, "hunk contains no changes")
            hunks.append(hunk)
        if not hunks:
            raise fail(R.DIFF_MALFORMED, f"no hunks for {old_path}")
        patches.append(FilePatch(path=old_path, hunks=hunks))
        while index < len(lines) and not lines[index].strip():
            index += 1
    if not patches:
        raise PatchRejected(R.DIFF_MALFORMED, "diff contains no file sections")
    return patches


def apply_file_patch(original: str, patch: FilePatch) -> str:
    """Apply hunks exactly at their stated positions or raise ``diff_context_mismatch``."""
    source = split_lines(original)
    # New lines follow the file's newline style; only a file without any newline (style
    # unknown) takes the style of the diff line itself.
    has_newline = "\n" in original or "\r" in original
    file_newline = dominant_newline(original)
    result: list[Line] = []
    cursor = 0  # index into source (0-based)
    delta = 0
    previous_end = 0
    for number, hunk in enumerate(patch.hunks, start=1):
        start = hunk.old_start if hunk.old_count == 0 else hunk.old_start - 1
        if hunk.old_count > 0 and hunk.old_start < 1:
            raise PatchRejected(R.DIFF_MALFORMED, f"hunk #{number}: invalid start line 0")
        if start < previous_end or start > len(source):
            raise PatchRejected(
                R.DIFF_MALFORMED, f"hunk #{number}: out of order or beyond end of file"
            )
        expected_new_start = (
            hunk.old_start
            + delta
            + (1 if hunk.old_count == 0 else 0)
            - (1 if hunk.new_count == 0 else 0)
        )
        if hunk.new_start != expected_new_start:
            raise PatchRejected(
                R.DIFF_MALFORMED,
                f"hunk #{number}: new start {hunk.new_start} inconsistent "
                f"(expected {expected_new_start})",
            )
        result.extend(source[cursor:start])
        position = start
        for line in hunk.lines:
            if line.tag in " -":
                if position >= len(source) or source[position][0] != line.text:
                    raise PatchRejected(
                        R.DIFF_CONTEXT_MISMATCH,
                        f"hunk #{number}: base line {position + 1} does not match the diff",
                    )
                if line.no_newline and source[position][1] != "":
                    raise PatchRejected(
                        R.DIFF_CONTEXT_MISMATCH,
                        f"hunk #{number}: 'No newline' marker but base line {position + 1} has one",
                    )
                if line.tag == " ":
                    body, ending = source[position]
                    result.append((body, "" if line.no_newline else ending))
                position += 1
            else:
                newline = file_newline if has_newline else ("\r\n" if line.crlf else "\n")
                result.append((line.text, "" if line.no_newline else newline))
        cursor = position
        previous_end = position
        delta += hunk.new_count - hunk.old_count
    result.extend(source[cursor:])
    for _body, ending in result[:-1]:
        if ending == "":
            raise PatchRejected(
                R.DIFF_CONTEXT_MISMATCH, "diff leaves a line without newline before the end of file"
            )
    return join_lines(result)


def build_diff_edits(changes: list[tuple[str, str]], bases: Mapping[str, str]) -> list[FileEdit]:
    """``changes`` = (normalized path, diff text). Each diff must contain exactly one file
    section whose header path equals the declared path."""
    edits: list[FileEdit] = []
    for path, diff in changes:
        if path not in bases:
            raise PatchRejected(R.FILE_NOT_IN_CONTEXT, f"{path} was not provided as editable")
        sections = parse_unified_diff(diff)
        if len(sections) != 1:
            raise PatchRejected(
                R.DIFF_HEADER_MISMATCH, f"{path}: each change must contain exactly one file diff"
            )
        if sections[0].path != path:
            raise PatchRejected(
                R.DIFF_HEADER_MISMATCH,
                f"diff header path {sections[0].path!r} does not match declared path {path!r}",
            )
        edits.append(
            FileEdit(
                path=path, original=bases[path], new=apply_file_patch(bases[path], sections[0])
            )
        )
    return edits
