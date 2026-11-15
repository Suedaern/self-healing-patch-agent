"""Repository context builder: selects the code an LLM needs to understand a CI failure.

Only files referenced by the classified error (and a few category-specific companions such
as dependency manifests or definitions imported by a failing test) are read, through a
``SourceProvider`` that enforces the path policy. Every snippet records its path, line range
and the reason it was selected; files that were skipped are listed with the reason.

Budgets: per-file size (``max_file_bytes``), per-snippet characters, number of files and an
overall token budget. Tokens are *estimated* as ``ceil(chars / 4)``; no tokenizer is used.
"""

from __future__ import annotations

import ast
import math
from collections.abc import Iterable
from dataclasses import dataclass, field

from app.core.security import redact_secrets
from app.domain.analysis import (
    Classification,
    ContextSnippet,
    ErrorFinding,
    OmittedFile,
    RepositoryContext,
)
from app.domain.enums import ErrorType
from app.domain.source import SourceAccessError, SourceProvider, SourceTooLargeError

DEPENDENCY_FILES = (
    "requirements.txt",
    "requirements-dev.txt",
    "requirements/base.txt",
    "pyproject.toml",
    "setup.cfg",
    "setup.py",
)
_MAX_FUNCTION_LINES = 80
_MAX_IMPORT_BLOCK_LINES = 40
_MIN_USEFUL_CHARS = 200


def estimate_tokens(chars: int) -> int:
    return math.ceil(chars / 4)


@dataclass(frozen=True, slots=True)
class ContextBudget:
    window_lines: int = 20
    max_file_bytes: int = 200_000
    max_snippet_chars: int = 8_000
    max_files: int = 8
    max_tokens: int = 6_000


@dataclass(slots=True)
class _Candidate:
    path: str
    line: int | None
    reason: str
    symbols: tuple[str, ...] = ()


@dataclass(slots=True)
class _Range:
    start: int
    end: int
    reasons: list[str] = field(default_factory=list)


class ContextBuilder:
    def __init__(self, budget: ContextBudget | None = None) -> None:
        self.budget = budget or ContextBudget()

    # ------------------------------------------------------------------ public
    def build(self, classification: Classification, source: SourceProvider) -> RepositoryContext:
        cache: dict[str, str] = {}  # read cache (may hold files that are never selected)
        texts: dict[str, str] = {}  # selected files, bounded by max_files
        omitted: dict[str, str] = {}
        ranges: dict[str, list[_Range]] = {}
        order: list[str] = []

        for candidate in self._candidates(classification, source, cache):
            path = candidate.path
            if path in omitted:
                continue
            if path not in texts:
                if len(texts) >= self.budget.max_files:
                    omitted[path] = "max_files limit reached"
                    continue
                text = self._read(path, source, omitted, cache)
                if text is None:
                    continue
                texts[path] = text
            if path not in order:
                order.append(path)
            ranges.setdefault(path, []).extend(self._ranges_for(candidate, texts[path]))

        snippets: list[ContextSnippet] = []
        used = 0
        budget_chars = self.budget.max_tokens * 4
        for path in order:
            lines = texts[path].splitlines()
            for rng in _merge(ranges.get(path, [])):
                snippet = self._snippet(path, lines, rng)
                remaining = budget_chars - used
                if len(snippet.content) > remaining:
                    if remaining < _MIN_USEFUL_CHARS:
                        omitted.setdefault(path, "token budget exhausted")
                        continue
                    snippet = _truncate(snippet, remaining)
                snippets.append(snippet)
                used += len(snippet.content)

        return RepositoryContext(
            snippets=snippets,
            omitted=[OmittedFile(path=p, reason=r) for p, r in omitted.items()],
            total_chars=used,
            estimated_tokens=estimate_tokens(used),
            budget_tokens=self.budget.max_tokens,
        )

    # ------------------------------------------------------------------ candidates
    def _candidates(
        self, classification: Classification, source: SourceProvider, texts: dict[str, str]
    ) -> Iterable[_Candidate]:
        primary = classification.primary
        if primary is not None:
            yield from self._finding_candidates(primary, primary=True)
            category = classification.category
            if category in (
                ErrorType.MODULE_NOT_FOUND,
                ErrorType.IMPORT_ERROR,
                ErrorType.DEPENDENCY_CONFLICT,
            ):
                for manifest in DEPENDENCY_FILES:
                    yield _Candidate(manifest, None, f"dependency manifest ({category.value})")
            if category is ErrorType.PYTEST_ASSERTION_FAILURE and primary.file:
                yield from self._imported_definitions(primary.file, source, texts)
        for finding in classification.findings[1:]:
            yield from self._finding_candidates(finding, primary=False)

    @staticmethod
    def _finding_candidates(finding: ErrorFinding, *, primary: bool) -> Iterable[_Candidate]:
        label = "primary" if primary else "secondary"
        kind = finding.exception_type or finding.category.value
        if finding.file:
            yield _Candidate(finding.file, finding.line, f"{label} error location ({kind})")
        frames = [f for f in finding.frames if f.repo_path and f.repo_path != finding.file]
        for frame in reversed(frames):  # deepest first
            assert frame.repo_path is not None  # noqa: S101 - filtered above
            yield _Candidate(frame.repo_path, frame.line, f"stack frame of {label} error ({kind})")

    def _imported_definitions(
        self, test_path: str, source: SourceProvider, texts: dict[str, str]
    ) -> Iterable[_Candidate]:
        """For assertion failures, add the definitions the failing test imports from the repo."""
        try:
            text = texts.get(test_path) or source.read_text(test_path)
        except SourceAccessError:
            return
        texts.setdefault(test_path, text)
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return
        for node in tree.body:
            if not isinstance(node, ast.ImportFrom) or not node.module or node.level:
                continue
            names = tuple(a.name for a in node.names if a.name != "*")
            for candidate_path in _module_paths(node.module):
                try:
                    texts.setdefault(candidate_path, source.read_text(candidate_path))
                except SourceAccessError:
                    continue
                yield _Candidate(
                    candidate_path,
                    None,
                    f"definitions imported by failing test {test_path}: {', '.join(names)}",
                    symbols=names,
                )
                break

    # ------------------------------------------------------------------ reading
    def _read(
        self, path: str, source: SourceProvider, omitted: dict[str, str], cache: dict[str, str]
    ) -> str | None:
        try:
            text = cache[path] if path in cache else source.read_text(path)
        except SourceAccessError as exc:
            # Missing dependency manifests are expected; do not clutter the omitted list.
            if not (path in DEPENDENCY_FILES and exc.code == "not_found"):
                omitted[path] = f"{exc.code}: {exc}"
            return None
        if len(text.encode("utf-8")) > self.budget.max_file_bytes:
            omitted[path] = (
                f"{SourceTooLargeError.code}: exceeds {self.budget.max_file_bytes} bytes"
            )
            return None
        return text

    # ------------------------------------------------------------------ ranges
    def _ranges_for(self, candidate: _Candidate, text: str) -> list[_Range]:
        lines = text.splitlines()
        total = len(lines)
        if total == 0:
            return []
        is_python = candidate.path.endswith(".py")
        tree = _parse(text) if is_python else None

        if candidate.symbols and tree is not None:
            found = [
                _Range(
                    node.lineno,
                    node.end_lineno or node.lineno,
                    [f"{candidate.reason} [{node.name}]"],
                )
                for node in tree.body
                if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
                and node.name in candidate.symbols
            ]
            if found:
                return found

        if candidate.line is None:
            # Whole (small) file or its head, e.g. dependency manifests or imported modules.
            return [_Range(1, min(total, 200), [candidate.reason])]

        line = max(1, min(candidate.line, total))
        window = self.budget.window_lines
        result = [_Range(max(1, line - window), min(total, line + window), [candidate.reason])]
        if tree is not None:
            enclosing = _enclosing_definition(tree, line)
            if enclosing is not None:
                start, end = enclosing
                if end - start + 1 <= _MAX_FUNCTION_LINES:
                    result = [_Range(start, end, [f"{candidate.reason}; enclosing definition"])]
            imports = _import_block(tree)
            if imports is not None:
                result.append(_Range(imports[0], imports[1], ["module imports"]))
        return result

    def _snippet(self, path: str, lines: list[str], rng: _Range) -> ContextSnippet:
        content = "\n".join(lines[rng.start - 1 : rng.end])
        truncated = False
        end = rng.end
        if len(content) > self.budget.max_snippet_chars:
            kept: list[str] = []
            size = 0
            for offset, text in enumerate(lines[rng.start - 1 : rng.end]):
                if size + len(text) + 1 > self.budget.max_snippet_chars:
                    break
                kept.append(text)
                size += len(text) + 1
                end = rng.start + offset
            content = "\n".join(kept)
            truncated = True
        redacted_content = redact_secrets(content)
        return ContextSnippet(
            path=path,
            start_line=rng.start,
            end_line=end,
            content=redacted_content,
            reason="; ".join(dict.fromkeys(rng.reasons)),
            truncated=truncated,
            redacted=redacted_content != content,
        )


# ------------------------------------------------------------------ helpers
def _parse(text: str) -> ast.Module | None:
    try:
        return ast.parse(text)
    except (SyntaxError, ValueError):
        return None  # e.g. the file with the SyntaxError itself: plain window is used


def _enclosing_definition(tree: ast.Module, line: int) -> tuple[int, int] | None:
    best: tuple[int, int] | None = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            start = min([node.lineno, *[d.lineno for d in node.decorator_list]])
            end = node.end_lineno or node.lineno
            if start <= line <= end and (best is None or end - start < best[1] - best[0]):
                best = (start, end)
    return best


def _import_block(tree: ast.Module) -> tuple[int, int] | None:
    nodes = [n for n in tree.body if isinstance(n, ast.Import | ast.ImportFrom)]
    if not nodes:
        return None
    start = nodes[0].lineno
    end = max(n.end_lineno or n.lineno for n in nodes)
    if end - start + 1 > _MAX_IMPORT_BLOCK_LINES:
        end = start + _MAX_IMPORT_BLOCK_LINES - 1
    return start, end


def _module_paths(module: str) -> list[str]:
    base = module.replace(".", "/")
    return [f"{base}.py", f"{base}/__init__.py", f"src/{base}.py", f"src/{base}/__init__.py"]


def _merge(ranges: list[_Range]) -> list[_Range]:
    """Merge overlapping/adjacent ranges, keeping the order of first appearance."""
    if not ranges:
        return []
    ordered = sorted(ranges, key=lambda r: r.start)
    merged = [_Range(ordered[0].start, ordered[0].end, list(ordered[0].reasons))]
    for rng in ordered[1:]:
        last = merged[-1]
        if rng.start <= last.end + 1:
            last.end = max(last.end, rng.end)
            last.reasons.extend(rng.reasons)
        else:
            merged.append(_Range(rng.start, rng.end, list(rng.reasons)))
    return merged


def _truncate(snippet: ContextSnippet, max_chars: int) -> ContextSnippet:
    lines = snippet.content.split("\n")
    kept: list[str] = []
    size = 0
    for text in lines:
        if size + len(text) + 1 > max_chars:
            break
        kept.append(text)
        size += len(text) + 1
    return snippet.model_copy(
        update={
            "content": "\n".join(kept),
            "end_line": snippet.start_line + max(0, len(kept) - 1),
            "truncated": True,
        }
    )
