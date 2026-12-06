import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextvars import Context
from dataclasses import dataclass
from typing import Generic, TypeVar


Input = TypeVar("Input")
Output = TypeVar("Output")

logger = logging.getLogger(__name__)


@dataclass
class BatchJob(Generic[Input, Output]):
    value: Input
    future: asyncio.Future[Output]
    request_id: str


class AsyncBatcher(Generic[Input, Output]):
    def __init__(
        self,
        processor: Callable[[list[Input]], Awaitable[list[Output]]],
        *,
        max_batch_size: int = 2,
        max_queue_size: int = 16,
        batch_window: float = 0.03,
        name: str = "embedding",
    ):
        if max_batch_size < 1 or max_queue_size < 1 or batch_window < 0:
            raise ValueError("Invalid batching settings")

        self._processor = processor
        self._max_batch_size = max_batch_size
        self._batch_window = batch_window
        self._queue: asyncio.Queue[BatchJob[Input, Output]] = asyncio.Queue(
            maxsize=max_queue_size
        )
        self._worker_task: asyncio.Task | None = None
        self._closed = False
        self._name = name

    def start(self) -> None:
        if self._closed:
            raise RuntimeError("Batcher is closed")
        if self._worker_task is None:
            self._worker_task = asyncio.create_task(
                self._worker(),
                name=f"{self._name}-batcher",
                context=Context(),
            )

    async def submit(
        self,
        value: Input,
        *,
        timeout: float | None = None,
        request_id: str = "-",
    ) -> Output:
        if self._closed or self._worker_task is None:
            raise RuntimeError("Batcher is not running")
        if self._worker_task.done():
            raise RuntimeError("Batch worker stopped")
        if timeout is not None and timeout <= 0:
            raise TimeoutError("Batch request budget exhausted")

        future = asyncio.get_running_loop().create_future()
        job = BatchJob(value, future, request_id)

        try:
            self._queue.put_nowait(job)
        except asyncio.QueueFull as error:
            raise TimeoutError(f"{self._name} queue is full") from error

        try:
            if timeout is None:
                return await future
            return await asyncio.wait_for(future, timeout)
        finally:
            if not future.done():
                future.cancel()

    async def _worker(self) -> None:
        loop = asyncio.get_running_loop()

        while True:
            first = await self._queue.get()
            jobs = [first]

            try:
                deadline = loop.time() + self._batch_window

                while len(jobs) < self._max_batch_size:
                    try:
                        job = self._queue.get_nowait()
                    except asyncio.QueueEmpty:
                        remaining = deadline - loop.time()
                        if remaining <= 0:
                            break

                        try:
                            job = await asyncio.wait_for(
                                self._queue.get(),
                                timeout=remaining,
                            )
                        except TimeoutError:
                            break

                    jobs.append(job)

                active_jobs = [
                    job for job in jobs if not job.future.done()
                ]
                if not active_jobs:
                    continue

                started = loop.time()
                request_ids = [job.request_id for job in active_jobs]

                logger.info(
                    "Batch start | name=%s | size=%s | request_ids=%s",
                    self._name,
                    len(active_jobs),
                    request_ids,
                )

                results = await self._processor(
                    [job.value for job in active_jobs]
                )

                if len(results) != len(active_jobs):
                    raise ValueError(
                        "Batch processor returned an unexpected result count"
                    )

                for job, result in zip(active_jobs, results, strict=True):
                    if not job.future.done():
                        job.future.set_result(result)

                logger.info(
                    "Batch finished | name=%s | size=%s | duration=%.3fs "
                    "| request_ids=%s",
                    self._name,
                    len(active_jobs),
                    loop.time() - started,
                    request_ids,
                )

            except asyncio.CancelledError:
                for job in jobs:
                    if not job.future.done():
                        job.future.cancel()
                raise

            except Exception as error:
                logger.exception(
                    "Batch failed | name=%s | request_ids=%s",
                    self._name,
                    [job.request_id for job in jobs],
                )
                for job in jobs:
                    if not job.future.done():
                        job.future.set_exception(error)

            finally:
                for _ in jobs:
                    self._queue.task_done()

    async def close(self) -> None:
        self._closed = True

        if self._worker_task is None:
            return

        await self._queue.join()
        self._worker_task.cancel()
        await asyncio.gather(self._worker_task, return_exceptions=True)
        self._worker_task = None