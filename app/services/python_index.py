"""Static (AST-only) index of Python modules for context selection (context builder v3).

Nothing is imported or executed: files are parsed with ``ast`` and only their structure is
used. Comments, docstrings and string literals are never interpreted. Module names taken
from source code are validated before they are turned into repository paths, and every read
goes through the caller's ``SourceProvider`` (which enforces the repository path policy).

Main pieces:

- ``ModuleIndex``: top-level definitions (functions, classes, methods, module-level
  assignments), import table (absolute and relative imports, including those inside
  top-level ``if``/``try`` blocks) and simple aliases (``OMD = OrderedMultiDict``).
- ``SymbolResolver``: resolves ``(module, name)`` across modules through re-exports, aliases
  and submodules (depth-limited, cycle-safe) and refuses ambiguous answers.
- ``UsageCollector``: names, attribute chains, constructor calls, method calls on receivers of
  a known class and implicit special methods (``==`` -> ``__eq__``) used in a function body.
"""

from __future__ import annotations

import ast
import re
import warnings
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field

from app.domain.source import SourceAccessError, SourceProvider

__all__ = [
    "Definition",
    "ImportRef",
    "ModuleIndex",
    "Resolved",
    "SymbolResolver",
    "Usage",
    "UsageCollector",
    "module_name_of",
    "module_paths",
]

_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_DOTTED = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*")
_MAX_DOTTED_LEN = 200
_MAX_RESOLVE_DEPTH = 6

# Python data model: operators and builtins that call special methods of their operand.
_COMPARE_DUNDERS: dict[type[ast.cmpop], tuple[str, ...]] = {
    ast.Eq: ("__eq__",),
    ast.NotEq: ("__ne__", "__eq__"),
    ast.Lt: ("__lt__",),
    ast.LtE: ("__le__",),
    ast.Gt: ("__gt__",),
    ast.GtE: ("__ge__",),
}
_BINOP_DUNDERS: dict[type[ast.operator], str] = {
    ast.Add: "__add__",
    ast.Sub: "__sub__",
    ast.Mult: "__mul__",
    ast.Div: "__truediv__",
    ast.FloorDiv: "__floordiv__",
    ast.Mod: "__mod__",
    ast.BitOr: "__or__",
    ast.BitAnd: "__and__",
    ast.BitXor: "__xor__",
    ast.MatMult: "__matmul__",
    ast.Pow: "__pow__",
    ast.LShift: "__lshift__",
    ast.RShift: "__rshift__",
}
_BUILTIN_DUNDERS = {
    "len": ("__len__",),
    "iter": ("__iter__",),
    "list": ("__iter__",),
    "tuple": ("__iter__",),
    "sorted": ("__iter__",),
    "set": ("__iter__",),
    "dict": ("__iter__", "keys", "__getitem__"),
    "str": ("__str__", "__repr__"),
    "repr": ("__repr__",),
    "hash": ("__hash__",),
    "bool": ("__bool__", "__len__"),
    "reversed": ("__reversed__",),
    "next": ("__next__",),
}


def module_paths(module: str) -> list[str]:
    """Repository paths that may implement ``module`` (same order as context builder v2)."""
    base = module.replace(".", "/")
    return [f"{base}.py", f"{base}/__init__.py", f"src/{base}.py", f"src/{base}/__init__.py"]


def module_name_of(path: str) -> str | None:
    """Dotted module name of a repository ``.py`` path (``src/`` layout aware)."""
    if not path.endswith(".py"):
        return None
    rel = path.removeprefix("src/")[:-3]
    if rel.endswith("/__init__"):
        rel = rel[: -len("/__init__")]
    elif rel == "__init__":
        return None
    dotted = rel.replace("/", ".")
    return dotted if valid_module_name(dotted) else None


def valid_module_name(name: str) -> bool:
    return len(name) <= _MAX_DOTTED_LEN and _DOTTED.fullmatch(name) is not None


def _dotted(node: ast.AST) -> str | None:
    """``a.b.c`` for a Name/Attribute chain, else ``None``."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


# ------------------------------------------------------------------ module index
@dataclass(frozen=True, slots=True)
class Definition:
    """A selectable code region. ``qualname`` is ``func``, ``Class``, ``Class.method`` or a
    module-level assigned name."""

    path: str
    qualname: str
    kind: str  # function | class | method | assignment
    start: int  # first line, decorators included
    end: int
    header_end: int  # classes: last line before the first method; functions: signature end

    @property
    def lines(self) -> int:
        return self.end - self.start + 1


@dataclass(frozen=True, slots=True)
class ImportRef:
    module: str  # absolute dotted module
    name: str | None  # imported attribute (``from m import name``); None for ``import m``


@dataclass(slots=True)
class ModuleIndex:
    path: str
    module: str | None
    lines: int
    functions: dict[str, Definition] = field(default_factory=dict)
    classes: dict[str, Definition] = field(default_factory=dict)
    methods: dict[str, dict[str, Definition]] = field(default_factory=dict)
    class_bases: dict[str, list[str]] = field(default_factory=dict)
    assignments: dict[str, Definition] = field(default_factory=dict)
    aliases: dict[str, str] = field(default_factory=dict)  # NAME -> dotted target expression
    imports: dict[str, ImportRef] = field(default_factory=dict)
    import_block: tuple[int, int] | None = None
    tree: ast.Module | None = None

    def definition(self, name: str) -> Definition | None:
        return self.functions.get(name) or self.classes.get(name) or self.assignments.get(name)

    def enclosing(self, line: int) -> Definition | None:
        """Innermost function/method containing ``line`` (else class, else assignment)."""
        best: Definition | None = None
        for table in (
            self.functions.values(),
            *(m.values() for m in self.methods.values()),
            self.classes.values(),
            self.assignments.values(),
        ):
            for definition in table:
                if definition.start <= line <= definition.end and (
                    best is None or definition.lines < best.lines
                ):
                    best = definition
        return best

    def node_of(self, definition: Definition) -> ast.AST | None:
        if self.tree is None:
            return None
        for node in ast.walk(self.tree):
            if (
                isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
                and _start(node) == definition.start
            ):
                return node
            if (
                isinstance(node, ast.Assign | ast.AnnAssign)
                and node.lineno == definition.start
                and definition.kind == "assignment"
            ):
                return node
        return None


def _start(node: ast.AST) -> int:
    decorators = getattr(node, "decorator_list", [])
    first: int = getattr(node, "lineno", 1)
    return min([first, *(int(d.lineno) for d in decorators)])


def _header_end(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> int:
    body = node.body
    if isinstance(node, ast.ClassDef):
        for statement in body:
            if isinstance(statement, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                return max(node.lineno, _start(statement) - 1)
        return node.end_lineno or node.lineno
    first = body[0]
    if (
        isinstance(first, ast.Expr)
        and isinstance(first.value, ast.Constant)
        and isinstance(first.value.value, str)
    ):
        return first.end_lineno or first.lineno  # signature + docstring
    return max(node.lineno, first.lineno - 1)


def _absolute(module: str | None, level: int, target: str | None, is_package: bool) -> str | None:
    if level == 0:
        return target if target and valid_module_name(target) else None
    if module is None:
        return None
    parts = module.split(".")
    package = parts if is_package else parts[:-1]
    if level - 1 > len(package) or (level - 1 == len(package) and not target):
        return None  # relative import escapes the top-level package
    base = package[: len(package) - (level - 1)]
    joined = ".".join([*base, *([target] if target else [])])
    return joined if joined and valid_module_name(joined) else None


def _top_level_statements(body: Iterable[ast.stmt]) -> Iterator[ast.stmt]:
    """Module statements, descending into top-level ``if``/``try``/``with`` blocks only."""
    for statement in body:
        yield statement
        if isinstance(statement, ast.If):
            yield from _top_level_statements([*statement.body, *statement.orelse])
        elif isinstance(statement, ast.Try | ast.TryStar):
            handlers = [s for h in statement.handlers for s in h.body]
            yield from _top_level_statements(
                [*statement.body, *handlers, *statement.orelse, *statement.finalbody]
            )


def index_module(path: str, text: str, tree: ast.Module) -> ModuleIndex:
    module = module_name_of(path)
    is_package = path.endswith("__init__.py")
    index = ModuleIndex(path=path, module=module, lines=len(text.splitlines()), tree=tree)
    import_nodes: list[ast.stmt] = []
    for node in _top_level_statements(tree.body):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            index.functions.setdefault(
                node.name,
                Definition(
                    path,
                    node.name,
                    "function",
                    _start(node),
                    node.end_lineno or node.lineno,
                    _header_end(node),
                ),
            )
        elif isinstance(node, ast.ClassDef):
            index.classes.setdefault(
                node.name,
                Definition(
                    path,
                    node.name,
                    "class",
                    _start(node),
                    node.end_lineno or node.lineno,
                    _header_end(node),
                ),
            )
            index.class_bases[node.name] = [b for b in map(_dotted, node.bases) if b]
            members: dict[str, Definition] = {}
            for statement in node.body:
                if isinstance(statement, ast.FunctionDef | ast.AsyncFunctionDef):
                    members.setdefault(
                        statement.name,
                        Definition(
                            path,
                            f"{node.name}.{statement.name}",
                            "method",
                            _start(statement),
                            statement.end_lineno or statement.lineno,
                            _header_end(statement),
                        ),
                    )
                elif isinstance(statement, ast.Assign):
                    # Class-level aliases such as ``__ne__ = _ne`` or ``iteritems = items``.
                    for target in statement.targets:
                        if isinstance(target, ast.Name) and isinstance(statement.value, ast.Name):
                            source = members.get(statement.value.id)
                            if source is not None:
                                members.setdefault(target.id, source)
            index.methods[node.name] = members
        elif isinstance(node, ast.Assign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            value = node.value
            for target in targets:
                for name_node in (
                    target.elts if isinstance(target, ast.Tuple | ast.List) else [target]
                ):
                    if not isinstance(name_node, ast.Name):
                        continue
                    definition = Definition(
                        path,
                        name_node.id,
                        "assignment",
                        node.lineno,
                        node.end_lineno or node.lineno,
                        node.end_lineno or node.lineno,
                    )
                    index.assignments.setdefault(name_node.id, definition)
                    alias = _dotted(value) if value is not None else None
                    if alias and isinstance(target, ast.Name):
                        index.aliases.setdefault(name_node.id, alias)
        elif isinstance(node, ast.Import | ast.ImportFrom):
            import_nodes.append(node)
            _add_imports(index, node, module, is_package)
    top_imports = [n for n in tree.body if isinstance(n, ast.Import | ast.ImportFrom)]
    if top_imports:
        index.import_block = (
            top_imports[0].lineno,
            max(n.end_lineno or n.lineno for n in top_imports),
        )
    return index


def _add_imports(
    index: ModuleIndex, node: ast.Import | ast.ImportFrom, module: str | None, is_package: bool
) -> None:
    if isinstance(node, ast.Import):
        for alias in node.names:
            if not valid_module_name(alias.name):
                continue
            if alias.asname:
                index.imports.setdefault(alias.asname, ImportRef(alias.name, None))
            else:  # ``import a.b`` binds ``a``; attribute chains are resolved later
                top = alias.name.split(".", 1)[0]
                index.imports.setdefault(top, ImportRef(top, None))
                index.imports.setdefault(alias.name, ImportRef(alias.name, None))
        return
    base = _absolute(module, node.level, node.module, is_package)
    if base is None:
        return
    for alias in node.names:
        if alias.name == "*" or not _IDENTIFIER.fullmatch(alias.name):
            continue
        index.imports.setdefault(alias.asname or alias.name, ImportRef(base, alias.name))


# ------------------------------------------------------------------ resolver
@dataclass(frozen=True, slots=True)
class Resolved:
    """A resolved symbol: a definition, or a whole module (``definition is None``)."""

    path: str
    definition: Definition | None
    chain: tuple[str, ...] = ()  # how it was reached, e.g. ("OMD", "OrderedMultiDict")


class SymbolResolver:
    """Resolves names to repository definitions through a read-only ``SourceProvider``."""

    def __init__(
        self,
        source: SourceProvider,
        *,
        max_modules: int = 40,
        max_file_bytes: int = 200_000,
        cache: dict[str, str] | None = None,
    ) -> None:
        self._source = source
        self._max_modules = max_modules
        self._max_bytes = max_file_bytes
        self._texts: dict[str, str] = cache if cache is not None else {}
        self._indexes: dict[str, ModuleIndex | None] = {}
        self._module_files: dict[str, str | None] = {}
        self.problems: dict[str, str] = {}  # path -> reason (unreadable, too large, syntax)

    # .................................................................. files
    def text(self, path: str) -> str | None:
        if path in self._texts:
            return self._texts[path]
        if path in self.problems:
            return None
        if len(self._indexes) >= self._max_modules:
            self.problems[path] = "module_limit: too many modules inspected"
            return None
        try:
            text = self._source.read_text(path)
        except SourceAccessError as exc:
            if exc.code != "not_found":
                self.problems[path] = f"{exc.code}: {exc}"
            return None
        if len(text.encode("utf-8")) > self._max_bytes:
            self.problems[path] = f"too_large: exceeds {self._max_bytes} bytes"
            return None
        self._texts[path] = text
        return text

    def index(self, path: str) -> ModuleIndex | None:
        if path in self._indexes:
            return self._indexes[path]
        text = self.text(path)
        result: ModuleIndex | None = None
        if text is not None and path.endswith(".py"):
            tree = parse_python(text)
            if tree is None:
                self.problems[path] = "syntax: file could not be parsed"
            else:
                result = index_module(path, text, tree)
        self._indexes[path] = result
        return result

    def module_file(self, module: str) -> str | None:
        if module in self._module_files:
            return self._module_files[module]
        found: str | None = None
        if valid_module_name(module):
            for candidate in module_paths(module):
                if self.text(candidate) is not None:
                    found = candidate
                    break
        self._module_files[module] = found
        return found

    # .................................................................. symbols
    def resolve(self, module: str, name: str) -> Resolved | None:
        return self._resolve(module, name, 0, set(), (name,))

    def _resolve(
        self,
        module: str,
        name: str,
        depth: int,
        visited: set[tuple[str, str]],
        chain: tuple[str, ...],
    ) -> Resolved | None:
        if depth > _MAX_RESOLVE_DEPTH or (module, name) in visited:
            return None  # too deep or an import cycle
        visited.add((module, name))
        path = self.module_file(module)
        index = self.index(path) if path else None
        if index is not None:
            local = self.resolve_local(index, name, depth, visited, chain)
            if local is not None:
                return local
        submodule = f"{module}.{name}"
        sub_path = self.module_file(submodule)
        if sub_path is not None:
            return Resolved(sub_path, None, chain)
        return None

    def resolve_local(
        self,
        index: ModuleIndex,
        name: str,
        depth: int = 0,
        visited: set[tuple[str, str]] | None = None,
        chain: tuple[str, ...] | None = None,
    ) -> Resolved | None:
        """``name`` as seen from inside ``index`` (definition, alias or import)."""
        visited = visited if visited is not None else set()
        chain = chain or (name,)
        if depth > _MAX_RESOLVE_DEPTH:
            return None
        alias = index.aliases.get(name)
        if alias is not None and alias != name:
            head, _, rest = alias.partition(".")
            if not rest:
                target = self.resolve_local(index, head, depth + 1, visited, (*chain, head))
                if target is not None:
                    return target
            else:
                target = self.resolve_dotted(index, alias, depth + 1, visited, (*chain, alias))
                if target is not None:
                    return target
        definition = index.definition(name)
        if definition is not None:
            return Resolved(index.path, definition, chain)
        ref = index.imports.get(name)
        if ref is not None:
            if ref.name is None:
                path = self.module_file(ref.module)
                return Resolved(path, None, chain) if path else None
            return self._resolve(ref.module, ref.name, depth + 1, visited, chain)
        return None

    def resolve_dotted(
        self,
        index: ModuleIndex,
        dotted: str,
        depth: int = 0,
        visited: set[tuple[str, str]] | None = None,
        chain: tuple[str, ...] | None = None,
    ) -> Resolved | None:
        """``a.b.c`` from inside ``index``: modules are walked, then class members."""
        visited = visited if visited is not None else set()
        parts = dotted.split(".")
        chain = chain or (dotted,)
        # Longest import prefix first (``import a.b`` binds both ``a`` and ``a.b``).
        for cut in range(len(parts), 0, -1):
            prefix = ".".join(parts[:cut])
            if cut > 1 and prefix not in index.imports:
                continue
            current = self.resolve_local(index, prefix, depth, visited, chain)
            if current is None:
                continue
            for part in parts[cut:]:
                current = self.member(current, part, depth + 1, visited, chain)
                if current is None:
                    break
            if current is not None:
                return current
        return None

    def resolve_reference(self, index: ModuleIndex, dotted: str) -> Resolved | None:
        """Like ``resolve_dotted``; if the full chain does not resolve (e.g.
        ``PATTERN.match`` or ``Class.attribute``), the longest prefix that resolves to a
        *definition* is returned. Modules alone are never returned for a shortened chain."""
        found = self.resolve_dotted(index, dotted)
        if found is not None:
            return found
        parts = dotted.split(".")
        for cut in range(len(parts) - 1, 0, -1):
            prefix = self.resolve_dotted(index, ".".join(parts[:cut]))
            if prefix is not None and prefix.definition is not None:
                return prefix
        return None

    def member(
        self,
        owner: Resolved,
        name: str,
        depth: int = 0,
        visited: set[tuple[str, str]] | None = None,
        chain: tuple[str, ...] = (),
    ) -> Resolved | None:
        visited = visited if visited is not None else set()
        if owner.definition is None:  # attribute of a module
            module = module_name_of(owner.path)
            if module is None:
                return None
            return self._resolve(module, name, depth, visited, (*chain, name))
        if owner.definition.kind == "class":
            method = self.method(owner, name)
            if method is not None:
                return method
        return None

    def method(self, cls: Resolved, name: str, _depth: int = 0) -> Resolved | None:
        """``name`` defined on class ``cls`` or (depth-limited) on one of its bases."""
        if cls.definition is None or cls.definition.kind != "class" or _depth > 3:
            return None
        index = self.index(cls.path)
        if index is None:
            return None
        class_name = cls.definition.qualname
        found = index.methods.get(class_name, {}).get(name)
        if found is not None:
            return Resolved(cls.path, found, (*cls.chain, name))
        for base in index.class_bases.get(class_name, []):
            target = self.resolve_dotted(index, base)
            if target is not None and target.definition is not None and target != cls:
                inherited = self.method(target, name, _depth + 1)
                if inherited is not None:
                    return inherited
        return None


def parse_python(text: str) -> ast.Module | None:
    """Syntax tree of untrusted source, or ``None`` (never raises, never warns)."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # e.g. SyntaxWarning for invalid escapes
            return ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


# ------------------------------------------------------------------ usage inside a body
@dataclass(slots=True)
class Usage:
    """What a function body refers to, in source order (deduplicated)."""

    names: list[str] = field(default_factory=list)  # plain names and dotted chains
    constructed: list[str] = field(default_factory=list)  # ``X(...)`` callee expressions
    members: list[tuple[str, str]] = field(default_factory=list)  # (receiver expr, attribute)
    self_members: list[str] = field(default_factory=list)  # ``self.x`` / ``cls.x``

    def add(self, bucket: list, item: object) -> None:  # type: ignore[type-arg]
        if item not in bucket:
            bucket.append(item)


class UsageCollector(ast.NodeVisitor):
    """Collects references of a function (or any node) in a deterministic source order.

    Local variables assigned from a call (``v = Cls(...)``, ``with Cls() as v``) are tracked
    so that ``v.method()`` and ``v == x`` can be attributed to ``Cls``. Operators and some
    builtins are mapped to the special methods they invoke on their operand.
    """

    def __init__(self) -> None:
        self.usage = Usage()
        self._types: dict[str, str] = {}  # local variable -> constructor expression

    @classmethod
    def collect(cls, node: ast.AST) -> Usage:
        collector = cls()
        nodes = sorted(
            (n for n in ast.walk(node) if hasattr(n, "lineno")),
            key=lambda n: (getattr(n, "lineno", 0), getattr(n, "col_offset", 0)),
        )
        for child in nodes:  # first pass: variable types, in source order
            collector._learn_types(child)
        collector.visit(node)
        return collector.usage

    def _learn_types(self, node: ast.AST) -> None:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            callee = _dotted(node.value.func)
            if callee:
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        self._types.setdefault(target.id, callee)
        elif isinstance(node, ast.With | ast.AsyncWith):  # withitem nodes carry no position
            for item in node.items:
                if isinstance(item.context_expr, ast.Call) and isinstance(
                    item.optional_vars, ast.Name
                ):
                    callee = _dotted(item.context_expr.func)
                    if callee:
                        self._types.setdefault(item.optional_vars.id, callee)

    def receiver(self, node: ast.AST) -> str | None:
        """Constructor expression of the object ``node`` evaluates to, if known."""
        if isinstance(node, ast.Call):
            return _dotted(node.func)
        if isinstance(node, ast.Name):
            return self._types.get(node.id)
        return None

    # .................................................................. visitors
    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load):
            self.usage.add(self.usage.names, node.id)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        dotted = _dotted(node)
        if dotted is not None:
            head = dotted.split(".", 1)[0]
            if head in ("self", "cls"):
                self.usage.add(self.usage.self_members, dotted.split(".")[1])
            else:
                self.usage.add(self.usage.names, dotted)
                owner = self._types.get(head)
                if owner is not None and dotted.count(".") == 1:
                    self.usage.add(self.usage.members, (owner, node.attr))
            return
        owner = self.receiver(node.value)
        if owner is not None:
            self.usage.add(self.usage.members, (owner, node.attr))
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        callee = _dotted(node.func)
        if callee is not None:
            self.usage.add(self.usage.constructed, callee)
            builtin = _BUILTIN_DUNDERS.get(callee)
            if builtin and node.args:
                self._dunders(node.args[0], builtin)
        owner = self.receiver(node.func)
        if owner is not None:  # ``obj(...)``
            self.usage.add(self.usage.members, (owner, "__call__"))
        self.generic_visit(node)

    def visit_Compare(self, node: ast.Compare) -> None:
        left = node.left
        for op, right in zip(node.ops, node.comparators, strict=True):
            if isinstance(op, ast.In | ast.NotIn):
                self._dunders(right, ("__contains__",))
            else:
                names = _COMPARE_DUNDERS.get(type(op), ())
                self._dunders(left, names)
                self._dunders(right, names)
            left = right
        self.generic_visit(node)

    def visit_BinOp(self, node: ast.BinOp) -> None:
        name = _BINOP_DUNDERS.get(type(node.op))
        if name:
            self._dunders(node.left, (name,))
        self.generic_visit(node)

    def visit_Subscript(self, node: ast.Subscript) -> None:
        dunder = {ast.Load: "__getitem__", ast.Store: "__setitem__", ast.Del: "__delitem__"}
        self._dunders(node.value, (dunder.get(type(node.ctx), "__getitem__"),))
        self.generic_visit(node)

    def visit_For(self, node: ast.For) -> None:
        self._dunders(node.iter, ("__iter__",))
        self.generic_visit(node)

    def visit_comprehension(self, node: ast.comprehension) -> None:
        self._dunders(node.iter, ("__iter__",))
        self.generic_visit(node)

    def _dunders(self, operand: ast.AST, names: Iterable[str]) -> None:
        owner = self.receiver(operand)
        if owner is None:
            return
        for name in names:
            self.usage.add(self.usage.members, (owner, name))
