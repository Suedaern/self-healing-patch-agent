"""Turn a schema-valid model output into verified ``FileEdit`` objects (format dispatch)."""

from __future__ import annotations

from collections.abc import Mapping

from app.services.patching.block_replacement import build_block_edits
from app.services.patching.diff_parser import build_diff_edits
from app.services.patching.models import (
    BlockReplacementOutput,
    FileEdit,
    PatchOutput,
    UnifiedDiffOutput,
)


def build_edits(output: PatchOutput, bases: Mapping[str, str]) -> list[FileEdit]:
    if isinstance(output, BlockReplacementOutput):
        return build_block_edits(output, bases)
    assert isinstance(output, UnifiedDiffOutput)  # noqa: S101 - exhaustive union
    return build_diff_edits([(c.path.strip(), c.diff) for c in output.changes], bases)
