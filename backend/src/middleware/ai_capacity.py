import asyncio
import logging
from contextvars import ContextVar, copy_context
from functools import partial
from time import perf_counter

from starlette.responses import JSONResponse

from src.ai.rag_trace import model_event

_gpu_lock = asyncio.Lock()
_cpu_lock = asyncio.Lock()

model_deadline = ContextVar("model_deadline", default=None)
_rag_jobs = set()
_draining = set()
logger = logging.getLogger(__name__)


def remaining_model_time(limit=None):
    """Share the request budget with synchronous decoders and their retries."""
    deadline = model_deadline.get()
    if deadline is None:
        return limit
    remaining = deadline - perf_counter()
    if remaining <= 0:
        raise TimeoutError("RAG model budget exhausted")
    return min(limit, remaining) if limit else remaining


async def run_model(function, *args, resource='gpu', **kwargs):
    deadline = model_deadline.get()
    if deadline is None:
        return await _run_model(function, *args, resource=resource, **kwargs)
    remaining = deadline - perf_counter()
    if remaining <= 0 or len(_rag_jobs) >= 16:
        raise TimeoutError("RAG model budget exhausted")
    if resource == "gpu" and _draining:
        raise TimeoutError("GPU still finishing a cancelled request")

    task = asyncio.create_task(_run_model(function, *args, resource=resource, **kwargs))
    _rag_jobs.add(task)
    def finish(done):
        _rag_jobs.discard(done)
        if not done.cancelled():
            done.exception()
    task.add_done_callback(finish)
    try:
        return await asyncio.wait_for(asyncio.shield(task), remaining)
    except (TimeoutError, asyncio.CancelledError):
        task.cancel()
        raise


async def wait_for_model_workers(timeout: float = 120) -> None:
    """В последовательном замере не тратим бюджет следующего вопроса на предыдущий."""
    if _rag_jobs:
        _, pending = await asyncio.wait(tuple(_rag_jobs), timeout=timeout)
        if pending:
            raise RuntimeError("Вычисление не завершилось после отмены. Прогон остановлен.")


async def _run_model(function, *args, resource='gpu', **kwargs):
    _model_lock = _gpu_lock if resource == 'gpu' else _cpu_lock
    queued = perf_counter()
    operation = getattr(function, "__qualname__", type(function).__name__)
    event = model_event("operations", operation=operation, resource=resource)
    async with _model_lock:
        remaining_model_time()
        started = perf_counter()
        event["queue_seconds"] = round(started - queued, 4)
        logger.info("Model start | operation=%s | queue=%.3fs", operation, started - queued)
        context = copy_context()
        future = asyncio.get_running_loop().run_in_executor(
            None, partial(context.run, partial(function, *args, **kwargs)),
        )
        try:
            return await asyncio.shield(future)
        except asyncio.CancelledError:
            # Отмена ожидания не останавливает уже запущенное вычисление в потоке.
            if resource == "gpu":
                _draining.add(future)
            try:
                await asyncio.shield(future)
            finally:
                _draining.discard(future)
            raise
        finally:
            event["compute_seconds"] = round(perf_counter() - started, 4)
            logger.info("Model finish | operation=%s | compute=%.3fs", operation, perf_counter() - started)


class AICapacityMiddleware:
    """Bound accepted requests; model calls queue separately in one worker."""

    def __init__(self, app):
        self.app = app
        self.max_requests = 16
        self.tasks = set()

    async def __call__(self, scope, receive, send):
        path = scope.get('path', '').rstrip('/')
        model_request = path == '/api/v1/chat/messages'
        if (scope['type'] != 'http' or scope.get('method') != 'POST'
                or not model_request):
            return await self.app(scope, receive, send)
        if len(self.tasks) >= self.max_requests:
            return await JSONResponse(
                {'code': 'AI_SERVICE_BUSY', 'message': 'Очередь запросов заполнена. Попробуйте позже.'},
                status_code=429, headers={'Retry-After': '10'},
            )(scope, receive, send)

        task = asyncio.create_task(self.app(scope, receive, send))
        self.tasks.add(task)

        def complete(done):
            self.tasks.discard(done)
            if not done.cancelled():
                done.exception()
        task.add_done_callback(complete)
        await asyncio.shield(task)
