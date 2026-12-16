"""Опциональная трассировка одного вызова RAG. Вне capture_trace данные не хранятся."""

from contextlib import contextmanager
from contextvars import ContextVar
from time import perf_counter
from typing import Any, Iterator

_current: ContextVar[dict[str, Any] | None] = ContextVar("rag_trace", default=None)


@contextmanager
def capture_trace() -> Iterator[dict[str, Any]]:
    # run_model переносит контекст в поток провайдера через copy_context().
    events = {}
    token = _current.set(events)
    try:
        yield events
    finally:
        _current.reset(token)


def record(**values: Any) -> None:
    trace = _current.get()
    if trace is not None:
        trace.update(values)


def begin_stage(name: str) -> None:
    trace = _current.get()
    if trace is not None:
        trace.setdefault("stages", []).append((name, perf_counter()))


def stage_times(trace: dict, end: float) -> dict[str, float]:
    stages = trace.get("stages", [])
    return {name: round(stop - start, 4)
            for (name, start), (_, stop) in zip(stages, stages[1:] + [("", end)])}


def model_event(channel: str, **fields) -> dict:
    """Записываем начало вызова до вычислений, даже если ответит таймаут."""
    trace = _current.get()
    if trace is not None:
        trace.setdefault(channel, []).append(fields)
    return fields


@contextmanager
def search_timer(step: str):
    start = perf_counter()
    try:
        yield
    finally:
        model_event("search_steps", step=step, seconds=round(perf_counter() - start, 4))


def count_inputs(stage, tokenizer, texts):
    """Длина до обрезки и выравнивания батча. Дополнительный подсчёт только при замере."""
    if _current.get() is None:
        return
    encoded = tokenizer(texts, padding=False, truncation=False, verbose=False)
    sizes = [len(ids) for ids in encoded["input_ids"]]
    model_event("token_counts", stage=stage, items=len(sizes), total=sum(sizes), longest=max(sizes, default=0))
