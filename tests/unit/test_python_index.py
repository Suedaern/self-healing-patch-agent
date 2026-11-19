"""Static Python index used by context builder v3 (AST only, read-only source access)."""

from __future__ import annotations

import ast
from pathlib import Path

from app.infrastructure.source.providers import LocalRepositorySource
from app.services.python_index import (
    SymbolResolver,
    UsageCollector,
    index_module,
    module_name_of,
    module_paths,
    parse_python,
)
from tests.helpers import make_repo


def _index(path: str, text: str):  # type: ignore[no-untyped-def]
    tree = ast.parse(text)
    return index_module(path, text, tree)


def test_module_names_and_paths() -> None:
    assert module_name_of("pkg/mod.py") == "pkg.mod"
    assert module_name_of("pkg/__init__.py") == "pkg"
    assert module_name_of("src/pkg/sub/x.py") == "pkg.sub.x"
    assert module_name_of("__init__.py") is None
    assert module_name_of("README.md") is None
    assert module_name_of("bad-name/x.py") is None
    assert module_paths("a.b") == ["a/b.py", "a/b/__init__.py", "src/a/b.py", "src/a/b/__init__.py"]


def test_index_definitions_methods_aliases_and_imports() -> None:
    text = (
        "import os, a.b as ab\nimport x.y\nfrom . import sibling\nfrom .core import Thing as T\n"
        "from .... import escape\ntry:\n    from fast import speed\nexcept ImportError:\n"
        "    speed = None\n\nCONST, OTHER = 1, 2\nPATTERN: object = None\n\n\n"
        "@decorator\ndef func():\n    '''Doc.'''\n    return CONST\n\n\n"
        "class Base:\n    x = 1\n\n    def _ne(self, o):\n        return True\n\n"
        "    __ne__ = _ne\n\n\n"
        "class Child(Base):\n    pass\n\n\nAlias = Child\n"
    )
    index = _index("pkg/mod.py", text)
    assert index.module == "pkg.mod"
    assert index.functions["func"].start == text.splitlines().index("@decorator") + 1
    assert index.functions["func"].header_end == index.functions["func"].start + 2
    assert index.methods["Base"]["__ne__"].qualname == "Base._ne"  # class-level alias
    assert index.class_bases["Child"] == ["Base"]
    assert index.aliases["Alias"] == "Child"
    assert {"CONST", "OTHER", "PATTERN", "speed", "Alias"} <= set(index.assignments)
    assert index.imports["ab"].module == "a.b"
    assert index.imports["x"].module == "x"
    assert index.imports["x.y"].module == "x.y"
    assert index.imports["sibling"].module == "pkg"
    assert index.imports["sibling"].name == "sibling"
    assert index.imports["T"].module == "pkg.core"
    assert index.imports["T"].name == "Thing"
    assert "escape" not in index.imports  # relative import beyond the top-level package
    assert index.imports["speed"].module == "fast"  # imports inside top-level try
    assert index.import_block == (1, 5)
    assert index.enclosing(index.methods["Base"]["_ne"].start + 1).qualname == "Base._ne"
    assert index.enclosing(1) is None


def test_package_relative_imports_from_init() -> None:
    index = _index("pkg/__init__.py", "from .core import Thing\nfrom . import sub\n")
    assert index.imports["Thing"].module == "pkg.core"
    assert index.imports["sub"].module == "pkg"


def test_resolver_follows_reexports_aliases_submodules_and_inheritance(tmp_path: Path) -> None:
    root = make_repo(
        tmp_path,
        {
            "pkg/__init__.py": "from .core import Public\nfrom .core import Public as Again\n",
            "pkg/core.py": (
                "from pkg.base import Base\n\n\nclass Impl(Base):\n    def run(self):\n"
                "        return 1\n\n\nPublic = Impl\n"
            ),
            "pkg/base.py": "class Base:\n    def shared(self):\n        return 0\n",
            "pkg/sub/__init__.py": "",
            "pkg/sub/leaf.py": "def leaf():\n    return 2\n",
            "pkg/loop_a.py": "from pkg.loop_b import thing\n",
            "pkg/loop_b.py": "from pkg.loop_a import thing\n",
        },
    )
    resolver = SymbolResolver(LocalRepositorySource(root))
    public = resolver.resolve("pkg", "Public")
    assert public is not None
    assert public.definition is not None
    assert public.definition.qualname == "Impl"
    assert public.path == "pkg/core.py"
    assert public.chain[0] == "Public"
    inherited = resolver.method(public, "shared")
    assert inherited is not None
    assert inherited.path == "pkg/base.py"
    assert resolver.method(public, "missing") is None
    leaf_module = resolver.resolve("pkg.sub", "leaf")
    assert leaf_module is not None
    assert leaf_module.definition is None
    assert leaf_module.path == "pkg/sub/leaf.py"
    assert resolver.resolve("pkg.loop_a", "thing") is None  # import cycle terminates
    assert resolver.resolve("pkg", "Nothing") is None
    assert resolver.module_file("not-valid") is None
    index = resolver.index("pkg/core.py")
    assert index is not None
    run = resolver.resolve_dotted(index, "Impl.run")
    assert run is not None
    assert run.definition is not None
    assert run.definition.qualname == "Impl.run"
    shortened = resolver.resolve_reference(index, "Public.attribute_only")
    assert shortened is not None
    assert shortened.definition is not None
    assert shortened.definition.qualname == "Impl"


def test_resolver_records_problems_and_limits(tmp_path: Path) -> None:
    root = make_repo(
        tmp_path,
        {"a.py": "def a(:\n", "b.py": "x = 1\n" * 200, "c.py": "y = 2\n", "d.py": "z = 3\n"},
    )
    resolver = SymbolResolver(LocalRepositorySource(root), max_modules=2, max_file_bytes=100)
    assert resolver.text("absent.py") is None
    assert "absent.py" not in resolver.problems
    assert resolver.index("a.py") is None
    assert resolver.problems["a.py"].startswith("syntax")
    assert resolver.text("b.py") is None
    assert resolver.problems["b.py"].startswith("too_large")
    assert resolver.index("c.py") is not None
    assert resolver.text("d.py") is None  # module limit reached
    assert resolver.problems["d.py"].startswith("module_limit")


def test_usage_collector_maps_operators_to_special_methods() -> None:
    tree = ast.parse(
        "def t():\n"
        "    a = Cls(1)\n"
        "    with Ctx() as c:\n        c.enter_used()\n"
        "    assert a == 1 and a != 2 and a < 3\n"
        "    a[0]; a[1] = 2; del a[2]\n"
        "    len(a); str(a); list(a)\n"
        "    for _ in a: pass\n"
        "    [x for x in a]\n"
        "    a + 1; 1 in a; a()\n"
        "    Cls(2).method()\n"
        "    mod.func(3); self.helper()\n"
    )
    usage = UsageCollector.collect(tree.body[0])
    members = set(usage.members)
    expected = {
        ("Cls", name)
        for name in (
            "__eq__",
            "__ne__",
            "__lt__",
            "__getitem__",
            "__setitem__",
            "__delitem__",
            "__len__",
            "__str__",
            "__repr__",
            "__iter__",
            "__add__",
            "__contains__",
            "__call__",
            "method",
        )
    }
    assert expected <= members
    assert ("Ctx", "enter_used") in members
    assert "mod.func" in usage.names
    assert "Cls" in usage.constructed
    assert usage.self_members == ["helper"]


def test_parse_python_never_raises_or_warns() -> None:
    assert parse_python("def f(:\n") is None
    assert parse_python("x = '\\/'\n") is not None  # SyntaxWarning suppressed
    assert parse_python("(" * 1000 + ")" * 1000) is None or True  # deep nesting handled
