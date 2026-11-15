"""Line handling shared by block replacement, diff parsing and canonical diff rendering.

A file is modelled as a list of ``(body, ending)`` pairs where ``ending`` is ``"\\r\\n"``,
``"\\n"`` or ``""`` (only possible for the last line). This keeps CRLF files and files without
a final newline byte-exact through every transformation.
"""

from __future__ import annotations

import hashlib

Line = tuple[str, str]


def split_lines(text: str) -> list[Line]:
    lines: list[Line] = []
    for raw in text.splitlines(keepends=True):
        if raw.endswith("\r\n"):
            lines.append((raw[:-2], "\r\n"))
        elif raw.endswith("\n"):
            lines.append((raw[:-1], "\n"))
        elif raw.endswith("\r"):
            lines.append((raw[:-1], "\r"))
        else:
            lines.append((raw, ""))
    return lines


def join_lines(lines: list[Line]) -> str:
    return "".join(body + ending for body, ending in lines)


def dominant_newline(text: str) -> str:
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    return "\r\n" if crlf > lf else "\n"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
