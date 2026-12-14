"""Write the package manifests (read-only with respect to the repository, NO model call).

* ``manifests/provenance_manifest.json``: repository state, generator scripts, every
  repository file the package outputs cite as a source (with its current SHA256), and the
  mapping output -> generator.
* ``manifests/sha256_manifest.txt``: SHA256 of every shareable package file
  (``<sha256> *<package-relative path>``), excluding caches and this manifest itself.

Run after every other script. Usage (project root)::

    python academic-final-package/scripts/build_manifests.py
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import subprocess
from pathlib import Path
from typing import Any

from common import DATA, PKG, ROOT, load_json

MANIFESTS = PKG / "manifests"
EXCLUDED_DIRS = {"__pycache__", ".ruff_cache", ".mypy_cache", ".pytest_cache"}
EXCLUDED_SUFFIXES = {".pyc", ".zip"}
PATH_RE = re.compile(r"(?:app|experiments|docs|tests|configs|benchmark)/[\w./\-]+")

GENERATORS = {
    "data/verified_metrics.csv": "scripts/build_data.py",
    "data/verification_checks.json": "scripts/build_data.py",
    "data/figure_data/": "scripts/build_data.py",
    "data/integrity_report.json": "scripts/verify_integrity.py",
    "data/figure_qc.json": "scripts/check_figures.py",
    "data/test_collection_by_file.csv": "pytest --collect-only -m '' (FAZ 9, tests not executed)",
    "data/static_checks.txt": "ruff check / ruff format --check / mypy (FAZ 9)",
    "figures/source/fig0[1-5]*.svg": "scripts/make_diagrams.py",
    "figures/source/fig0[6-9]*.svg, fig1*.svg": "scripts/make_charts.py",
    "figures/selected/*.svg|pdf|png": "scripts/render_figures.py (headless Microsoft Edge)",
    "tables/": "scripts/build_tables.py",
    "appendix/": "scripts/build_appendix.py (agent_logs/README.md written by hand)",
    "*.md (package root), data/data_dictionary.md": "written by hand from the files above",
    "manifests/": "scripts/build_manifests.py",
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def git(*args: str) -> str:
    out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True)
    return out.stdout.strip()


def package_files() -> list[Path]:
    files = []
    for p in sorted(PKG.rglob("*")):
        if not p.is_file() or EXCLUDED_DIRS & set(p.relative_to(PKG).parts):
            continue
        if p.suffix in EXCLUDED_SUFFIXES or p.parent == MANIFESTS:
            continue
        files.append(p)
    return files


def cited_sources() -> set[str]:
    """Repository paths cited as sources inside the package outputs."""
    found: set[str] = set()
    csvs = [DATA / "verified_metrics.csv", *sorted((DATA / "figure_data").glob("*.csv"))]
    for path in csvs:
        with path.open(encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                for key in ("source_file", "source"):
                    found.update(PATH_RE.findall(row.get(key) or ""))
    for tex in sorted((PKG / "tables" / "latex").glob("*.tex")):
        first = tex.read_text(encoding="utf-8").splitlines()[0]
        found.update(PATH_RE.findall(first))
    for name in ("prompts/prompts_index.json", "dto/excerpts_index.json",
                 "security_code/excerpts_index.json"):  # fmt: skip
        for entry in load_json(PKG / "appendix" / name):
            found.add(entry.get("source") or entry["file"])
    for entry in load_json(PKG / "appendix" / "agent_logs" / "agent_logs_index.json"):
        log = load_json(PKG / "appendix" / "agent_logs" / f"{entry['id']}.json")
        found.add(log["source_database"])
    found.add("experiments/final-results/freeze/freeze_manifest.json")
    return {s.rstrip(".,;") for s in found}


def main() -> int:
    MANIFESTS.mkdir(exist_ok=True)
    sources: list[dict[str, Any]] = []
    for src in sorted(cited_sources()):
        path = ROOT / src
        if path.is_file():
            sources.append({"path": src, "sha256": sha256(path), "bytes": path.stat().st_size})
        elif path.is_dir():
            sources.append({"path": src, "sha256": None, "note": "directory"})
        elif any(ch in src for ch in "*"):
            sources.append({"path": src, "sha256": None, "note": "glob pattern"})
        else:
            sources.append({"path": src, "sha256": None, "note": "not found"})
    integrity = load_json(DATA / "integrity_report.json")
    provenance = {
        "package": "academic-final-package",
        "phase": "FAZ 9",
        "date": "2026-12-14",
        "repository": {
            "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
            "head": git("rev-parse", "HEAD"),
            "freeze_source_commit": integrity["freeze_source_commit"],
            "diff_since_freeze_app_scripts_tests_configs": integrity[
                "diff_since_freeze_app_scripts_tests_configs"
            ],
        },
        "archive_integrity": {
            "sha256sums_files": integrity["sha256sums_files"],
            "sha256sums_entries_ok": integrity["sha256sums_entries_ok"],
            "freeze_manifest_match": f"{integrity['freeze_manifest_match']}/"
            f"{integrity['freeze_manifest_files']}",
        },
        "constraints": {
            "llm_calls_made": 0,
            "new_experiments": 0,
            "repository_tracked_changes": integrity[
                "working_tree_diff_app_scripts_tests_experiments"
            ]
            or "none (app, scripts, tests, experiments)",
            "archive_databases_opened": "read-only (mode=ro&immutable=1)",
        },
        "generators": GENERATORS,
        "sources": sources,
        "excluded_from_package": [
            "raw experiment archives",
            "model weights",
            "Docker images",
            "virtual environments",
            "caches (__pycache__, .ruff_cache)",
            "secrets / local configuration",
        ],
    }
    prov_path = MANIFESTS / "provenance_manifest.json"
    prov_path.write_text(
        json.dumps(provenance, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    lines = [f"{sha256(p)} *{p.relative_to(PKG).as_posix()}" for p in package_files()]
    lines.append(f"{sha256(prov_path)} *{prov_path.relative_to(PKG).as_posix()}")
    (MANIFESTS / "sha256_manifest.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8", newline="\n"
    )
    missing = [s["path"] for s in sources if s.get("note") == "not found"]
    print(f"sources: {len(sources)} (not found: {missing}); package files: {len(lines)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
