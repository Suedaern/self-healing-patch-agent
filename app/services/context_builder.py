"""Repository context builder: selects the code an LLM needs to understand a CI failure.

Only files referenced by the classified error (and a few category-specific companions such
as dependency manifests or definitions imported by a failing test) are read, through a
``SourceProvider`` that enforces the path policy. Every snippet records its path, line range
and the reason it was selected; files that were skipped are listed with the reason.

Budgets: per-file size (``max_file_bytes``), per-snippet characters, number of files and an
overall token budget. Tokens are *estimated* as ``ceil(chars / 4)``; no tokenizer is used.

Versions (a *system version* for experiments; ``v1`` stays byte-for-byte unchanged):

- ``v1``: the original selection rules.
- ``v2``: ``v1`` plus three general rules, each tagged in the snippet reason:

  - **R1** - if the primary finding has no file location (e.g. pytest split one failure into
    a location-less and a located finding), the first finding of the same category that has a
    location becomes the anchor; its location and the imports of the failing test are used.
  - **R2** - for assertion failures, the failing test's top-level ``import pkg.mod`` and
    ``from pkg import submodule`` imports are also resolved to repository files (at most
    ``_MAX_R2_MODULES`` additional modules, in source order, one level deep).
  - **R3** - for dependency/import categories, ``-r``/``-c`` (``--requirement``/
    ``--constraint``) includes in requirements files are followed (depth <= 2, cycle-safe).
    Include targets must be relative repository paths: absolute paths, ``..`` escapes, URLs,
    environment variables and sensitive files are rejected and listed as omitted.

- ``v3``: symbol-level selection with relevance ordering and explicit dropped ranges; see
  ``context_builder_v3.py``. Selecting it does not change v1/v2 in any way.

All rules depend only on the CI log classification and the repository files; nothing is
derived from benchmark metadata or reference fixes.
"""

from __future__ import annotations

import ast
import math
import posixpath
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal, get_args

from app.core.file_policy import ensure_readable_repo_path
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
from app.services.token_counter import TokenCounter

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

ContextBuilderVersion = Literal["v1", "v2", "v3", "v4"]
CONTEXT_BUILDER_VERSIONS: tuple[str, ...] = get_args(ContextBuilderVersion)
_MAX_R2_MODULES = 3  # additional modules R2 may add per failing test file
_MAX_INCLUDE_DEPTH = 2  # R3: requirements.txt -> include -> include
_INCLUDE_OPTIONS = (
    ("--requirement", "-r"),
    ("--constraint", "-c"),
    ("-r", "-r"),
    ("-c", "-c"),
)
_DEPENDENCY_CATEGORIES = (
    ErrorType.MODULE_NOT_FOUND,
    ErrorType.IMPORT_ERROR,
    ErrorType.DEPENDENCY_CONFLICT,
)


def estimate_tokens(chars: int) -> int:
    return math.ceil(chars / 4)


CONDENSED_REASON_PREFIX = "condensed view"


def shown_line_ranges(context: RepositoryContext) -> dict[str, list[tuple[int, int]]]:
    """Line ranges whose text the model actually saw, per file.

    A snippet covers ``start_line..end_line``; a v4 condensed view leaves lines out of that
    range (recorded in ``dropped`` with a reason starting with "condensed view"), and those are
    removed here. For v1-v3 contexts this equals the plain snippet ranges."""
    omitted: dict[str, set[int]] = {}
    for dropped in context.dropped:
        if dropped.reason.startswith(CONDENSED_REASON_PREFIX):
            omitted.setdefault(dropped.path, set()).update(
                range(dropped.start_line, dropped.end_line + 1)
            )
    ranges: dict[str, list[tuple[int, int]]] = {}
    for snippet in context.snippets:
        gone = omitted.get(snippet.path)
        if not gone:
            ranges.setdefault(snippet.path, []).append((snippet.start_line, snippet.end_line))
            continue
        run_start: int | None = None
        for n in range(snippet.start_line, snippet.end_line + 2):
            inside = n <= snippet.end_line and n not in gone
            if inside and run_start is None:
                run_start = n
            elif not inside and run_start is not None:
                ranges.setdefault(snippet.path, []).append((run_start, n - 1))
                run_start = None
    return ranges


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
    def __init__(
        self,
        budget: ContextBudget | None = None,
        *,
        version: ContextBuilderVersion = "v1",
        tokenizer: TokenCounter | None = None,
    ) -> None:
        if version not in CONTEXT_BUILDER_VERSIONS:
            raise ValueError(f"unknown context builder version {version!r}")
        self.budget = budget or ContextBudget()
        self.version: ContextBuilderVersion = version
        # v3 only: exact tokenizer used to *measure* the context (packing uses the estimate).
        self.tokenizer = tokenizer

    # ------------------------------------------------------------------ public
    def build(self, classification: Classification, source: SourceProvider) -> RepositoryContext:
        if self.version == "v3":
            from app.services.context_builder_v3 import build_v3

            return build_v3(classification, source, self.budget, tokenizer=self.tokenizer)
        if self.version == "v4":  # FAZ 8C-2D-1: v3 + condensed views
            from app.services.context_builder_v3 import build_v4

            return build_v4(classification, source, self.budget, tokenizer=self.tokenizer)
        cache: dict[str, str] = {}  # read cache (may hold files that are never selected)
        texts: dict[str, str] = {}  # selected files, bounded by max_files
        omitted: dict[str, str] = {}
        ranges: dict[str, list[_Range]] = {}
        order: list[str] = []

        for candidate in self._candidates(classification, source, cache, omitted):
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
        self,
        classification: Classification,
        source: SourceProvider,
        texts: dict[str, str],
        omitted: dict[str, str],
    ) -> Iterable[_Candidate]:
        v2 = self.version == "v2"
        primary = classification.primary
        anchor = primary
        if primary is not None:
            yield from self._finding_candidates(primary, primary=True)
            if v2 and not primary.file:
                anchor = _located_finding(classification) or primary  # R1
                if anchor is not primary:
                    yield from self._finding_candidates(anchor, primary=True, rule="R1")
            category = classification.category
            if category in _DEPENDENCY_CATEGORIES:
                for manifest in DEPENDENCY_FILES:
                    yield _Candidate(manifest, None, f"dependency manifest ({category.value})")
                    if v2 and manifest.endswith(".txt"):
                        yield from self._requirement_includes(manifest, source, texts, omitted)
            if category is ErrorType.PYTEST_ASSERTION_FAILURE and anchor and anchor.file:
                yield from self._imported_definitions(
                    anchor.file, source, texts, via_r1=anchor is not primary
                )
        for finding in classification.findings[1:]:
            if v2 and finding is anchor:
                continue  # already yielded by R1
            yield from self._finding_candidates(finding, primary=False)

    @staticmethod
    def _finding_candidates(
        finding: ErrorFinding, *, primary: bool, rule: str | None = None
    ) -> Iterable[_Candidate]:
        label = "primary" if primary else "secondary"
        kind = finding.exception_type or finding.category.value
        tag = ""
        if rule is not None:
            label, tag = "located finding of primary", f" [{rule}]"
        if finding.file:
            yield _Candidate(finding.file, finding.line, f"{label} error location ({kind}){tag}")
        frames = [f for f in finding.frames if f.repo_path and f.repo_path != finding.file]
        for frame in reversed(frames):  # deepest first
            assert frame.repo_path is not None  # noqa: S101 - filtered above
            yield _Candidate(
                frame.repo_path, frame.line, f"stack frame of {label} error ({kind}){tag}"
            )

    def _imported_definitions(
        self,
        test_path: str,
        source: SourceProvider,
        texts: dict[str, str],
        *,
        via_r1: bool = False,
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
        tag = " [R1]" if via_r1 else ""
        seen: set[str] = set()
        r2_budget = _MAX_R2_MODULES if self.version == "v2" else 0
        for node in tree.body:
            if isinstance(node, ast.Import) and r2_budget:
                for alias in node.names:
                    found = self._resolve_module(alias.name, source, texts)
                    if found and found not in seen and r2_budget:
                        seen.add(found)
                        r2_budget -= 1
                        yield _Candidate(
                            found, None, f"module imported by failing test {test_path} [R2]"
                        )
                continue
            if not isinstance(node, ast.ImportFrom) or not node.module or node.level:
                continue
            names = tuple(a.name for a in node.names if a.name != "*")
            for candidate_path in _module_paths(node.module):
                try:
                    texts.setdefault(candidate_path, source.read_text(candidate_path))
                except SourceAccessError:
                    continue
                seen.add(candidate_path)
                yield _Candidate(
                    candidate_path,
                    None,
                    f"definitions imported by failing test {test_path}: {', '.join(names)}{tag}",
                    symbols=names,
                )
                break
            for name in names if r2_budget else ():
                found = self._resolve_module(f"{node.module}.{name}", source, texts)
                if found and found not in seen and r2_budget:
                    seen.add(found)
                    r2_budget -= 1
                    yield _Candidate(
                        found, None, f"submodule imported by failing test {test_path} [R2]"
                    )

    @staticmethod
    def _resolve_module(module: str, source: SourceProvider, texts: dict[str, str]) -> str | None:
        """First repository file that implements ``module`` (stdlib/third party: ``None``)."""
        for candidate_path in _module_paths(module):
            if candidate_path in texts:
                return candidate_path
            try:
                texts[candidate_path] = source.read_text(candidate_path)
            except SourceAccessError:
                continue
            return candidate_path
        return None

    def _requirement_includes(
        self,
        manifest: str,
        source: SourceProvider,
        texts: dict[str, str],
        omitted: dict[str, str],
    ) -> Iterable[_Candidate]:
        """R3: follow ``-r``/``-c`` includes of a requirements file (breadth-first, cycle-safe)."""
        visited = {manifest}
        queue: list[tuple[str, int]] = [(manifest, 0)]
        while queue:
            including, depth = queue.pop(0)
            try:
                text = texts[including] if including in texts else source.read_text(including)
            except SourceAccessError:
                continue  # missing manifest / include: reported by the main loop if selected
            texts.setdefault(including, text)
            for kind, target in requirement_includes(text):
                path = resolve_include(including, target)
                if path is None:
                    omitted.setdefault(
                        target[:200],
                        f"unsafe requirements include ({kind}) in {including} rejected [R3]",
                    )
                    continue
                if path in visited:
                    continue
                visited.add(path)
                label = "constraints file" if kind == "-c" else "requirements file"
                yield _Candidate(path, None, f"{label} included by {including} ({kind}) [R3]")
                if depth + 1 < _MAX_INCLUDE_DEPTH:
                    queue.append((path, depth + 1))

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
def _located_finding(classification: Classification) -> ErrorFinding | None:
    """R1: first finding (classifier order) of the primary's category that has a location."""
    primary = classification.primary
    if primary is None:
        return None
    for finding in classification.findings:
        if finding is not primary and finding.category is primary.category and finding.file:
            return finding
    return None


def requirement_includes(text: str) -> list[tuple[str, str]]:
    """``(kind, target)`` for every ``-r``/``-c`` include line of a pip requirements file.

    Supports ``-r x``, ``-rx``, ``--requirement x`` and ``--requirement=x`` (same for ``-c`` /
    ``--constraint``); comments (``#`` at line start or after whitespace) are ignored.
    """
    result: list[tuple[str, str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        for marker in (" #", "\t#"):
            line = line.split(marker, 1)[0].rstrip()
        for option, kind in _INCLUDE_OPTIONS:
            if not line.startswith(option):
                continue
            rest = line[len(option) :]
            if option.startswith("--"):
                if rest[:1] not in ("=", " ", "\t"):
                    break  # e.g. ``--requirements-foo``: not an include option
                rest = rest[1:] if rest.startswith("=") else rest
            parts = rest.split()
            if parts:
                result.append((kind, parts[0]))
            break
    return result


def resolve_include(including: str, target: str) -> str | None:
    """Repository path of an include target, relative to the including file; ``None`` if it is
    absolute, escapes the repository, is a URL, uses variables or is a sensitive file."""
    if "://" in target or "$" in target or "%" in target:
        return None
    if target.startswith(("/", "~")) or "\\" in target or (len(target) > 1 and target[1] == ":"):
        return None
    joined = posixpath.normpath(posixpath.join(posixpath.dirname(including), target))
    try:
        return ensure_readable_repo_path(joined)
    except ValueError:  # UnsafePathError / SensitivePathError
        return None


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
