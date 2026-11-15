"""Background job queue abstraction.

The webhook endpoint only *enqueues* a ``RepairJob`` and returns immediately; the repair
pipeline runs in a worker. ``JobQueue`` is a protocol so the in-process implementation can be
swapped for an external broker (e.g. Redis/RQ, Celery) without touching callers.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable

from app.core.exceptions import QueueFullError
from app.core.logging import run_id_var

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RepairJob:
    run_id: str
    # "repair": full pipeline for a RECEIVED run; "pull_request": (re)publish a VERIFIED run.
    kind: Literal["repair", "pull_request"] = "repair"


JobHandler = Callable[[RepairJob], Awaitable[None]]


@runtime_checkable
class JobQueue(Protocol):
    @property
    def is_running(self) -> bool: ...

    def pending(self) -> int: ...

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    def enqueue(self, job: RepairJob) -> None: ...


async def _unconfigured_handler(job: RepairJob) -> None:
    logger.warning("no job handler configured; job dropped", extra={"run_id": job.run_id})


class InProcessJobQueue:
    """Bounded asyncio queue with a fixed pool of worker tasks.

    * ``enqueue`` never blocks: a full queue raises ``QueueFullError`` (-> HTTP 503) so
      GitHub will see a failed delivery instead of a hanging request.
    * A failing handler is logged and does not kill its worker.
    * Jobs are lost on process exit; ``RunService.recover_interrupted_runs`` handles that.
    """

    def __init__(
        self,
        handler: JobHandler = _unconfigured_handler,
        *,
        maxsize: int = 100,
        concurrency: int = 1,
    ) -> None:
        if concurrency < 1:
            raise ValueError("concurrency must be >= 1")
        self._handler = handler
        self._maxsize = maxsize
        self._concurrency = concurrency
        self._queue: asyncio.Queue[RepairJob] | None = None
        self._workers: list[asyncio.Task[None]] = []

    @property
    def is_running(self) -> bool:
        return bool(self._workers) and all(not w.done() for w in self._workers)

    def pending(self) -> int:
        return self._queue.qsize() if self._queue else 0

    def set_handler(self, handler: JobHandler) -> None:
        self._handler = handler

    async def start(self) -> None:
        if self._workers:
            return
        self._queue = asyncio.Queue(maxsize=self._maxsize)
        self._workers = [
            asyncio.create_task(self._worker(i), name=f"repair-worker-{i}")
            for i in range(self._concurrency)
        ]
        logger.info("job queue started", extra={"concurrency": self._concurrency})

    async def stop(self) -> None:
        for worker in self._workers:
            worker.cancel()
        for worker in self._workers:
            with contextlib.suppress(asyncio.CancelledError):
                await worker
        self._workers = []
        logger.info("job queue stopped")

    def enqueue(self, job: RepairJob) -> None:
        if self._queue is None or not self.is_running:
            raise QueueFullError("job queue is not running")
        try:
            self._queue.put_nowait(job)
        except asyncio.QueueFull as exc:
            raise QueueFullError(f"job queue full (maxsize={self._maxsize})") from exc

    async def join(self) -> None:
        """Wait until all queued jobs are processed (used by tests and graceful shutdown)."""
        if self._queue is not None:
            await self._queue.join()

    async def _worker(self, index: int) -> None:
        assert self._queue is not None  # noqa: S101 - set in start()
        while True:
            job = await self._queue.get()
            token = run_id_var.set(job.run_id)
            try:
                await self._handler(job)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("job handler failed", extra={"worker": index})
            finally:
                run_id_var.reset(token)
                self._queue.task_done()
