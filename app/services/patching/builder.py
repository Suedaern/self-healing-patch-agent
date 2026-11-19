"""Turn a schema-valid model output into verified ``FileEdit`` objects (format dispatch).

``policy`` selects the apply policy: ``exact-v1`` (default, unchanged since FAZ 4) or
``safe-v2`` (FAZ 8C-1C, ``safe_apply.py``). Under ``safe-v2`` unified diffs keep their exact
hunk matching and additionally get the post-patch syntax check.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from app.services.patching.block_replacement import build_block_edits
from app.services.patching.diff_parser import build_diff_edits
from app.services.patching.models import (
    BlockReplacementOutput,
    FileEdit,
    PatchOutput,
    UnifiedDiffOutput,
)
from app.services.patching.safe_apply import APPLY_POLICIES, build_block_edits_safe, check_syntax


def build_edits(
    output: PatchOutput,
    bases: Mapping[str, str],
    *,
    policy: str = "exact-v1",
    shown_ranges: Mapping[str, Sequence[tuple[int, int]]] | None = None,
) -> list[FileEdit]:
    if policy not in APPLY_POLICIES:
        raise ValueError(f"unknown apply policy {policy!r}")
    if isinstance(output, BlockReplacementOutput):
        if policy == "safe-v2":
            return build_block_edits_safe(output, bases, shown_ranges=shown_ranges)
        return build_block_edits(output, bases)
    assert isinstance(output, UnifiedDiffOutput)  # noqa: S101 - exhaustive union
    edits = build_diff_edits([(c.path.strip(), c.diff) for c in output.changes], bases)
    if policy == "safe-v2":
        for edit in edits:
            check_syntax(edit.path, edit.original, edit.new)
    return edits
