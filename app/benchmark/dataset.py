"""Benchmark cases: schema, loading, structural validation and integrity hashing.

Layout (``benchmark/<version>/``)::

    manifest.json            name, version, per-case sha256 + snapshot commit (generated)
    cases/<case_id>/
        case.yaml            metadata (authored): category, family, targets, source, ...
        repo/...             the buggy repository snapshot (the ONLY input of the agent)
        reference/...        reference fix: full content of changed files (evaluation only)
        ci.log               CI log of the failing run (generated from a real run, or authored)

Integrity: every case directory is hashed (paths + file contents); the manifest records the
hashes and the benchmark hash is the hash of the manifest. Loading verifies all of them, so a
case cannot change silently during or between experiments. The reference fix and the
evaluation metadata never reach the agent: only ``repo/`` and ``ci.log`` are used to build the
run (see ``app.benchmark.executor``).
"""

from __future__ import annotations

import ast
import difflib
import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.core.file_policy import UnsafePathError, normalize_repo_path
from app.domain.enums import ErrorType

SCHEMA_VERSION = 1
MANIFEST = "manifest.json"
_CASE_ID_RE = r"^[a-z0-9][a-z0-9-]{2,63}$"
_TEST_FILE_RE = re.compile(r"(^|/)test_[^/]+\.py$|_test\.py$")
_MAX_FILE_BYTES = 200_000
NEAR_DUPLICATE_THRESHOLD = 0.85
_NEAR_DUPLICATE_MAX_CHARS = 10_000


class BenchmarkError(ValueError):
    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems[:10]) + (" ..." if len(problems) > 10 else ""))
        self.problems = problems


class SourceInfo(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    type: Literal["synthetic", "open_source"]
    author: str = Field(min_length=1)
    license: str = Field(min_length=1)
    url: str | None = None
    derived_from: str | None = None
    commit: str | None = None

    @model_validator(mode="after")
    def _open_source_provenance(self) -> SourceInfo:
        if self.type == "open_source" and not (self.url and self.commit):
            raise ValueError("open_source cases need url, license and the upstream commit")
        return self


class SnapshotInfo(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    repository: str = Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class EnvironmentInfo(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    python: str
    test_runner_image: str
    requirements_file: str | None = None


class CaseMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: str = Field(pattern=_CASE_ID_RE)
    title: str = Field(min_length=3, max_length=200)
    category: ErrorType
    supported: bool
    difficulty: Literal["easy", "medium", "hard"]
    family: str = Field(pattern=r"^[a-z0-9_]+\.[a-z0-9_]+$")
    description: str = Field(min_length=10)
    expected_behavior: str = Field(min_length=5)
    target_tests: list[str] = Field(min_length=1)
    expected_baseline: Literal["FAILED", "COLLECTION_ERROR", "INSTALL_FAILED", "PASSED"]
    snapshot: SnapshotInfo
    source: SourceInfo
    environment: EnvironmentInfo
    ci_log: Literal["generated", "authored"]
    out_of_scope_reason: str | None = None
    acceptable_outcomes: list[str] | None = None

    @model_validator(mode="after")
    def _scope(self) -> CaseMetadata:
        if self.supported and self.category is ErrorType.UNKNOWN:
            raise ValueError("supported cases need a supported category")
        if not self.supported and not self.out_of_scope_reason:
            raise ValueError("unsupported cases need out_of_scope_reason")
        return self


@dataclass(frozen=True, slots=True)
class BenchmarkCase:
    meta: CaseMetadata
    directory: Path
    repo_files: dict[str, str]
    reference_files: dict[str, str]
    ci_log: str | None
    sha256: str
    commit_sha: str | None = None  # from the manifest

    @property
    def case_id(self) -> str:
        return self.meta.case_id

    def fixed_files(self) -> dict[str, str]:
        """Repository with the reference fix applied (evaluation only, never shown to agents)."""
        return {**self.repo_files, **self.reference_files}


@dataclass(frozen=True, slots=True)
class Benchmark:
    name: str
    version: str
    root: Path
    cases: list[BenchmarkCase]
    sha256: str
    warnings: list[str] = field(default_factory=list)

    def by_id(self) -> dict[str, BenchmarkCase]:
        return {c.case_id: c for c in self.cases}


# ------------------------------------------------------------------ hashing
def case_tree_sha256(directory: Path) -> str:
    """Hash of every file of a case (relative path + content), independent of the OS."""
    digest = hashlib.sha256()
    for path in sorted(p for p in directory.rglob("*") if p.is_file()):
        if "__pycache__" in path.parts:
            continue
        rel = path.relative_to(directory).as_posix()
        digest.update(rel.encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def canonical_json(data: Any) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


# ------------------------------------------------------------------ loading
def _read_tree(root: Path) -> dict[str, str]:
    files: dict[str, str] = {}
    if not root.is_dir():
        return files
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        if "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        rel = path.relative_to(root).as_posix()
        data = path.read_bytes()
        if len(data) > _MAX_FILE_BYTES:
            raise BenchmarkError([f"{rel}: file too large"])
        if b"\r\n" in data:
            raise BenchmarkError([f"{rel}: CRLF line endings are not allowed"])
        files[rel] = data.decode("utf-8")
    return files


def load_case(directory: Path, *, commit_sha: str | None = None) -> BenchmarkCase:
    meta_path = directory / "case.yaml"
    if not meta_path.is_file():
        raise BenchmarkError([f"{directory.name}: case.yaml missing"])
    try:
        raw = yaml.safe_load(meta_path.read_bytes().decode("utf-8"))
        meta = CaseMetadata.model_validate(raw)
    except (yaml.YAMLError, ValidationError, UnicodeDecodeError) as exc:
        raise BenchmarkError([f"{directory.name}: invalid case.yaml: {exc}"]) from exc
    log_path = directory / "ci.log"
    return BenchmarkCase(
        meta=meta,
        directory=directory,
        repo_files=_read_tree(directory / "repo"),
        reference_files=_read_tree(directory / "reference"),
        ci_log=log_path.read_bytes().decode("utf-8") if log_path.is_file() else None,
        sha256=case_tree_sha256(directory),
        commit_sha=commit_sha,
    )


def validate_case(case: BenchmarkCase, *, require_log: bool = True) -> list[str]:
    """Structural checks that need no execution."""
    problems: list[str] = []
    cid = case.case_id
    if case.directory.name != cid:
        problems.append(f"{cid}: directory name {case.directory.name!r} differs from case_id")
    if not case.repo_files:
        problems.append(f"{cid}: repo/ is empty")
    for rel in [*case.repo_files, *case.reference_files]:
        try:
            normalize_repo_path(rel)
        except UnsafePathError:
            problems.append(f"{cid}: unsafe path {rel!r}")
    tests = [p for p in case.repo_files if _TEST_FILE_RE.search(p)]
    if not tests:
        problems.append(f"{cid}: repo has no test files")
    for nodeid in case.meta.target_tests:
        if not _target_test_exists(case.repo_files, nodeid):
            problems.append(f"{cid}: target test {nodeid} not found")
    for rel, content in case.reference_files.items():
        if rel not in case.repo_files:
            problems.append(f"{cid}: reference creates new file {rel} (only edits are allowed)")
        elif content == case.repo_files[rel]:
            problems.append(f"{cid}: reference file {rel} is identical to the buggy file")
        if _TEST_FILE_RE.search(rel):
            problems.append(f"{cid}: reference modifies test file {rel} (forbidden by policy)")
    if case.meta.supported and not case.reference_files:
        problems.append(f"{cid}: supported case without a reference fix")
    if case.meta.expected_baseline == "INSTALL_FAILED":
        req = case.meta.environment.requirements_file
        if not req or req not in case.repo_files:
            problems.append(f"{cid}: INSTALL_FAILED case without its requirements file")
    if require_log and not case.ci_log:
        problems.append(f"{cid}: ci.log missing (run scripts/build_benchmark.py)")
    if case.meta.ci_log == "authored" and not case.ci_log:
        problems.append(f"{cid}: authored ci.log missing")
    return problems


def _target_test_exists(files: dict[str, str], nodeid: str) -> bool:
    """``path::test`` (top-level function) or ``path::Class::test`` (method of a test class,
    FAZ 8C-2A); the test may be sync or async."""
    path, _, rest = nodeid.partition("::")
    body = files.get(path)
    if body is None or not rest:
        return False
    parts = rest.split("::")
    if len(parts) == 1:
        return re.search(rf"^(async )?def {re.escape(parts[0])}\(", body, re.MULTILINE) is not None
    if len(parts) != 2:
        return False
    cls, name = parts
    try:
        tree = ast.parse(body)
    except (SyntaxError, ValueError):
        return False
    return any(
        isinstance(node, ast.ClassDef)
        and node.name == cls
        and any(
            isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef) and item.name == name
            for item in node.body
        )
        for node in tree.body
    )


def _source_text(case: BenchmarkCase) -> str:
    """Non-test source with identifiers and literals collapsed (for near-duplicate checks)."""
    parts = [c for p, c in sorted(case.repo_files.items()) if not _TEST_FILE_RE.search(p)]
    return re.sub(r"\s+", " ", "\n".join(parts))


def _source_lines(case: BenchmarkCase) -> str:
    """Non-test source, one stripped non-empty line per line (for the line-level comparison)."""
    parts = [c for p, c in sorted(case.repo_files.items()) if not _TEST_FILE_RE.search(p)]
    return "\n".join(line.strip() for part in parts for line in part.splitlines() if line.strip())


def _line_dice(a: str, b: str) -> float:
    """Dice coefficient of the two texts' line multisets (linear time)."""
    left, right = Counter(a.splitlines()), Counter(b.splitlines())
    total = sum(left.values()) + sum(right.values())
    return 2 * sum((left & right).values()) / total if total else 1.0


def near_duplicates(
    cases: list[BenchmarkCase], threshold: float = NEAR_DUPLICATE_THRESHOLD
) -> list[tuple[str, str, float]]:
    """Pairs of cases whose non-test sources are near-identical (warnings only).

    Character-level ``SequenceMatcher`` is quadratic: for real-project snapshots (hundreds of
    kilobytes) it does not finish. Above ``_NEAR_DUPLICATE_MAX_CHARS`` the similarity is the
    Dice coefficient of the line multisets instead (sources keep their line structure here).
    The small synthetic cases of benchmark v1 are below the limit, so their result is unchanged.
    """
    texts = {c.case_id: _source_text(c) for c in cases}
    lines = {c.case_id: _source_lines(c) for c in cases}
    ids = sorted(texts)
    pairs = []
    for i, a in enumerate(ids):
        for b in ids[i + 1 :]:
            if max(len(texts[a]), len(texts[b])) > _NEAR_DUPLICATE_MAX_CHARS:
                ratio = _line_dice(lines[a], lines[b])
                if ratio >= threshold:
                    pairs.append((a, b, round(ratio, 3)))
                continue
            matcher = difflib.SequenceMatcher(None, texts[a], texts[b], autojunk=False)
            if matcher.quick_ratio() < threshold:
                continue
            ratio = matcher.ratio()
            if ratio >= threshold:
                pairs.append((a, b, round(ratio, 3)))
    return pairs


def validate_cases(cases: list[BenchmarkCase], *, require_log: bool = True) -> list[str]:
    problems: list[str] = []
    seen: dict[str, str] = {}
    families: dict[str, str] = {}
    for case in cases:
        if case.case_id in seen:
            problems.append(f"duplicate case_id {case.case_id}")
        seen[case.case_id] = case.case_id
        if case.meta.family in families:
            problems.append(
                f"{case.case_id}: family {case.meta.family} already used by "
                f"{families[case.meta.family]} (one independent case per root-cause family)"
            )
        families[case.meta.family] = case.case_id
        problems += validate_case(case, require_log=require_log)
    return problems


def load_benchmark(root: str | Path, *, verify: bool = True) -> Benchmark:
    """Load ``root`` (``benchmark/v1``); with ``verify`` the manifest hashes must match."""
    root = Path(root)
    manifest_path = root / MANIFEST
    if not manifest_path.is_file():
        raise BenchmarkError([f"{manifest_path} missing (run scripts/build_benchmark.py)"])
    manifest = json.loads(manifest_path.read_bytes())
    if manifest.get("schema_version") != SCHEMA_VERSION:
        raise BenchmarkError([f"unsupported manifest schema {manifest.get('schema_version')}"])
    entries = manifest.get("cases") or []
    listed = [e["case_id"] for e in entries]
    problems: list[str] = []
    if len(listed) != len(set(listed)):
        problems.append("manifest lists a case_id more than once")
    on_disk = {p.name for p in (root / "cases").iterdir() if p.is_dir()}
    if unlisted := sorted(on_disk - set(listed)):
        problems.append(f"case directories not in the manifest: {', '.join(unlisted)}")
    cases: list[BenchmarkCase] = []
    for entry in entries:
        directory = root / "cases" / entry["case_id"]
        if not directory.is_dir():
            problems.append(f"{entry['case_id']}: listed in manifest but missing")
            continue
        try:
            case = load_case(directory, commit_sha=entry.get("commit_sha"))
        except BenchmarkError as exc:
            problems += exc.problems
            continue
        if verify and case.sha256 != entry.get("sha256"):
            problems.append(f"{case.case_id}: content differs from the manifest (modified case)")
        cases.append(case)
    problems += validate_cases(cases)
    if problems:
        raise BenchmarkError(problems)
    return Benchmark(
        name=manifest["name"],
        version=manifest["version"],
        root=root,
        cases=cases,
        sha256=hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
        warnings=[f"near-duplicate sources: {a} ~ {b} ({r})" for a, b, r in near_duplicates(cases)],
    )


def load_unverified_cases(root: str | Path) -> list[BenchmarkCase]:
    """All case directories, ignoring the manifest (used by the build step)."""
    root = Path(root)
    return [load_case(p) for p in sorted((root / "cases").iterdir()) if p.is_dir()]


def write_manifest(
    root: Path, name: str, version: str, cases: list[BenchmarkCase], commits: dict[str, str]
) -> str:
    entries = [
        {
            "case_id": c.case_id,
            "category": c.meta.category.value,
            "supported": c.meta.supported,
            "difficulty": c.meta.difficulty,
            "family": c.meta.family,
            "sha256": c.sha256,
            "commit_sha": commits[c.case_id],
        }
        for c in sorted(cases, key=lambda c: c.case_id)
    ]
    data = {"name": name, "version": version, "schema_version": SCHEMA_VERSION, "cases": entries}
    payload = json.dumps(data, indent=2, sort_keys=False).encode() + b"\n"
    (root / MANIFEST).write_bytes(payload)
    return hashlib.sha256(payload).hexdigest()
