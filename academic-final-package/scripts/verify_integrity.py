"""Read-only integrity check of the experiment archives and the frozen source files.

* every ``SHA256SUMS`` file under ``experiments/`` (format ``<sha256> *<relative path>``);
* ``experiments/final-results/freeze/freeze_manifest.json`` ``files_sha256`` (source, configs,
  prompts frozen before the final experiments);
* ``git`` facts: branch, HEAD, working tree, and the diff of app/scripts/tests/configs since the
  freeze source commit.

Writes ``data/integrity_report.json``. Nothing is modified.

Usage (project root)::

    python academic-final-package/scripts/verify_integrity.py
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

from common import DATA, FINAL, ROOT, rel


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout.strip()


def check_sums(sums: Path) -> dict[str, Any]:
    ok, bad, missing = 0, [], []
    for line in sums.read_text("utf-8").splitlines():
        if not line.strip():
            continue
        digest, name = line.split(maxsplit=1)
        target = sums.parent / name.lstrip("*")
        if not target.is_file():
            missing.append(name)
        elif sha256(target) != digest:
            bad.append(name)
        else:
            ok += 1
    return {"file": rel(sums), "ok": ok, "mismatch": bad, "missing": missing}


def main() -> None:
    sums = sorted((ROOT / "experiments").rglob("SHA256SUMS"))
    results = [check_sums(s) for s in sums]
    manifest = json.loads((FINAL / "freeze" / "freeze_manifest.json").read_text("utf-8"))
    frozen = []
    for name, digest in manifest["files_sha256"].items():
        p = ROOT / name
        frozen.append(
            {"file": name, "exists": p.is_file(), "match": p.is_file() and sha256(p) == digest}
        )
    source_commit = manifest["source_commit"]
    report = {
        "branch": git("branch", "--show-current"),
        "head": git("rev-parse", "HEAD"),
        "status_porcelain": git("status", "--porcelain").splitlines(),
        "freeze_source_commit": source_commit,
        "diff_since_freeze_app_scripts_tests_configs": git(
            "diff",
            "--stat",
            source_commit,
            "HEAD",
            "--",
            "app",
            "scripts",
            "tests",
            "experiments/configs",
        ),
        "working_tree_diff_app_scripts_tests_experiments": git(
            "diff", "--stat", "--", "app", "scripts", "tests", "experiments"
        ),
        "sha256sums_files": len(results),
        "sha256sums_entries_ok": sum(r["ok"] for r in results),
        "sha256sums_mismatch": [r for r in results if r["mismatch"]],
        "sha256sums_missing": [r for r in results if r["missing"]],
        "freeze_manifest_files": len(frozen),
        "freeze_manifest_match": sum(f["match"] for f in frozen),
        "freeze_manifest_problems": [f for f in frozen if not f["match"]],
        "freeze_manifest_passed_flag": manifest.get("passed"),
        "per_sums_file": results,
    }
    (DATA / "integrity_report.json").write_text(
        json.dumps(report, indent=1) + "\n", "utf-8", newline="\n"
    )
    print({k: v for k, v in report.items() if k != "per_sums_file"})


if __name__ == "__main__":
    main()
