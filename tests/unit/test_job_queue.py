from __future__ import annotations

import asyncio

import pytest

from app.core.exceptions import QueueFullError
from app.core.logging import run_id_var
from app.workers.queue import InProcessJobQueue, JobQueue, RepairJob


async def test_jobs_are_processed_in_order() -> None:
    seen: list[str] = []

    async def handler(job: RepairJob) -> None:
        seen.append(job.run_id)

    queue = InProcessJobQueue(handler, maxsize=10)
    await queue.start()
    try:
        for i in range(5):
            queue.enqueue(RepairJob(run_id=f"r{i}"))
        await asyncio.wait_for(queue.join(), timeout=2)
    finally:
        await queue.stop()
    assert seen == [f"r{i}" for i in range(5)]


async def test_handler_failure_does_not_kill_worker() -> None:
    seen: list[str] = []

    async def handler(job: RepairJob) -> None:
        if job.run_id == "bad":
            raise RuntimeError("boom")
        seen.append(job.run_id)

    queue = InProcessJobQueue(handler)
    await queue.start()
    try:
        queue.enqueue(RepairJob("bad"))
        queue.enqueue(RepairJob("good"))
        await asyncio.wait_for(queue.join(), timeout=2)
        assert queue.is_running
    finally:
        await queue.stop()
    assert seen == ["good"]


async def test_full_queue_raises_instead_of_blocking() -> None:
    release = asyncio.Event()

    async def handler(_job: RepairJob) -> None:
        await release.wait()

    queue = InProcessJobQueue(handler, maxsize=1)
    await queue.start()
    try:
        queue.enqueue(RepairJob("a"))  # picked up by the worker
        await asyncio.sleep(0.01)
        queue.enqueue(RepairJob("b"))  # fills the queue
        assert queue.pending() == 1
        with pytest.raises(QueueFullError):
            queue.enqueue(RepairJob("c"))
    finally:
        release.set()
        await queue.stop()


async def test_enqueue_before_start_fails() -> None:
    queue = InProcessJobQueue()
    assert not queue.is_running
    assert queue.pending() == 0
    with pytest.raises(QueueFullError):
        queue.enqueue(RepairJob("x"))


async def test_run_id_is_bound_to_log_context() -> None:
    observed: list[str | None] = []

    async def handler(_job: RepairJob) -> None:
        observed.append(run_id_var.get())

    queue = InProcessJobQueue(handler, concurrency=2)
    await queue.start()
    try:
        queue.enqueue(RepairJob("ctx-run"))
        await asyncio.wait_for(queue.join(), timeout=2)
    finally:
        await queue.stop()
    assert observed == ["ctx-run"]


async def test_start_and_stop_are_idempotent_and_handler_swappable() -> None:
    seen: list[str] = []

    async def handler(job: RepairJob) -> None:
        seen.append(job.run_id)

    queue = InProcessJobQueue()
    assert isinstance(queue, JobQueue)
    queue.set_handler(handler)
    await queue.start()
    await queue.start()
    queue.enqueue(RepairJob("z"))
    await asyncio.wait_for(queue.join(), timeout=2)
    await queue.stop()
    await queue.stop()
    assert seen == ["z"]
    assert not queue.is_running


async def test_unconfigured_handler_drops_job() -> None:
    queue = InProcessJobQueue()
    await queue.start()
    try:
        queue.enqueue(RepairJob("dropped"))
        await asyncio.wait_for(queue.join(), timeout=2)
    finally:
        await queue.stop()


def test_concurrency_must_be_positive() -> None:
    with pytest.raises(ValueError, match="concurrency"):
        InProcessJobQueue(concurrency=0)
