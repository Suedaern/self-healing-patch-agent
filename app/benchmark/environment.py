"""Reproducibility metadata: code version, environment, hardware and resource measurements.

Measurements that cannot be taken are recorded as ``None`` with a status (never estimated):
GPU memory needs ``nvidia-smi``; LLM memory comes from Ollama's ``/api/ps`` (``size`` and
``size_vram`` of the loaded model); container CPU/RAM come from the Docker runner.
"""

from __future__ import annotations

import ctypes
import os
import platform
import shutil
import subprocess
from dataclasses import asdict, dataclass
from importlib import metadata
from pathlib import Path
from typing import Any

import httpx

from app.agents.prompts import load_prompts
from app.services.context_builder import ContextBudget
from app.services.patch_service import PatchSettings

PACKAGES = ("fastapi", "pydantic", "sqlalchemy", "httpx", "alembic", "pytest", "PyYAML")
DETERMINISM_NOTE = (
    "A fixed seed and temperature 0 make Ollama outputs repeatable on the same machine, model "
    "file and Ollama version in most cases, but not guaranteed across hardware, drivers, "
    "thread counts, batching or library versions (floating-point non-associativity). Results "
    "are therefore reported over repetitions, not assumed deterministic."
)


def _run(args: list[str], cwd: Path | None = None, timeout: float = 20) -> str | None:
    executable = shutil.which(args[0])
    if executable is None:
        return None
    try:
        done = subprocess.run(  # noqa: S603 - fixed command, argument list, no shell
            [executable, *args[1:]], cwd=cwd, capture_output=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.decode("utf-8", errors="replace").strip() if done.returncode == 0 else None


def git_state(root: Path) -> tuple[str | None, bool | None]:
    commit = _run(["git", "rev-parse", "HEAD"], cwd=root)
    if commit is None:
        return None, None
    status = _run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=root)
    return commit, bool(status)


class _MemoryStatus(ctypes.Structure):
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


def total_memory_bytes() -> int | None:
    windll: Any = getattr(ctypes, "windll", None)
    if windll is not None:  # Windows
        status = _MemoryStatus()
        status.dwLength = ctypes.sizeof(_MemoryStatus)
        if windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return int(status.ullTotalPhys)
        return None
    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        for line in meminfo.read_text().splitlines():
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) * 1024
    sysconf: Any = getattr(os, "sysconf", None)  # POSIX only (macOS)
    try:
        return int(sysconf("SC_PAGE_SIZE") * sysconf("SC_PHYS_PAGES"))
    except (ValueError, OSError, TypeError):
        return None


@dataclass(frozen=True, slots=True)
class GpuReading:
    status: str  # "available" / "unavailable"
    used_bytes: int | None = None
    total_bytes: int | None = None
    name: str | None = None


def gpu_reading() -> GpuReading:
    """NVIDIA GPUs via nvidia-smi; anything else is reported as unavailable (never guessed)."""
    out = _run(
        ["nvidia-smi", "--query-gpu=name,memory.used,memory.total", "--format=csv,noheader,nounits"]
    )
    if not out:
        return GpuReading("unavailable")
    first = out.splitlines()[0].split(",")
    try:
        return GpuReading(
            "available",
            used_bytes=int(float(first[1])) * 1024 * 1024,
            total_bytes=int(float(first[2])) * 1024 * 1024,
            name=first[0].strip(),
        )
    except (IndexError, ValueError):
        return GpuReading("unavailable")


def ollama_models(base_url: str, *, client: httpx.Client | None = None) -> dict[str, str]:
    """Installed models -> digest. Empty dict if Ollama is unreachable. Never pulls."""
    http = client or httpx.Client(timeout=10)
    try:
        response = http.get(f"{base_url.rstrip('/')}/api/tags")
        response.raise_for_status()
        return {m["name"]: m.get("digest", "") for m in response.json().get("models", [])}
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return {}
    finally:
        if client is None:
            http.close()


def ollama_loaded_memory(
    base_url: str, model: str, *, client: httpx.Client | None = None
) -> tuple[int | None, int | None]:
    """(total bytes, VRAM bytes) of a loaded model from /api/ps, or (None, None)."""
    http = client or httpx.Client(timeout=10)
    try:
        response = http.get(f"{base_url.rstrip('/')}/api/ps")
        response.raise_for_status()
        for item in response.json().get("models", []):
            if item.get("name") == model or item.get("model") == model:
                return int(item.get("size") or 0) or None, int(item.get("size_vram") or 0)
    except (httpx.HTTPError, ValueError, TypeError):
        pass
    finally:
        if client is None:
            http.close()
    return None, None


def ollama_version(base_url: str, *, client: httpx.Client | None = None) -> str | None:
    http = client or httpx.Client(timeout=10)
    try:
        response = http.get(f"{base_url.rstrip('/')}/api/version")
        response.raise_for_status()
        return str(response.json().get("version"))
    except (httpx.HTTPError, ValueError, TypeError):
        return None
    finally:
        if client is None:
            http.close()


def docker_image(image: str) -> dict[str, Any]:
    out = _run(["docker", "image", "inspect", "--format", "{{.Id}}|{{json .RepoDigests}}", image])
    server = _run(["docker", "version", "--format", "{{.Server.Version}}"])
    if not out:
        return {"image": image, "available": False, "server_version": server}
    image_id, _, digests = out.partition("|")
    return {
        "image": image,
        "available": True,
        "image_id": image_id,
        "repo_digests": digests,
        "server_version": server,
    }


def prompt_identity(analysis_version: str, patch_version: str) -> dict[str, Any]:
    result = {}
    for version in (analysis_version, patch_version):
        prompts = load_prompts(version)
        result[version] = prompts.sha256
    return result


MEASUREMENT_NOTES = {
    "container_cpu_memory": "docker stats of the test container (peak); null if not sampled",
    "llm_memory_vram": "Ollama /api/ps after the trial (size, size_vram); null if unavailable",
    "gpu_memory": "nvidia-smi used memory after the trial; 'unavailable' without nvidia-smi",
    "llm_process_cpu": "not measured (no portable probe); reported as unavailable",
    "llm_timings": "Ollama load/prompt_eval/eval/total durations per call; null if not reported",
}


def capture_environment(
    *,
    root: Path,
    runner: str,
    image: str,
    ollama_url: str | None,
    patch_prompt_version: str,
    system_version: dict[str, str] | None = None,
) -> dict[str, Any]:
    gpu = gpu_reading()
    packages: dict[str, str | None] = {}
    for name in PACKAGES:
        try:
            packages[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            packages[name] = None
    budget = ContextBudget()
    return {
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "packages": packages,
        "hardware": {
            "machine": platform.machine(),
            "processor": platform.processor() or None,
            "cpu_count": os.cpu_count(),
            "memory_bytes": total_memory_bytes(),
            "gpu": asdict(gpu),
        },
        "test_runner": runner,
        "docker": docker_image(image) if runner == "docker" else None,
        "ollama_version": ollama_version(ollama_url) if ollama_url else None,
        "prompts": prompt_identity("analysis-v1", patch_prompt_version),
        "context_budget": {
            "window_lines": budget.window_lines,
            "max_file_bytes": budget.max_file_bytes,
            "max_snippet_chars": budget.max_snippet_chars,
            "max_files": budget.max_files,
            "max_tokens": budget.max_tokens,
            "patch_max_context_chars": PatchSettings().max_context_chars,
        },
        "system_version": system_version,
        "measurement_notes": MEASUREMENT_NOTES,
        "determinism_note": DETERMINISM_NOTE,
    }
