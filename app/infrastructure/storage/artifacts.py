"""Per-run artifact storage on the local filesystem (structured logs, later patches/reports).

Paths are built only from validated identifiers and checked to stay inside the root.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

_RUN_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")


class ArtifactPathError(ValueError):
    pass


class ArtifactStore:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()

    def path_for(self, run_id: str, name: str) -> Path:
        if not _RUN_ID_RE.fullmatch(run_id):
            raise ArtifactPathError(f"invalid run id: {run_id!r}")
        if not _NAME_RE.fullmatch(name) or ".." in name:
            raise ArtifactPathError(f"invalid artifact name: {name!r}")
        path = (self.root / run_id / name).resolve()
        if not path.is_relative_to(self.root):
            raise ArtifactPathError("artifact path escapes the artifact root")
        return path

    def write_json(self, run_id: str, name: str, data: Any) -> Path:
        path = self.path_for(run_id, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Atomic replace: readers never see a half-written file.
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2, default=str)
            Path(tmp).replace(path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return path

    def read_json(self, run_id: str, name: str) -> Any:
        with self.path_for(run_id, name).open(encoding="utf-8") as handle:
            return json.load(handle)

    def exists(self, run_id: str, name: str) -> bool:
        return self.path_for(run_id, name).is_file()
