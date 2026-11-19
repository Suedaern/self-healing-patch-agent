"""Deterministic snapshots of what the context builder selects for every benchmark case.

The snapshot follows the pipeline's own path (zipped CI log -> ``parse_workflow_logs`` ->
``LogAnalyzer`` -> ``ContextBuilder`` over a working copy of ``repo/`` read through
``LocalRepositorySource``), so it shows exactly the files the analysis prompt would contain.
Only agent-visible inputs are used: ``case.yaml`` and ``reference/`` are never written to the
working copy.

Snippet contents are stored as SHA-256 digests: a golden file then pins the selection
byte-for-byte without duplicating the benchmark sources.
"""

from __future__ import annotations

import hashlib
import io
import re
import tempfile
import zipfile
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from app.benchmark.dataset import Benchmark, BenchmarkCase
from app.domain.analysis import Classification, RepositoryContext
from app.domain.ci import WorkflowJob, WorkflowLogs
from app.domain.source import SourceProvider
from app.infrastructure.source.providers import LocalRepositorySource
from app.services.context_builder import ContextBuilder, ContextBuilderVersion
from app.services.log_analyzer import LogAnalyzer
from app.services.log_archive import parse_workflow_logs

SNAPSHOT_FORMAT = 1
_RULE = re.compile(r"\[(R\d|V3-[A-Z]+\d?)\]")  # v2 rules R1-R3, v3 rules V3-*


class RecordingSource:
    """Wraps a provider and records every path that was requested (allowed or not)."""

    def __init__(self, inner: SourceProvider) -> None:
        self._inner = inner
        self.requested: list[str] = []

    def read_text(self, path: str) -> str:
        self.requested.append(path)
        return self._inner.read_text(path)


def case_workflow_logs(case: BenchmarkCase) -> WorkflowLogs:
    """The CI log packaged and parsed exactly like ``LocalCIGateway`` + the ingestion stage."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("0_test.txt", case.ci_log or "")
    return parse_workflow_logs(
        buffer.getvalue(),
        workflow_run_id=1,
        jobs=[WorkflowJob(id=1, name="test", conclusion="failure")],
    )


def build_case_context(
    case: BenchmarkCase, builder: ContextBuilder, workdir: Path
) -> tuple[Classification, RepositoryContext, list[str]]:
    """Classify the case log and build its context over a fresh copy of ``repo/`` only."""
    root = workdir / case.case_id
    for rel, text in case.repo_files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))
    root.mkdir(parents=True, exist_ok=True)
    classification = LogAnalyzer().classify(case_workflow_logs(case))
    source = RecordingSource(LocalRepositorySource(root))
    context = builder.build(classification, source)
    return classification, context, source.requested


def rules_of(context: RepositoryContext) -> list[str]:
    """v2 rule identifiers (``[R1]``...) that contributed to the selected snippets."""
    found = {m for s in context.snippets for m in _RULE.findall(s.reason)}
    found |= {m for o in context.omitted for m in _RULE.findall(o.reason)}
    return sorted(found)


def case_snapshot(
    classification: Classification, context: RepositoryContext, requested: Iterable[str]
) -> dict[str, Any]:
    return {
        "category": classification.category.value,
        "primary_file": classification.primary.file if classification.primary else None,
        "files": context.files,
        "snippets": [
            {
                "path": s.path,
                "start_line": s.start_line,
                "end_line": s.end_line,
                "reason": s.reason,
                "truncated": s.truncated,
                "redacted": s.redacted,
                "sha256": hashlib.sha256(s.content.encode("utf-8")).hexdigest(),
            }
            for s in context.snippets
        ],
        "omitted": [{"path": o.path, "reason": o.reason} for o in context.omitted],
        "total_chars": context.total_chars,
        "estimated_tokens": context.estimated_tokens,
        "requested_paths": sorted(set(requested)),
        "rules": rules_of(context),
    }


def benchmark_snapshot(benchmark: Benchmark, version: ContextBuilderVersion) -> dict[str, Any]:
    builder = ContextBuilder(version=version)
    cases: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="shpa-context-") as tmp:
        for case in sorted(benchmark.cases, key=lambda c: c.case_id):
            classification, context, requested = build_case_context(case, builder, Path(tmp))
            cases[case.case_id] = case_snapshot(classification, context, requested)
    return {
        "format": SNAPSHOT_FORMAT,
        "context_builder": version,
        "benchmark": {
            "name": benchmark.name,
            "version": benchmark.version,
            "sha256": benchmark.sha256,
        },
        "budget": {
            "window_lines": builder.budget.window_lines,
            "max_file_bytes": builder.budget.max_file_bytes,
            "max_snippet_chars": builder.budget.max_snippet_chars,
            "max_files": builder.budget.max_files,
            "max_tokens": builder.budget.max_tokens,
        },
        "cases": cases,
    }


def diff_snapshots(old: dict[str, Any], new: dict[str, Any]) -> list[dict[str, Any]]:
    """Per-case differences in file selection (``old`` -> ``new``), with the v2 rules fired."""
    changes: list[dict[str, Any]] = []
    for case_id in sorted(set(old["cases"]) | set(new["cases"])):
        a, b = old["cases"].get(case_id), new["cases"].get(case_id)
        if a == b:
            continue
        a_files = a["files"] if a else []
        b_files = b["files"] if b else []
        a_snips = (a or {}).get("snippets", [])
        b_snips = (b or {}).get("snippets", [])
        strip = [{k: v for k, v in s.items() if k != "reason"} for s in a_snips]
        a_req = set((a or {}).get("requested_paths", []))
        b_req = set((b or {}).get("requested_paths", []))
        changes.append(
            {
                "case_id": case_id,
                "added_files": [f for f in b_files if f not in a_files],
                "removed_files": [f for f in a_files if f not in b_files],
                "rules": b["rules"] if b else [],
                "snippets_changed": a_snips != b_snips,
                "only_reasons_changed": a_snips != b_snips
                and strip == [{k: v for k, v in s.items() if k != "reason"} for s in b_snips],
                "probed_paths_added": sorted(b_req - a_req),
                "tokens": [
                    a["estimated_tokens"] if a else None,
                    b["estimated_tokens"] if b else None,
                ],
            }
        )
    return changes
