"""Context builder v3: symbol-level, relevance-ordered context selection.

v3 is a separate system version; v1 and v2 (``context_builder.py``) are unchanged. All rules
use only the CI log classification and repository files read through the ``SourceProvider``;
benchmark metadata and reference fixes are never inputs. Python files are analysed with
``ast`` only (``python_index``): nothing is imported or executed, and comments, docstrings
and strings are never interpreted.

Rules (each snippet reason carries its tag):

- **V3-TB** - traceback locations in production code: the enclosing function or method.
- **V3-TEST** - every failing test location (primary and secondary findings): the enclosing
  test function and the test module's import block.
- **V3-CALL** - definitions the failing test function refers to, resolved through the test
  module's imports, re-exports, aliases (``OMD = OrderedMultiDict``) and submodules: called
  functions, constructed classes, methods called on objects of a known class and the special
  methods implied by operators (``a != b`` -> ``__ne__``/``__eq__``). Ambiguous or unknown
  receivers are not guessed; they are listed in ``RepositoryContext.unresolved``.
- **V3-DEP(n)** - definitions used by selected definitions (same-module functions, ``self``
  methods, module-level constants and regular expressions, imported repository symbols),
  breadth-first up to depth 3.
- **V3-MANIFEST** - dependency manifests and their ``-r``/``-c`` includes (as v2 R3) for
  dependency/import categories.
- **V3-FALLBACK** - only when nothing could be resolved from a failing test: the definitions it
  imports and the heads of modules it imports (v2 behaviour, lowest priority).

Selection: candidates are ordered by priority group (P0 traceback, P1 failing tests and
manifests, P2 called definitions, P3-P5 dependencies by depth and fallback) and then by
discovery order. Pass 1 applies a budget share cap to each group above P2 and a
per-definition cap; pass 2 offers what pass 1 deferred or reduced again, in priority order,
as long as the budget allows. Large classes are represented by their header plus the
selected members; a definition that still does not fit is reduced to its header and the
focus-line window (or its head). Nothing is cut silently: every reduced or excluded line
range is listed in ``RepositoryContext.dropped`` with the reason.

Budget: ``ContextBudget.max_tokens`` covers the snippet contents *and* the block headers the
analysis prompt renders around them, counted with ``budget_counter``. The default counter is
the deterministic, environment-independent estimate ``ceil(chars / 4)`` (measured on the
FAZ 8B prompts it over-estimates Qwen2 tokens for source code). ``estimated_tokens`` keeps
the v1/v2 meaning (contents only, ``ceil(chars / 4)``) for comparability, and
``measured_tokens`` holds the exact count when a tokenizer is configured.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING

from app.core.security import redact_secrets
from app.domain.analysis import (
    Classification,
    ContextSnippet,
    DroppedRange,
    ErrorFinding,
    OmittedFile,
    RepositoryContext,
)
from app.domain.enums import ErrorType
from app.domain.source import SourceProvider, SourceTooLargeError
from app.services.patching.validator import is_test_path
from app.services.python_index import (
    Definition,
    ModuleIndex,
    Resolved,
    SymbolResolver,
    Usage,
    UsageCollector,
)
from app.services.token_counter import CharEstimate, TokenCounter

if TYPE_CHECKING:
    from app.services.context_builder import ContextBudget

__all__ = [
    "CONDENSED_VIEW_VERSION",
    "V3_DEFAULT_COUNTER",
    "V3Settings",
    "build_v3",
    "build_v4",
    "settings_digest",
    "settings_digest_v4",
]

V3_DEFAULT_COUNTER = CharEstimate(4.0)

P_TRACEBACK, P_TEST, P_CALL, P_DEP1, P_DEP2, P_DEP3 = 0, 1, 2, 3, 4, 5
P_FALLBACK = 5


@dataclass(frozen=True, slots=True)
class V3Settings:
    """Tunable limits of v3 (fixed defaults are part of the system version)."""

    class_whole_lines: int = 60  # smaller classes are shown whole
    test_whole_lines: int = 80  # longer test functions: header + window
    # Per-definition cap (share of the token budget): traceback, failing-test and directly
    # called definitions (P0-P2) may use more than dependencies (P3+).
    max_definition_share: float = 0.6
    max_dependency_share: float = 0.3
    class_header_lines: int = 25
    import_block_lines: int = 20
    fallback_head_lines: int = 60
    manifest_lines: int = 200
    max_test_functions: int = 4  # failing test functions analysed at P1/P2
    max_dependency_depth: int = 4  # depth >= 3 shares the lowest dependency group (P5)
    max_callees_per_definition: int = 24
    max_candidates: int = 120
    max_modules: int = 40
    group_share: tuple[tuple[int, float], ...] = ((P_DEP1, 0.5), (P_DEP2, 0.3), (P_DEP3, 0.2))


def settings_digest(settings: V3Settings | None = None) -> str:
    """Short hash of the v3 limits and default budget counter (recorded in system_version)."""
    payload = {"settings": asdict(settings or V3Settings()), "counter": V3_DEFAULT_COUNTER.name}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


# ------------------------------------------------------------------ v4 (FAZ 8C-2D-1)
# v4 = v3 + condensed views. v3 is unchanged. Where v3 reduces a dependency that exceeds its
# per-definition cap to the head of the definition (often only signature + docstring), or drops
# it because the budget is exhausted, v4 offers a CONDENSED VIEW of the same definition:
# signature lines kept; docstring, comment-only and blank lines left out; if that is still too
# large, statements nested deeper than d levels are left out for the largest d that fits.
# The view is chosen from the code's structure only (never from reference fixes). It is shown
# as ONE truncated snippet whose left-out runs are replaced by explicit marker lines
# ("... [condensed view: lines a-b omitted] ..."), and every left-out range is recorded in
# ``RepositoryContext.dropped`` with a reason starting with "condensed view".
CONDENSED_VIEW_VERSION = "condensed-v1"
CONDENSED_MARKER = "... [condensed view: lines {start}-{end} omitted] ..."


def settings_digest_v4(settings: V3Settings | None = None) -> str:
    payload = {
        "settings": asdict(settings or V3Settings()),
        "counter": V3_DEFAULT_COUNTER.name,
        "condensed": CONDENSED_VIEW_VERSION,
        "marker": CONDENSED_MARKER,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


@dataclass(slots=True)
class _Span:
    path: str
    start: int
    end: int
    priority: int
    order: int
    reason: str
    focus: int | None = None  # line to keep when the span must be reduced
    header_end: int | None = None
    partial: bool = False
    # v4 condensed view: the kept line numbers (None = the whole start..end range)
    lines: tuple[int, ...] | None = None
    depth: int | None = None


@dataclass(slots=True)
class _State:
    spans: list[_Span] = field(default_factory=list)
    seen_defs: set[tuple[str, str, int]] = field(default_factory=set)
    helpers: set[tuple[str, str]] = field(default_factory=set)
    expanded: dict[tuple[str, str], int] = field(default_factory=dict)
    dropped: list[DroppedRange] = field(default_factory=list)
    unresolved: list[str] = field(default_factory=list)
    omitted: dict[str, str] = field(default_factory=dict)
    order: int = 0

    def next_order(self) -> int:
        self.order += 1
        return self.order

    def note(self, item: str) -> None:
        if item not in self.unresolved and len(self.unresolved) < 50:
            self.unresolved.append(item)


_DEPENDENCY_CATEGORIES = (
    ErrorType.MODULE_NOT_FOUND,
    ErrorType.IMPORT_ERROR,
    ErrorType.DEPENDENCY_CONFLICT,
)


class _V3:
    def __init__(
        self,
        budget: ContextBudget,
        source: SourceProvider,
        counter: TokenCounter,
        settings: V3Settings,
        *,
        condense: bool = False,
    ) -> None:
        self.budget = budget
        self.settings = settings
        self.counter = counter
        self.condense = condense
        self.state = _State()
        self.resolver = SymbolResolver(
            source, max_modules=settings.max_modules, max_file_bytes=budget.max_file_bytes
        )

    # ------------------------------------------------------------------ candidates
    def collect(self, classification: Classification) -> None:
        findings = _ordered_findings(classification)
        tests_done: list[tuple[str, int]] = []
        for finding in findings:
            for path, line in _locations(finding):
                if is_test_path(path):
                    self._test_location(path, line, finding, tests_done)
                else:
                    self._production_location(path, line, finding)
        if classification.category in _DEPENDENCY_CATEGORIES:
            self._manifests(classification.category)

    def _add(
        self,
        path: str,
        start: int,
        end: int,
        priority: int,
        reason: str,
        *,
        focus: int | None = None,
        header_end: int | None = None,
    ) -> None:
        if end < start:
            return
        if len(self.state.spans) >= self.settings.max_candidates:
            self.state.dropped.append(
                DroppedRange(
                    path=path,
                    start_line=start,
                    end_line=end,
                    reason=f"candidate limit ({self.settings.max_candidates}) reached: {reason}"[
                        :300
                    ],
                )
            )
            return
        self.state.spans.append(
            _Span(
                path,
                start,
                end,
                priority,
                self.state.next_order(),
                reason,
                focus=focus,
                header_end=header_end,
            )
        )

    def _window(self, path: str, line: int, priority: int, reason: str) -> None:
        text = self.resolver.text(path)
        if text is None:
            self._omit(path)
            return
        total = len(text.splitlines())
        if total == 0:
            return
        line = max(1, min(line, total))
        w = self.budget.window_lines
        self._add(path, max(1, line - w), min(total, line + w), priority, reason, focus=line)

    def _omit(self, path: str) -> None:
        problem = self.resolver.problems.get(path)
        if problem:
            self.state.omitted.setdefault(path, problem)
        else:
            self.state.omitted.setdefault(path, "not_found: file is not in the repository")

    # .................................................................. traceback (P0)
    def _production_location(self, path: str, line: int | None, finding: ErrorFinding) -> None:
        kind = finding.exception_type or finding.category.value
        reason = f"traceback location ({kind}) [V3-TB]"
        index = self.resolver.index(path) if path.endswith(".py") else None
        if line is None:
            if index is None and self.resolver.text(path) is None:
                self._omit(path)
                return
            self._head(path, P_TEST, f"error file without line ({kind}) [V3-TB]")
            return
        if index is None:
            self._window(path, line, P_TRACEBACK, f"{reason}; window (no syntax tree)")
            return
        definition = index.enclosing(line)
        if definition is None or definition.kind == "class":
            self._window(path, line, P_TRACEBACK, f"{reason}; module level")
            if definition is not None:
                self._class_header(index, definition, P_TRACEBACK, reason)
            return
        self._definition(index, definition, P_TRACEBACK, reason, focus=line)
        self._dependencies(index, definition, depth=1)

    # .................................................................. failing tests (P1/P2)
    def _test_location(
        self,
        path: str,
        line: int | None,
        finding: ErrorFinding,
        tests_done: list[tuple[str, int]],
    ) -> None:
        index = self.resolver.index(path) if path.endswith(".py") else None
        if index is None:
            if line is not None:
                self._window(path, line, P_TEST, "failing test location [V3-TEST]")
            else:
                self._omit(path)
            return
        if line is None:
            return
        definition = index.enclosing(line)
        if definition is None or definition.kind == "assignment":
            self._window(path, line, P_TEST, "failing test location (module level) [V3-TEST]")
            return
        key = (path, definition.start)
        if key in tests_done:
            return
        tests_done.append(key)
        primary_tests = len(tests_done) <= self.settings.max_test_functions
        test_priority = P_TEST if primary_tests else P_DEP1
        call_priority = P_CALL if primary_tests else P_DEP2
        reason = f"failing test {definition.qualname} [V3-TEST]"
        if definition.lines <= self.settings.test_whole_lines:
            self._add(path, definition.start, definition.end, test_priority, reason)
        else:
            self._add(
                path,
                definition.start,
                min(definition.header_end, definition.start + 10),
                test_priority,
                f"{reason}; header",
            )
            self._window(path, line, test_priority, f"{reason}; failing line")
        if index.import_block is not None:
            start, end = index.import_block
            self._add(
                path,
                start,
                min(end, start + self.settings.import_block_lines - 1),
                test_priority,
                f"imports of failing test module {path} [V3-TEST]",
            )
        node = index.node_of(definition)
        if node is None:
            return
        usage = UsageCollector.collect(node)
        found = self._resolve_usage(
            index, usage, call_priority, f"used by failing test {definition.qualname} [V3-CALL]"
        )
        if definition.kind == "method":  # test classes: setUp/fixtures on the same class
            cls = index.classes.get(definition.qualname.split(".", 1)[0])
            if cls is not None:
                for name in ("setUp", "setup_method"):
                    member = index.methods.get(cls.qualname, {}).get(name)
                    if member is not None:
                        self._definition(index, member, test_priority, f"{reason}; {name}")
        if not found:
            self._fallback(index, definition)

    def _resolve_usage(
        self,
        index: ModuleIndex,
        usage: Usage,
        priority: int,
        reason: str,
        helper_depth: int = 0,
    ) -> int:
        """Resolve what a failing test refers to; returns the number of production hits.
        Helpers defined in the test module are followed (depth <= 2, each once)."""
        found = 0
        resolver = self.resolver
        names = [*usage.constructed, *usage.names]
        seen: set[str] = set()
        for name in names:
            if name in seen:
                continue
            seen.add(name)
            target = resolver.resolve_reference(index, name)
            if target is None:
                if self._looks_like_repo_reference(index, name):
                    self.state.note(f"{index.path}: {name} (not found in repository)")
                continue
            if target.definition is None or is_test_path(target.path):
                helper = (target.path, target.definition.qualname) if target.definition else None
                if (
                    helper is not None
                    and target.path == index.path
                    and helper_depth < 2
                    and helper not in self.state.helpers
                ):
                    self.state.helpers.add(helper)  # test-module helper, followed once
                    found += self._definition_and_deps(
                        target,
                        P_DEP1,
                        f"test helper {helper[1]} [V3-CALL]",
                        helper_depth + 1,
                    )
                continue
            constructed = name in usage.constructed
            found += self._select(target, priority, reason, constructed=constructed)
        for receiver, member in usage.members:
            owner = resolver.resolve_reference(index, receiver)
            if owner is None or owner.definition is None or owner.definition.kind != "class":
                if owner is None and self._looks_like_repo_reference(index, receiver):
                    self.state.note(f"{index.path}: {receiver}.{member} (receiver unresolved)")
                continue
            if is_test_path(owner.path):
                continue
            method = resolver.method(owner, member)
            if method is not None:
                found += self._select(method, priority, f"{reason} ({receiver}.{member})")
        return found

    def _looks_like_repo_reference(self, index: ModuleIndex, name: str) -> bool:
        head = name.split(".", 1)[0]
        ref = index.imports.get(head)
        return ref is not None and self.resolver.module_file(ref.module) is not None

    def _select(
        self, target: Resolved, priority: int, reason: str, *, constructed: bool = False
    ) -> int:
        definition = target.definition
        if definition is None:
            return 0
        index = self.resolver.index(target.path)
        if index is None:
            return 0
        via = ""
        if len(target.chain) > 1 and target.chain[0] != definition.qualname.split(".")[-1]:
            via = f" via {' -> '.join(target.chain)}"
        label = f"{reason}: {definition.qualname}{via}"
        if definition.kind == "class":
            self._class(index, definition, priority, label, constructed=constructed)
        else:
            self._definition(index, definition, priority, label)
            self._dependencies(index, definition, depth=1)
        return 1

    def _definition_and_deps(
        self, target: Resolved, priority: int, reason: str, helper_depth: int
    ) -> int:
        index = self.resolver.index(target.path)
        if index is None or target.definition is None:
            return 0
        self._definition(index, target.definition, priority, reason)
        node = index.node_of(target.definition)
        if node is None:
            return 0
        usage = UsageCollector.collect(node)
        return self._resolve_usage(
            index, usage, min(priority + 1, P_DEP3), reason, helper_depth=helper_depth
        )

    # .................................................................. definitions
    def _definition(
        self,
        index: ModuleIndex,
        definition: Definition,
        priority: int,
        reason: str,
        *,
        focus: int | None = None,
    ) -> None:
        key = (definition.path, definition.qualname, priority)
        if key in self.state.seen_defs and focus is None:
            return
        self.state.seen_defs.add(key)
        if definition.kind == "class" and definition.lines > self.settings.class_whole_lines:
            self._class_header(index, definition, priority, reason)
            return
        if definition.kind == "method":
            cls = index.classes.get(definition.qualname.split(".", 1)[0])
            if cls is not None:
                self._class_header(index, cls, min(priority + 1, P_DEP3), f"class of {reason}")
        self._add(
            definition.path,
            definition.start,
            definition.end,
            priority,
            reason,
            focus=focus,
            header_end=definition.header_end,
        )

    def _class(
        self,
        index: ModuleIndex,
        definition: Definition,
        priority: int,
        reason: str,
        *,
        constructed: bool,
        depth: int = 1,
    ) -> None:
        init = index.methods.get(definition.qualname, {}).get("__init__")
        if definition.lines <= self.settings.class_whole_lines:
            self._definition(index, definition, priority, reason)
        else:
            self._class_header(index, definition, priority, reason)
            if constructed and init is not None:
                self._definition(index, init, priority, f"{reason}.__init__")
        if constructed and init is not None:
            self._dependencies(index, init, depth=depth)

    def _class_header(
        self, index: ModuleIndex, cls: Definition, priority: int, reason: str
    ) -> None:
        key = (cls.path, f"{cls.qualname}#header", priority)
        if key in self.state.seen_defs:
            return
        self.state.seen_defs.add(key)
        end = min(cls.header_end, cls.start + self.settings.class_header_lines - 1)
        if end < cls.header_end:
            self.state.dropped.append(
                DroppedRange(
                    path=cls.path,
                    start_line=end + 1,
                    end_line=cls.header_end,
                    reason=f"class header of {cls.qualname} longer than "
                    f"{self.settings.class_header_lines} lines",
                )
            )
        self._add(cls.path, cls.start, end, priority, f"{reason} [class header]")

    def _dependencies(self, index: ModuleIndex, definition: Definition, depth: int) -> None:
        """V3-DEP: what ``definition`` uses (same module, ``self``, imported repo symbols)."""
        if depth > self.settings.max_dependency_depth:
            return
        key = (definition.path, definition.qualname)
        if self.state.expanded.get(key, depth + 1) <= depth:
            return  # already expanded at this depth or closer (also breaks cycles)
        self.state.expanded[key] = depth
        node = index.node_of(definition)
        if node is None:
            return
        usage = UsageCollector.collect(node)
        priority = min(P_CALL + depth, P_DEP3)
        tag = f"[V3-DEP{depth}]"
        added = 0
        resolver = self.resolver
        targets: list[tuple[Resolved, str]] = []
        for name in [*usage.constructed, *usage.names]:
            target = resolver.resolve_reference(index, name)
            if target is not None and target.definition is not None:
                targets.append((target, name))
        if definition.kind == "method":
            owner_name = definition.qualname.split(".", 1)[0]
            owner_def = index.classes.get(owner_name)
            if owner_def is not None:
                owner = Resolved(index.path, owner_def)
                for member in usage.self_members:
                    method = resolver.method(owner, member)
                    if method is not None:
                        targets.append((method, f"self.{member}"))
        for receiver, member in usage.members:
            owner_target = resolver.resolve_reference(index, receiver)
            if owner_target is not None and owner_target.definition is not None:
                method = resolver.method(owner_target, member)
                if method is not None:
                    targets.append((method, f"{receiver}.{member}"))
        for target, name in targets:
            target_def = target.definition
            assert target_def is not None  # noqa: S101 - filtered above
            if target_def == definition or is_test_path(target.path):
                continue
            target_index = resolver.index(target.path)
            if target_index is None:
                continue
            key = (target.path, target_def.qualname)
            if any((k[0], k[1]) == key for k in self.state.seen_defs):
                continue
            if added >= self.settings.max_callees_per_definition:
                self.state.dropped.append(
                    DroppedRange(
                        path=target.path,
                        start_line=target_def.start,
                        end_line=target_def.end,
                        reason=f"callee limit ({self.settings.max_callees_per_definition}) of "
                        f"{definition.qualname} reached: {target_def.qualname} {tag}",
                    )
                )
                continue
            added += 1
            reason = f"used by {definition.qualname} ({name}) {tag}: {target_def.qualname}"
            if target_def.kind == "class":
                self._class(
                    target_index, target_def, priority, reason, constructed=True, depth=depth + 1
                )
            else:
                self._definition(target_index, target_def, priority, reason)
                self._dependencies(target_index, target_def, depth + 1)

    # .................................................................. other candidates
    def _head(self, path: str, priority: int, reason: str, lines: int | None = None) -> None:
        text = self.resolver.text(path)
        if text is None:
            self._omit(path)
            return
        total = len(text.splitlines())
        if total:
            limit = lines or self.settings.manifest_lines
            self._add(path, 1, min(total, limit), priority, reason)
            if total > limit:
                self.state.dropped.append(
                    DroppedRange(
                        path=path,
                        start_line=limit + 1,
                        end_line=total,
                        reason=f"file head limited to {limit} lines",
                    )
                )

    def _manifests(self, category: ErrorType) -> None:
        from app.services.context_builder import (
            _MAX_INCLUDE_DEPTH,
            DEPENDENCY_FILES,
            requirement_includes,
            resolve_include,
        )

        for manifest in DEPENDENCY_FILES:
            if self.resolver.text(manifest) is None:
                continue  # missing manifests are expected (as in v2)
            self._head(manifest, P_TEST, f"dependency manifest ({category.value}) [V3-MANIFEST]")
            if not manifest.endswith(".txt"):
                continue
            visited = {manifest}
            queue: list[tuple[str, int]] = [(manifest, 0)]
            while queue:
                including, depth = queue.pop(0)
                text = self.resolver.text(including)
                if text is None:
                    continue
                for kind, target in requirement_includes(text):
                    path = resolve_include(including, target)
                    if path is None:
                        self.state.omitted.setdefault(
                            target[:200],
                            f"unsafe requirements include ({kind}) in {including} rejected "
                            "[V3-MANIFEST]",
                        )
                        continue
                    if path in visited:
                        continue
                    visited.add(path)
                    label = "constraints file" if kind == "-c" else "requirements file"
                    self._head(
                        path, P_TEST, f"{label} included by {including} ({kind}) [V3-MANIFEST]"
                    )
                    if depth + 1 < _MAX_INCLUDE_DEPTH:
                        queue.append((path, depth + 1))

    def _fallback(self, index: ModuleIndex, test: Definition) -> None:
        """Nothing resolved from the failing test: v2-like imported definitions, lowest
        priority and recorded as fallback."""
        self.state.note(f"{index.path}: {test.qualname} (no repository definition resolved)")
        for name, ref in index.imports.items():
            if "." in name:
                continue
            target = (
                self.resolver.resolve(ref.module, ref.name)
                if ref.name
                else self.resolver.resolve_reference(index, name)
            )
            if target is None or is_test_path(target.path):
                continue
            reason = f"imported by failing test module {index.path}: {name} [V3-FALLBACK]"
            if target.definition is None:
                self._head(target.path, P_FALLBACK, reason, self.settings.fallback_head_lines)
                continue
            target_index = self.resolver.index(target.path)
            if target_index is not None:
                self._definition(target_index, target.definition, P_FALLBACK, reason)

    # ------------------------------------------------------------------ packing
    def pack(self) -> tuple[list[ContextSnippet], int]:
        """Greedy packing in priority order. Pass 1 applies the group share caps; pass 2 fills
        the remaining budget with the candidates pass 1 skipped only because of a cap, again
        in priority order. Every candidate (part) that stays out is recorded as dropped."""
        settings = self.settings
        budget = self.budget.max_tokens
        cap = int(budget * settings.max_definition_share)
        dependency_cap = int(budget * settings.max_dependency_share)
        group_caps = dict(settings.group_share)
        group_used: dict[int, int] = {}
        texts: dict[str, list[str]] = {}
        covered: dict[str, set[int]] = {}
        chosen: list[_Span] = []
        used = 0
        deferred: list[_Span] = []
        rejected: list[tuple[_Span, str]] = []
        reduced: list[tuple[_Span, int]] = []

        def place(part: _Span, *, use_caps: bool) -> str | None:
            nonlocal used
            lines = texts[part.path]
            done = covered.get(part.path, set())
            wanted = part.lines if part.lines is not None else range(part.start, part.end + 1)
            new_lines = [n for n in wanted if n not in done]
            if not new_lines:
                chosen.append(part)  # its reason merges into an existing range
                return None
            if part.path not in covered and len(covered) >= self.budget.max_files:
                return "max_files limit reached"
            cost = self.counter.count("\n".join(lines[n - 1] for n in new_lines)) + 1
            if part.lines is not None:
                cost += self._marker_cost(part, done)
            if not any(n - 1 in done or n + 1 in done for n in (part.start, part.end)):
                # starts a new block: its prompt header counts as well
                cost += self._header_cost(
                    part.path, part.start, part.end, _short_reason([part.reason])
                )
            if used + cost > budget:
                return "token budget exhausted"
            share = group_caps.get(part.priority)
            if (
                use_caps
                and share is not None
                and group_used.get(part.priority, 0) + cost > int(budget * share)
            ):
                return "group_cap"
            used += cost
            group_used[part.priority] = group_used.get(part.priority, 0) + cost
            covered.setdefault(part.path, set()).update(new_lines)
            chosen.append(part)
            return None

        for span in sorted(self.state.spans, key=lambda s: (s.priority, s.order)):
            lines = self._lines(span.path, texts)
            if lines is None:
                continue
            span.end = min(span.end, len(lines))
            if span.end < span.start:
                continue
            limit = cap if span.priority <= P_CALL else dependency_cap
            parts = self._reduce(span, lines, limit)
            if parts != [span]:
                reduced.append((span, limit))
                deferred.append(span)  # pass 2 may still show it whole
            for part in parts:
                problem = place(part, use_caps=True)
                if problem == "group_cap":
                    deferred.append(part)
                elif problem is not None:
                    rejected.append((part, problem))
        # Pass 2: leftover budget, in priority order, without group caps; reduced definitions
        # are offered whole again (their partial views are then superseded).
        reoffered = {id(span) for span, _limit in reduced}
        for part in sorted(deferred, key=lambda s: (s.priority, s.order, s.partial)):
            problem = place(part, use_caps=False)
            if problem is not None and id(part) not in reoffered:
                rejected.append((part, problem))  # re-offers are reported as remainders
        if self.condense:
            # v4 pass 3. v3's selection above is the starting point and every other candidate
            # keeps its place. (a) A definition v3 could only show as a head (not whole) gets a
            # condensed view instead of that head, paid from the head's own budget plus what is
            # left; if no view fits, v3's head is restored. (b) A candidate dropped for lack of
            # budget gets a condensed view if one fits in what is left.

            def rebuild(parts: list[_Span]) -> None:
                nonlocal used, chosen
                chosen = []
                covered.clear()
                group_used.clear()
                used = 0
                for kept_part in parts:
                    place(kept_part, use_caps=False)

            whole_placed = {(s.path, s.start, s.end) for s in chosen if not s.partial}
            for span, _limit in sorted(reduced, key=lambda r: (r[0].priority, r[0].order)):
                if (span.path, span.start, span.end) in whole_placed:
                    continue
                heads = [
                    c
                    for c in chosen
                    if c.partial
                    and c.lines is None
                    and c.order == span.order
                    and c.path == span.path
                ]
                # the view must keep every code line the head showed (only docstring, comment
                # and blank lines may go), so v4 never shows less code than v3
                code = self._code_lines(span, texts[span.path])
                require = {n for h in heads for n in range(h.start, h.end + 1) if n in code}
                snapshot = list(chosen)
                rebuild([c for c in snapshot if all(c is not h for h in heads)])
                if self._try_view(span, texts, covered, budget - used, place, require):
                    continue
                rebuild(snapshot)
            still: list[tuple[_Span, str]] = []
            for part, problem in sorted(rejected, key=lambda r: (r[0].priority, r[0].order)):
                if problem == "token budget exhausted" and self._try_view(
                    part, texts, covered, budget - used, place
                ):
                    reduced.append((part, -1))
                    continue
                still.append((part, problem))
            rejected = still
        for span, limit in reduced:
            done = covered.get(span.path, set())
            for start, end in _runs(n for n in range(span.start, span.end + 1) if n not in done):
                self.state.dropped.append(
                    DroppedRange(
                        path=span.path,
                        start_line=start,
                        end_line=end,
                        reason=(
                            f"condensed view ({CONDENSED_VIEW_VERSION}): docstring, comments, "
                            f"blank lines or deeper nesting omitted: {span.reason}"
                            if self._condensed_chosen(span, chosen)
                            else f"definition exceeds the per-definition cap ({limit} tokens) "
                            f"and the remaining budget: {span.reason}"
                        )[:300],
                    )
                )
        for part, problem in sorted(rejected, key=lambda r: (r[0].priority, r[0].order)):
            self._drop(part, problem)
        whole = {(s.path, s.start, s.end) for s in chosen if not s.partial}
        chosen = [
            s
            for s in chosen
            if not (
                s.partial and any(p == s.path and a <= s.start and s.end <= b for p, a, b in whole)
            )
        ]
        snippets, total = self._emit(chosen, covered, texts)
        # Guard: the incremental costs are estimates of the final blocks; if the rendered
        # snippets exceed the budget, the lowest-priority candidates are removed (recorded).
        while total > budget and chosen:
            victim = max(chosen, key=lambda s: (s.priority, s.order))
            chosen = [s for s in chosen if s.order != victim.order]
            self._drop(victim, "token budget exhausted (block headers)")
            covered = {}
            for span in chosen:
                covered.setdefault(span.path, set()).update(range(span.start, span.end + 1))
            snippets, total = self._emit(chosen, covered, texts)
        return snippets, total

    def _lines(self, path: str, texts: dict[str, list[str]]) -> list[str] | None:
        if path not in texts:
            text = self.resolver.text(path)
            if text is None:
                self._omit(path)
                return None
            texts[path] = text.splitlines()
        return texts[path]

    def _reduce(self, span: _Span, lines: list[str], cap: int) -> list[_Span]:
        """Split a span larger than the per-definition cap into header + focus window (or
        head), recording the left-out lines."""
        text = "\n".join(lines[span.start - 1 : span.end])
        if self.counter.count(text) <= cap:
            return [span]
        header_end = min(span.header_end or span.start, span.start + 15, span.end)
        parts: list[_Span] = []
        if span.focus is not None and span.start <= span.focus <= span.end:
            w = self.budget.window_lines
            lo, hi = max(span.start, span.focus - w), min(span.end, span.focus + w)
            if lo > header_end + 1:
                parts.append(
                    _Span(
                        span.path,
                        span.start,
                        header_end,
                        span.priority,
                        span.order,
                        f"{span.reason}; header",
                        partial=True,
                    )
                )
            else:
                lo = span.start
            parts.append(
                _Span(
                    span.path,
                    lo,
                    hi,
                    span.priority,
                    span.order,
                    f"{span.reason}; focus window",
                    partial=True,
                )
            )
        else:
            end = span.start
            size = 0
            for n in range(span.start, span.end + 1):
                size += self.counter.count(lines[n - 1]) + 1
                if size > cap:
                    break
                end = n
            parts.append(
                _Span(
                    span.path,
                    span.start,
                    end,
                    span.priority,
                    span.order,
                    f"{span.reason}; head",
                    partial=True,
                )
            )
        return parts

    def _try_view(
        self,
        span: _Span,
        texts: dict[str, list[str]],
        covered: dict[str, set[int]],
        left: int,
        place: Callable[..., str | None],
        require: set[int] | None = None,
    ) -> bool:
        """Place a condensed view of ``span`` if one fits in ``left`` tokens (v4)."""
        done = covered.get(span.path, set())
        header = 0
        if not any(span.start - 1 <= n <= span.end + 1 for n in done):
            header = self._header_cost(
                span.path, span.start, span.end, _short_reason([span.reason])
            )
        view = self._condense(span, texts[span.path], left - header, done, require)
        return view is not None and place(view, use_caps=False) is None

    def _condensed_chosen(self, span: _Span, chosen: list[_Span]) -> bool:
        return self.condense and any(
            c.lines is not None and c.order == span.order and c.path == span.path for c in chosen
        )

    def _code_lines(self, span: _Span, lines: list[str]) -> set[int]:
        """Signature and body code lines of ``span`` (no docstring, comment or blank line)."""
        structure = self._structure(span, lines)
        if structure is None:
            return set(range(span.start, span.end + 1))
        head, depth = structure
        return set(head) | set(depth)

    def _structure(self, span: _Span, lines: list[str]) -> tuple[list[int], dict[int, int]] | None:
        start, end = span.start, span.end
        signature_end = start
        for n in range(start, min(end, start + 40) + 1):
            if lines[n - 1].rstrip().endswith(":"):
                signature_end = n
                break
        header_end = max(signature_end, min(span.header_end or signature_end, end))
        body = [
            n
            for n in range(header_end + 1, end + 1)
            if lines[n - 1].strip() and not lines[n - 1].lstrip().startswith("#")
        ]
        if not body:
            return None

        def indent(n: int) -> int:
            return len(lines[n - 1]) - len(lines[n - 1].lstrip(" \t"))

        base = min(indent(n) for n in body)
        steps = sorted({indent(n) - base for n in body if indent(n) > base})
        unit = steps[0] if steps else 4
        return list(range(start, signature_end + 1)), {
            n: (indent(n) - base) // max(unit, 1) for n in body
        }

    def _condense(
        self,
        span: _Span,
        lines: list[str],
        allowance: int,
        done: set[int] | None = None,
        require: set[int] | None = None,
    ) -> _Span | None:
        """Condensed view of ``span`` whose NEW lines (not in ``done``) and marker lines fit
        ``allowance`` tokens, or None (v4). The largest nesting depth that fits is used; lines
        in ``require`` are always kept."""
        done = done or set()
        require = require or set()
        if allowance <= 0 or span.end - span.start < 2:
            return None
        start, end = span.start, span.end
        structure = self._structure(span, lines)
        if structure is None:
            return None
        head, depth = structure
        body = sorted(depth)
        for level in range(max(depth.values()), -1, -1):
            kept = tuple(sorted(set(head + [n for n in body if depth[n] <= level]) | require))
            view = _Span(
                span.path,
                start,
                end,
                span.priority,
                span.order,
                f"{span.reason}; condensed view (depth <= {level})",
                partial=True,
                lines=kept,
                depth=level,
            )
            new = [n for n in kept if n not in done]
            if not new:
                return None  # nothing the reader has not seen already
            cost = (
                self.counter.count("\n".join(lines[n - 1] for n in new))
                + 1
                + self._marker_cost(view, done)
            )
            if cost <= allowance:
                return view
        return None

    def _marker_cost(self, part: _Span, done: set[int] | None = None) -> int:
        if part.lines is None:
            return 0
        kept = set(part.lines) | (done or set())
        gaps = _runs(n for n in range(part.start, part.end + 1) if n not in kept)
        return sum(self.counter.count(CONDENSED_MARKER.format(start=a, end=b)) + 1 for a, b in gaps)

    def _drop(self, span: _Span, reason: str) -> None:
        self.state.dropped.append(
            DroppedRange(
                path=span.path,
                start_line=span.start,
                end_line=span.end,
                reason=f"{reason}: {span.reason}"[:300],
            )
        )

    def _emit(
        self, chosen: list[_Span], covered: dict[str, set[int]], texts: dict[str, list[str]]
    ) -> tuple[list[ContextSnippet], int]:
        blocks: list[tuple[tuple[int, int], ContextSnippet]] = []
        for path, numbers in covered.items():
            lines = texts[path]
            for start, end, gaps in self._blocks(path, numbers, chosen):
                parts = [s for s in chosen if s.path == path and s.start <= end and s.end >= start]
                rank = min(((s.priority, s.order) for s in parts), default=(9, 0))
                reasons = list(
                    dict.fromkeys(
                        s.reason for s in sorted(parts, key=lambda s: (s.priority, s.order))
                    )
                )
                content = _render(lines, start, end, gaps)
                redacted = redact_secrets(content)
                blocks.append(
                    (
                        rank,
                        ContextSnippet(
                            path=path,
                            start_line=start,
                            end_line=end,
                            content=redacted,
                            reason=_short_reason(reasons),
                            truncated=any(s.partial for s in parts) or bool(gaps),
                            redacted=redacted != content,
                        ),
                    )
                )
        blocks.sort(key=lambda b: (b[0], b[1].path, b[1].start_line))
        snippets = [b[1] for b in blocks]
        used = sum(self._snippet_cost(s) for s in snippets)
        return snippets, used

    def _blocks(
        self, path: str, numbers: set[int], chosen: list[_Span]
    ) -> list[tuple[int, int, list[tuple[int, int]]]]:
        """Line runs of ``path``; v4 joins runs separated only by lines a condensed view left
        out into one block (the left-out runs become marker lines)."""
        runs = _runs(sorted(numbers))
        if not self.condense:
            return [(a, b, []) for a, b in runs]
        views = [s for s in chosen if s.path == path and s.lines is not None]
        merged: list[tuple[int, int, list[tuple[int, int]]]] = []
        for a, b in runs:
            if merged:
                pa, pb, gaps = merged[-1]
                if any(v.start <= pa and b <= v.end for v in views):
                    merged[-1] = (pa, b, [*gaps, (pb + 1, a - 1)])
                    continue
            merged.append((a, b, []))
        return merged

    def _snippet_cost(self, snippet: ContextSnippet) -> int:
        """Content plus the block header/footer the analysis prompt renders around it."""
        return self.counter.count(snippet.content) + self._header_cost(
            snippet.path, snippet.start_line, snippet.end_line, snippet.reason
        )

    def _header_cost(self, path: str, start: int, end: int, reason: str) -> int:
        header = (
            f'<<<BEGIN_UNTRUSTED_FILE id=0123456789abcdef path="{path}" lines={start}-{end} '
            f'reason="{reason}" truncated=true>>>\n\n<<<END_UNTRUSTED_FILE id=0123456789abcdef>>>'
        )
        return self.counter.count(header)


# ------------------------------------------------------------------ helpers
def _render(lines: list[str], start: int, end: int, gaps: list[tuple[int, int]]) -> str:
    if not gaps:
        return "\n".join(lines[start - 1 : end])
    out: list[str] = []
    n = start
    for a, b in gaps:
        out.extend(lines[n - 1 : a - 1])
        out.append(CONDENSED_MARKER.format(start=a, end=b))
        n = b + 1
    out.extend(lines[n - 1 : end])
    return "\n".join(out)


def _ordered_findings(classification: Classification) -> list[ErrorFinding]:
    findings: list[ErrorFinding] = []
    if classification.primary is not None:
        findings.append(classification.primary)
    for finding in classification.findings:
        if finding not in findings:
            findings.append(finding)
    return findings


def _locations(finding: ErrorFinding) -> list[tuple[str, int | None]]:
    """Error location first, then stack frames deepest first (repository paths only)."""
    result: list[tuple[str, int | None]] = []
    if finding.file:
        result.append((finding.file, finding.line))
    for frame in reversed(finding.frames):
        if frame.repo_path and (frame.repo_path, frame.line) not in result:
            result.append((frame.repo_path, frame.line))
    return result


_MAX_REASON_CHARS = 160


def _short_reason(reasons: list[str]) -> str:
    """Highest-priority reason (bounded) plus how many other candidates the snippet covers;
    every reason is rendered into the prompt, so it is kept short."""
    if not reasons:
        return ""
    first = reasons[0]
    if len(first) > _MAX_REASON_CHARS:
        first = first[: _MAX_REASON_CHARS - 3] + "..."
    return first if len(reasons) == 1 else f"{first} (+{len(reasons) - 1} more)"


def _runs(numbers: Iterable[int]) -> list[tuple[int, int]]:
    runs: list[tuple[int, int]] = []
    for n in numbers:
        if runs and n == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], n)
        else:
            runs.append((n, n))
    return runs


def build_v3(
    classification: Classification,
    source: SourceProvider,
    budget: ContextBudget,
    *,
    counter: TokenCounter | None = None,
    tokenizer: TokenCounter | None = None,
    settings: V3Settings | None = None,
    condense: bool = False,
) -> RepositoryContext:
    from app.services.context_builder import estimate_tokens

    counter = counter or V3_DEFAULT_COUNTER
    builder = _V3(budget, source, counter, settings or V3Settings(), condense=condense)
    builder.collect(classification)
    snippets, used = builder.pack()
    state = builder.state
    for path, problem in builder.resolver.problems.items():
        if any(s.path == path for s in snippets):
            state.note(f"{path}: {problem} (shown as a plain line window)")
            continue
        if problem.startswith(("too_large", "forbidden", "binary", "syntax")):
            state.omitted.setdefault(path, problem)
    for path, reason in list(state.omitted.items()):
        if reason.startswith("too_large") and SourceTooLargeError.code not in reason:
            state.omitted[path] = f"{SourceTooLargeError.code}: {reason}"
    total_chars = sum(len(s.content) for s in snippets)
    measured = None
    if tokenizer is not None:
        measured = sum(tokenizer.count(s.content) for s in snippets)
    return RepositoryContext(
        snippets=snippets,
        omitted=[OmittedFile(path=p, reason=r) for p, r in state.omitted.items()],
        total_chars=total_chars,
        estimated_tokens=estimate_tokens(total_chars),
        budget_tokens=budget.max_tokens,
        builder_version="v4" if condense else "v3",
        budget_counter=counter.name,
        budget_tokens_used=used,
        measured_tokens=measured,
        tokenizer=tokenizer.name if tokenizer is not None else None,
        dropped=state.dropped,
        unresolved=state.unresolved,
    )


def build_v4(
    classification: Classification,
    source: SourceProvider,
    budget: ContextBudget,
    *,
    counter: TokenCounter | None = None,
    tokenizer: TokenCounter | None = None,
    settings: V3Settings | None = None,
) -> RepositoryContext:
    """Context builder v4 = v3 + condensed views (FAZ 8C-2D-1)."""
    return build_v3(
        classification,
        source,
        budget,
        counter=counter,
        tokenizer=tokenizer,
        settings=settings,
        condense=True,
    )
