"""memory-guard-v2: memory protection during a trial (FAZ 8C-2D-1).

memory-guard-v1 (``model_isolation.check_memory``, unchanged) reads the available memory once
before each trial. The pilot audit (FAZ 8C-2C) showed every dip below the threshold happened
outside that reading: while the 7B model was loading and during long LLM calls. v2 keeps the
v1 rule and closes those gaps; the threshold, re-reads and their spacing are the same
pre-registered values.

State machine of one trial (``TrialMemoryMonitor``)::

    pre-trial check (v1 rule) --fail--> STOPPED (trial stays PENDING, nothing started)
          | ok
    [model switch + load] -> post-load check --fail--> STOPPED (PENDING)
          | ok
    RUNNING: background sampling every ``monitor_seconds`` (min, gaps, episodes)
          |-- before every LLM call / test run: gate = v1 rule on a fresh reading
          |       fail --> ABORTED (MemoryPressureAbort; trial back to PENDING, the partial
          |                execution is recorded as ABORTED_MEMORY, the session stops)
          |-- during a Docker test: continuous pressure >= ``cancel_after_seconds``
          |       --> the runner's cancel hook kills the container (docker kill + removal,
          |           the runner's normal cancellation path) --> ABORTED as above
          |-- during an LLM call: NOT cancelled (see below); the dip is recorded and the next
          |       gate decides
          v
    COMPLETED (``memory_monitor`` summary stored with the trial; recovered dips are reported
    as ``pressure_during_trial``, never hidden)

Why an LLM call is not cancelled: the HTTP client is synchronous and not thread-safe, so the
only way to interrupt it would be closing its connection from the monitor thread while the
trial thread uses it; and cancelling the request does not release the model weights Ollama
keeps loaded. A Docker test, in contrast, has a cooperative ``cancel_check`` whose path kills
and removes the container. ``MemoryPressureAbort`` derives from ``BaseException`` so the repair
pipeline's ``except Exception`` handlers cannot turn an abort into a trial outcome; the existing
``except BaseException`` blocks only clean up and re-raise.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

from app.benchmark.config import MemoryGuard
from app.benchmark.model_isolation import MIB, MemorySnapshot, check_memory
from app.domain.testing import CancelCheck, ProjectTestRunner, TestRunResult

MEMORY_GUARD_V2 = "memory-guard-v2"

__all__ = ["MEMORY_GUARD_V2", "GatedTestRunner", "MemoryPressureAbort", "TrialMemoryMonitor"]


class MemoryPressureAbort(BaseException):  # noqa: N818 - control-flow signal, like KeyboardInterrupt
    """Stop the running trial before (or instead of) a heavy operation."""

    def __init__(self, phase: str, check: dict[str, Any]) -> None:
        super().__init__(f"memory guard stopped the trial at {phase}: {check}")
        self.phase = phase
        self.check = check


class TrialMemoryMonitor:
    """Samples memory during one trial and applies the guard before heavy operations."""

    def __init__(
        self,
        guard: MemoryGuard,
        probe: Callable[[], MemorySnapshot | None],
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.guard = guard
        self._probe = probe
        self._sleep = sleep
        self._clock = clock
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._started = clock()
        self._samples: list[tuple[float, int | None]] = []
        self._below_since: float | None = None
        self.gates: list[dict[str, Any]] = []
        self.cancelled_by_guard = False

    # ------------------------------------------------------------------ sampling
    def sample(self) -> int | None:
        snapshot = self._probe()
        value = round(snapshot.available_bytes / MIB) if snapshot else None
        now = self._clock()
        with self._lock:
            self._samples.append((now - self._started, value))
            if value is None or value < self.guard.min_available_mib:
                if self._below_since is None:
                    self._below_since = now
            else:
                self._below_since = None
        return value

    def _loop(self) -> None:
        while not self._stop.wait(self.guard.monitor_seconds):
            self.sample()

    def start(self) -> None:
        self.sample()
        self._thread = threading.Thread(target=self._loop, name="memory-monitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=max(5.0, 2 * self.guard.monitor_seconds))
            self._thread = None

    # ------------------------------------------------------------------ decisions
    def pressure_seconds(self) -> float:
        with self._lock:
            return 0.0 if self._below_since is None else self._clock() - self._below_since

    def cancel_requested(self) -> bool:
        """For the Docker runner's cancel hook: continuous pressure long enough."""
        if self._below_since is not None and self.pressure_seconds() >= (
            self.guard.cancel_after_seconds
        ):
            self.cancelled_by_guard = True
            return True
        return False

    def gate(self, phase: str) -> None:
        """v1 rule on a fresh reading before a new heavy operation; raises on failure."""
        check = check_memory(self.guard, self._probe, self._sleep)
        entry = {"phase": phase, "at_s": round(self._clock() - self._started, 3), **check}
        self.gates.append(entry)
        if not check["ok"]:
            raise MemoryPressureAbort(phase, entry)

    # ------------------------------------------------------------------ record
    def summary(self) -> dict[str, Any]:
        with self._lock:
            samples = list(self._samples)
        threshold = self.guard.min_available_mib
        values = [v for _t, v in samples if v is not None]
        gaps = [b[0] - a[0] for a, b in zip(samples, samples[1:], strict=False)]
        episodes: list[dict[str, Any]] = []
        for t, v in samples:
            low = v is None or v < threshold
            if low and episodes and episodes[-1]["open"]:
                episodes[-1].update(end_s=round(t, 3), samples=episodes[-1]["samples"] + 1)
                if v is not None:
                    current = episodes[-1]["min_available_mib"]
                    episodes[-1]["min_available_mib"] = v if current is None else min(current, v)
            elif low:
                episodes.append(
                    {"start_s": round(t, 3), "end_s": round(t, 3), "samples": 1,
                     "min_available_mib": v, "open": True}  # fmt: skip
                )
            elif episodes:
                episodes[-1]["open"] = False
        for episode in episodes:
            episode.pop("open")
        return {
            "version": MEMORY_GUARD_V2,
            "threshold_mib": threshold,
            "monitor_seconds": self.guard.monitor_seconds,
            "samples": len(samples),
            "unmeasurable_samples": sum(1 for _t, v in samples if v is None),
            "max_gap_s": round(max(gaps), 3) if gaps else None,
            "min_available_mib": min(values) if values else None,
            "below_threshold_samples": sum(1 for _t, v in samples if v is None or v < threshold),
            "episodes": episodes,
            "pressure_during_trial": bool(episodes),
            "gates": self.gates,
            "cancelled_by_guard": self.cancelled_by_guard,
        }


class GatedTestRunner:
    """Test runner wrapper: guard before every run, cancel on sustained pressure."""

    def __init__(self, inner: ProjectTestRunner, monitor: TrialMemoryMonitor) -> None:
        self._inner = inner
        self._monitor = monitor

    @property
    def name(self) -> str:
        return self._inner.name

    def __getattr__(self, item: str) -> Any:  # health_check etc. pass through
        return getattr(self._inner, item)

    def run(
        self,
        archive: bytes,
        *,
        ref: str,
        label: str,
        cancel_check: CancelCheck | None = None,
    ) -> TestRunResult:
        self._monitor.gate(f"test_run:{label}")

        def cancel() -> bool:
            return bool(cancel_check and cancel_check()) or self._monitor.cancel_requested()

        result = self._inner.run(archive, ref=ref, label=label, cancel_check=cancel)
        if self._monitor.cancelled_by_guard:
            raise MemoryPressureAbort(
                f"test_run_cancelled:{label}",
                {"ok": False, "reason": "sustained_pressure_during_test",
                 "pressure_seconds": round(self._monitor.pressure_seconds(), 3),
                 "test_status": result.status.value},  # fmt: skip
            )
        return result
