from __future__ import annotations

from pathlib import Path

import pytest

from app.domain.branches import is_repair_branch, is_safe_branch_name, repair_branch_name
from app.infrastructure.storage.artifacts import ArtifactPathError, ArtifactStore


def test_repair_branch_name() -> None:
    assert repair_branch_name(42) == "self-healing/fix-42"
    assert repair_branch_name(42, 2) == "self-healing/fix-42-2"
    with pytest.raises(ValueError, match="positive"):
        repair_branch_name(0)
    with pytest.raises(ValueError, match="suffix"):
        repair_branch_name(1, 1)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("self-healing/fix-1", True),
        ("self-healing/", True),
        ("main", False),
        ("feature/self-healing/x", False),
        ("Self-Healing/fix-1", False),
        (None, False),
        ("", False),
    ],
)
def test_is_repair_branch(name: str | None, expected: bool) -> None:
    assert is_repair_branch(name) is expected


@pytest.mark.parametrize("name", ["main", "self-healing/fix-1", "release/1.2.3", "a_b-c", "a" * 40])
def test_safe_branch_names(name: str) -> None:
    assert is_safe_branch_name(name)


@pytest.mark.parametrize(
    "name",
    [
        "",
        "../main",
        "a..b",
        "a//b",
        "/main",
        "main/",
        ".hidden",
        "-flag",
        "x.lock",
        "a b",
        "a~1",
        "a^",
        "a:b",
        "a@{1}",
        "a\\b",
        "x" * 201,
    ],
)
def test_unsafe_branch_names(name: str) -> None:
    assert not is_safe_branch_name(name)


def test_artifact_roundtrip(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path / "artifacts")
    path = store.write_json("run1", "logs.json", {"a": [1, "ğ"]})
    assert path.is_file()
    assert store.exists("run1", "logs.json")
    assert store.read_json("run1", "logs.json") == {"a": [1, "ğ"]}
    assert not store.exists("run1", "other.json")
    assert [p.name for p in path.parent.iterdir()] == ["logs.json"]  # no temp files left


@pytest.mark.parametrize(
    ("run_id", "name"),
    [
        ("../x", "a.json"),
        ("run/1", "a.json"),
        ("", "a.json"),
        ("run1", "../a.json"),
        ("run1", ".hidden"),
        ("run1", "a/b.json"),
        ("run1", "a\\b.json"),
        ("run1", "a..json"),
    ],
)
def test_artifact_paths_validated(tmp_path: Path, run_id: str, name: str) -> None:
    with pytest.raises(ArtifactPathError):
        ArtifactStore(tmp_path).path_for(run_id, name)


def test_failed_write_leaves_no_temp_file(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path)
    with pytest.raises(TypeError):
        store.write_json("run1", "bad.json", {object(): 1})  # non-str key: json.dump fails
    assert list((tmp_path / "run1").iterdir()) == []
