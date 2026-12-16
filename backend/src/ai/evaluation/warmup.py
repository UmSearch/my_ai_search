"""Подготовка моделей и первого чтения PostgreSQL вне измеряемых вопросов."""

from src.services.search_warmup import warm_up


async def prepare_models(rag, write) -> None:
    print("Прогрев моделей и поиска вне зачёта…", flush=True)
    for attempt in (1, 2):
        try:
            timings = await warm_up(rag)
        except TimeoutError:
            write(dict(type="warmup", attempt=attempt, status="timeout"))
            if attempt == 2:
                raise RuntimeError("Два тайм-аута на прогреве. См. показания GPU в отчёте.") from None
            print("Тайм-аут на прогреве. Повторяю один раз.", flush=True)
        else:
            write(dict(type="warmup", attempt=attempt, status="ok", stage_seconds=timings))
            print(f"WARMUP OK | {timings}", flush=True)
            return
