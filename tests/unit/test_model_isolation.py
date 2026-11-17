"""FAZ 7D-1: model isolation (unload / verify / digest) and the memory guard."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.benchmark.config import MemoryGuard, ModelSpec
from app.benchmark.model_isolation import (
    MIB,
    MemorySnapshot,
    ModelIsolationError,
    OllamaModelManager,
    check_memory,
    memory_snapshot,
    switch_model,
    verify_before_trial,
)

A = "a" * 64
B = "b" * 64


class FakeManager:
    def __init__(self, installed: dict[str, str], loaded: list[str] | None = None) -> None:
        self.installed = installed
        self.state = list(loaded or [])
        self.digests = dict(installed)
        self.unloaded: list[str] = []
        self.stuck: set[str] = set()

    def loaded(self) -> list[dict[str, Any]]:
        return [
            {"name": m, "model": m, "digest": self.digests.get(m), "size": 100, "size_vram": 60}
            for m in self.state
        ]

    def installed_digest(self, model: str) -> str | None:
        return self.installed.get(model)

    def unload(self, model: str) -> dict[str, Any]:
        self.unloaded.append(model)
        if model not in self.stuck:
            self.state.remove(model)
        return {"unloaded": model not in self.stuck, "ms": 5}

    def load(self, model: str) -> dict[str, Any]:
        self.state.append(model)
        return {"status": "ok", "load_ms": 4000, "latency_ms": 4500}


def _spec(model: str = "m7", digest: str | None = B) -> ModelSpec:
    return ModelSpec(key="k7", provider="ollama", model=model, digest=digest)


def _memory(available_mib: int) -> MemorySnapshot:
    return MemorySnapshot(available_bytes=available_mib * MIB, total_bytes=16000 * MIB)


def test_switch_unloads_everything_then_loads_and_verifies_the_new_model() -> None:
    manager = FakeManager({"m3": A, "m7": B}, loaded=["m3"])
    event = switch_model(
        manager,
        _spec(),
        warm_up=lambda: manager.load("m7"),
        memory_probe=lambda: _memory(5000),
        gpu_probe=lambda: (2_000 * MIB, "available"),
    )
    assert manager.unloaded == ["m3"]
    assert manager.state == ["m7"]
    assert event["isolation"] == "verified"
    assert event["installed_digest"] == B
    assert event["load_ms"] == 4000
    assert event["warmup_latency_ms"] == 4500
    assert event["loaded"]["digest"] == B
    assert event["memory_after_unload"]["available_mib"] == 5000
    assert event["gpu_used_after_load_bytes"] == 2_000 * MIB
    json.dumps(event)  # stored in the run environment


def test_switch_refuses_when_a_model_cannot_be_unloaded() -> None:
    manager = FakeManager({"m3": A, "m7": B}, loaded=["m3"])
    manager.stuck.add("m3")
    with pytest.raises(ModelIsolationError, match="still loaded"):
        switch_model(manager, _spec(), warm_up=lambda: manager.load("m7"))
    assert "m7" not in manager.state  # never loaded next to the old model


def test_switch_refuses_a_wrong_installed_digest_before_loading() -> None:
    manager = FakeManager({"m7": A})
    with pytest.raises(ModelIsolationError, match="expected"):
        switch_model(manager, _spec(), warm_up=lambda: manager.load("m7"))
    assert manager.state == []


def test_switch_refuses_a_missing_model_and_never_pulls() -> None:
    manager = FakeManager({})
    with pytest.raises(ModelIsolationError, match="not installed"):
        switch_model(manager, _spec(), warm_up=lambda: manager.load("m7"))


def test_switch_refuses_failed_warm_up_and_wrong_loaded_model() -> None:
    manager = FakeManager({"m7": B, "other": A})
    with pytest.raises(ModelIsolationError, match="warm-up failed"):
        switch_model(manager, _spec(), warm_up=lambda: {"status": "failed", "error_code": "x"})

    def loads_other() -> dict[str, Any]:
        manager.state.append("other")
        return {"status": "ok"}

    with pytest.raises(ModelIsolationError, match="expected only"):
        switch_model(manager, _spec(), warm_up=loads_other)


def test_switch_refuses_a_loaded_digest_that_differs_from_the_installed_one() -> None:
    manager = FakeManager({"m7": B})

    def load_stale() -> dict[str, Any]:
        manager.state.append("m7")
        manager.digests["m7"] = A  # e.g. the tag was re-pointed while the old blob is loaded
        return {"status": "ok"}

    with pytest.raises(ModelIsolationError, match="loaded digest"):
        switch_model(manager, _spec(), warm_up=load_stale)


def test_verify_before_trial() -> None:
    manager = FakeManager({"m7": B, "m3": A}, loaded=["m7"])
    assert verify_before_trial(manager, _spec()) == {
        "model_loaded": True,
        "size_bytes": 100,
        "size_vram_bytes": 60,
    }
    manager.state = []  # keep-alive expired: allowed, recorded
    assert verify_before_trial(manager, _spec())["model_loaded"] is False
    manager.state = ["m7", "m3"]
    with pytest.raises(ModelIsolationError, match="other model"):
        verify_before_trial(manager, _spec())
    manager.state = ["m7"]
    manager.digests["m7"] = A
    with pytest.raises(ModelIsolationError, match="digest"):
        verify_before_trial(manager, _spec())


# ------------------------------------------------------------------ memory guard
def test_memory_guard_passes_immediately_without_sleeping() -> None:
    slept: list[float] = []
    result = check_memory(MemoryGuard(min_available_mib=768), lambda: _memory(800), slept.append)
    assert result == {"ok": True, "threshold_mib": 768, "readings_mib": [800]}
    assert slept == []


def test_memory_guard_waits_for_recovery() -> None:
    readings = iter([500, 600, 900])
    slept: list[float] = []
    guard = MemoryGuard(min_available_mib=768, recheck_seconds=15, rechecks=4)
    result = check_memory(guard, lambda: _memory(next(readings)), slept.append)
    assert result["ok"] is True
    assert result["readings_mib"] == [500, 600, 900]
    assert slept == [15, 15]


def test_memory_guard_stops_when_memory_never_recovers() -> None:
    slept: list[float] = []
    guard = MemoryGuard(min_available_mib=768, recheck_seconds=15, rechecks=4)
    result = check_memory(guard, lambda: _memory(700), slept.append)
    assert result["ok"] is False
    assert result["reason"] == "below_threshold"
    assert result["readings_mib"] == [700] * 5
    assert slept == [15] * 4


def test_memory_guard_is_fail_safe_when_memory_cannot_be_measured() -> None:
    result = check_memory(MemoryGuard(min_available_mib=768, rechecks=0), lambda: None)
    assert result == {
        "ok": False,
        "threshold_mib": 768,
        "readings_mib": [None],
        "reason": "memory_unavailable",
    }


def test_memory_snapshot_reads_this_machine() -> None:
    snapshot = memory_snapshot()
    if snapshot is None:
        pytest.skip("platform without a memory API")
    assert 0 < snapshot.available_bytes <= snapshot.total_bytes
    assert snapshot.as_dict()["available_mib"] == round(snapshot.available_bytes / MIB)


def test_real_guard_with_an_impossible_threshold_stops() -> None:
    if memory_snapshot() is None:
        pytest.skip("platform without a memory API")
    result = check_memory(MemoryGuard(min_available_mib=1_048_576, rechecks=0))
    assert result["ok"] is False
    assert result["reason"] == "below_threshold"


# ------------------------------------------------------------------ Ollama manager
def test_ollama_manager_reads_ps_and_tags_and_unloads() -> None:
    state = {"loaded": [{"name": "m7", "model": "m7", "digest": B, "size": 5, "size_vram": 2}]}
    posted: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": state["loaded"]})
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "m7", "digest": B}]})
        if request.url.path == "/api/generate":
            posted.append(json.loads(request.content))
            state["loaded"] = []
            return httpx.Response(200, json={"done": True})
        return httpx.Response(404)

    manager = OllamaModelManager("http://ollama", transport=httpx.MockTransport(handler))
    assert manager.loaded() == [
        {"name": "m7", "model": "m7", "digest": B, "size": 5, "size_vram": 2}
    ]
    assert manager.installed_digest("m7") == B
    assert manager.installed_digest("absent") is None
    assert manager.unload("m7")["unloaded"] is True
    assert posted == [{"model": "m7", "keep_alive": 0}]  # no prompt, no generation
    assert manager.loaded() == []
