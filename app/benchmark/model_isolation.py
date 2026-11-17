"""Model isolation and the memory guard for model comparisons (FAZ 7D-1).

Model isolation (``model_isolation: true``), at every model change and at the start of every
execution session:

1. unload every model Ollama has loaded (``keep_alive: 0``) and verify ``/api/ps`` is empty;
2. verify the installed digest of the next model (``/api/tags``) against ``ModelSpec.digest``;
3. load it with the warm-up request (load and warm-up time recorded on their own);
4. verify that exactly this model, with this digest, is loaded.

Before every trial ``verify_before_trial`` checks that no other model is loaded and the loaded
model (if any) has the expected digest. Any violation raises ``ModelIsolationError`` BEFORE the
trial starts; the executor then stops (resumable) instead of measuring the wrong model.
Inside a block the model is never unloaded on purpose.

Memory guard (``memory_guard``): see ``check_memory``. Thresholds come from the configuration
(part of its hash) and are never adapted during an experiment.

Every reading is a measurement or ``None``; nothing is estimated.
"""

from __future__ import annotations

import ctypes
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

import httpx

from app.benchmark.config import MemoryGuard, ModelSpec
from app.benchmark.connection_probe import unload_model
from app.llm.http_provider import build_http_client

MIB = 1024 * 1024


class ModelIsolationError(RuntimeError):
    """The wrong model (or an additional model) is loaded, or a digest does not match."""


# ------------------------------------------------------------------ memory
@dataclass(frozen=True, slots=True)
class MemorySnapshot:
    available_bytes: int
    total_bytes: int
    # Windows: commit limit / available commit (physical memory + page file);
    # Linux: swap total / free. ``None`` where the platform does not report it.
    commit_limit_bytes: int | None = None
    commit_available_bytes: int | None = None
    source: str = "unknown"

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["available_mib"] = round(self.available_bytes / MIB)
        return data


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def memory_snapshot() -> MemorySnapshot | None:
    """Available physical memory now (Windows ``GlobalMemoryStatusEx`` / Linux
    ``/proc/meminfo`` ``MemAvailable``); ``None`` if the platform offers neither."""
    windll: Any = getattr(ctypes, "windll", None)
    if windll is not None:
        status = _MemoryStatusEx()
        status.dwLength = ctypes.sizeof(_MemoryStatusEx)
        if windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return MemorySnapshot(
                available_bytes=int(status.ullAvailPhys),
                total_bytes=int(status.ullTotalPhys),
                commit_limit_bytes=int(status.ullTotalPageFile),
                commit_available_bytes=int(status.ullAvailPageFile),
                source="GlobalMemoryStatusEx",
            )
        return None
    meminfo = Path("/proc/meminfo")
    if not meminfo.is_file():
        return None
    values: dict[str, int] = {}
    for line in meminfo.read_text().splitlines():
        name, _, rest = line.partition(":")
        parts = rest.split()
        if parts and parts[0].isdigit():
            values[name] = int(parts[0]) * 1024
    if "MemAvailable" not in values or "MemTotal" not in values:
        return None
    return MemorySnapshot(
        available_bytes=values["MemAvailable"],
        total_bytes=values["MemTotal"],
        commit_limit_bytes=values.get("SwapTotal"),
        commit_available_bytes=values.get("SwapFree"),
        source="/proc/meminfo",
    )


def check_memory(
    guard: MemoryGuard,
    probe: Callable[[], MemorySnapshot | None] = memory_snapshot,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Pre-registered rule: ``ok`` iff the available memory is at least
    ``min_available_mib`` now, or recovers to it within ``rechecks`` re-reads spaced
    ``recheck_seconds`` apart. Unmeasurable memory is NOT ok (fail-safe: no trial is started
    without the guard being able to look)."""
    readings: list[int | None] = []
    threshold = guard.min_available_mib
    for index in range(guard.rechecks + 1):
        if index:
            sleep(guard.recheck_seconds)
        snapshot = probe()
        value = round(snapshot.available_bytes / MIB) if snapshot else None
        readings.append(value)
        if value is not None and value >= threshold:
            return {"ok": True, "threshold_mib": threshold, "readings_mib": readings}
    return {
        "ok": False,
        "threshold_mib": threshold,
        "readings_mib": readings,
        "reason": "memory_unavailable" if readings[-1] is None else "below_threshold",
    }


# ------------------------------------------------------------------ Ollama models
class ModelManager(Protocol):
    def loaded(self) -> list[dict[str, Any]]: ...
    def installed_digest(self, model: str) -> str | None: ...
    def unload(self, model: str) -> dict[str, Any]: ...


def _same(entry: dict[str, Any], model: str) -> bool:
    return entry.get("name") == model or entry.get("model") == model


class OllamaModelManager:
    """``/api/ps`` (loaded models), ``/api/tags`` (installed digests) and unloading."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._url = base_url
        self._timeout = timeout_seconds
        self._transport = transport

    def _get(self, path: str) -> dict[str, Any]:
        with build_http_client(self._url, self._timeout, transport=self._transport) as client:
            response = client.get(path)
            response.raise_for_status()
            data = response.json()
        return data if isinstance(data, dict) else {}

    def loaded(self) -> list[dict[str, Any]]:
        return [
            {k: m.get(k) for k in ("name", "model", "digest", "size", "size_vram")}
            for m in self._get("/api/ps").get("models") or []
        ]

    def installed_digest(self, model: str) -> str | None:
        for m in self._get("/api/tags").get("models") or []:
            if _same(m, model):
                return str(m.get("digest") or "") or None
        return None

    def unload(self, model: str) -> dict[str, Any]:
        return unload_model(
            self._url, model, timeout_seconds=self._timeout, transport=self._transport
        )


def _memory(probe: Callable[[], MemorySnapshot | None]) -> dict[str, Any] | None:
    snapshot = probe()
    return snapshot.as_dict() if snapshot else None


def switch_model(
    manager: ModelManager,
    spec: ModelSpec,
    *,
    warm_up: Callable[[], dict[str, Any]],
    memory_probe: Callable[[], MemorySnapshot | None] = memory_snapshot,
    gpu_probe: Callable[[], tuple[int | None, str]] | None = None,
    clock: Callable[[], float] = time.perf_counter,
) -> dict[str, Any]:
    """Unload everything, verify, load ``spec`` via ``warm_up``, verify name and digest.
    Returns the measured event; raises ``ModelIsolationError`` on any violation."""
    started = clock()
    before = manager.loaded()
    unloads = [{"model": m.get("name"), **manager.unload(str(m.get("name")))} for m in before]
    remaining = manager.loaded()
    if remaining:
        raise ModelIsolationError(
            f"models still loaded after unloading: {[m.get('name') for m in remaining]}"
        )
    unloaded_at = clock()
    memory_unloaded = _memory(memory_probe)
    gpu_unloaded = gpu_probe() if gpu_probe else (None, "unavailable")
    installed = manager.installed_digest(spec.model)
    if installed is None:
        raise ModelIsolationError(f"{spec.model} is not installed (never pulled automatically)")
    if spec.digest is not None and installed != spec.digest:
        raise ModelIsolationError(
            f"{spec.model}: installed digest {installed[:12]} != expected {spec.digest[:12]}"
        )
    warm = warm_up()
    if warm.get("status") != "ok":
        raise ModelIsolationError(f"{spec.model}: warm-up failed ({warm.get('error_code')})")
    loaded = manager.loaded()
    if len(loaded) != 1 or not _same(loaded[0], spec.model):
        raise ModelIsolationError(
            f"expected only {spec.model} loaded, found {[m.get('name') for m in loaded]}"
        )
    if loaded[0].get("digest") != installed:
        raise ModelIsolationError(
            f"{spec.model}: loaded digest {str(loaded[0].get('digest'))[:12]} != installed "
            f"{installed[:12]}"
        )
    gpu_loaded = gpu_probe() if gpu_probe else (None, "unavailable")
    return {
        "model_key": spec.key,
        "model": spec.model,
        "provider": spec.provider,
        "isolation": "verified",
        "unloaded_before": unloads,
        "unload_ms": round((unloaded_at - started) * 1000),
        "memory_after_unload": memory_unloaded,
        "gpu_used_after_unload_bytes": gpu_unloaded[0],
        "installed_digest": installed,
        "expected_digest": spec.digest,
        "warmup": warm,
        "load_ms": warm.get("load_ms"),
        "warmup_latency_ms": warm.get("latency_ms"),
        "loaded": loaded[0],
        "memory_after_load": _memory(memory_probe),
        "gpu_used_after_load_bytes": gpu_loaded[0],
        "gpu_status": gpu_loaded[1],
        "total_ms": round((clock() - started) * 1000),
    }


def verify_before_trial(manager: ModelManager, spec: ModelSpec) -> dict[str, Any]:
    """No other model loaded; the expected one, if loaded, has the expected digest. Whether it
    is still loaded is recorded (an expired keep-alive shows up as a reload in the call's
    ``load`` time)."""
    loaded = manager.loaded()
    others = [m.get("name") for m in loaded if not _same(m, spec.model)]
    if others:
        raise ModelIsolationError(f"other model(s) loaded before a {spec.key} trial: {others}")
    mine = next((m for m in loaded if _same(m, spec.model)), None)
    if mine is not None and spec.digest is not None and mine.get("digest") != spec.digest:
        raise ModelIsolationError(f"{spec.model}: loaded digest differs from the expected one")
    return {
        "model_loaded": mine is not None,
        "size_bytes": mine.get("size") if mine else None,
        "size_vram_bytes": mine.get("size_vram") if mine else None,
    }
