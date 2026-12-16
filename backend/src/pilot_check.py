"""Проверка поставки LAVR без изменения БД и запуска второй копии моделей."""

import argparse
import asyncio
import hashlib
import json
import os
from urllib.request import urlopen

from sqlalchemy import text

from src.ai.evaluation.manual import manual_documents
from src.ai.ingestion.onec.archive import Archive
from src.ai.ingestion.onec.corpus import checked_index
from src.ai.onec_assets import SOURCE
from src.config import settings
from src.database import async_session_maker, engine
from src.utils.db import DBManager


def check_server(origin: str) -> None:
    errors = []
    if settings.DEMO_ROLE_REGISTRATION or settings.ENABLE_DOCS:
        errors.append("Отключите DEMO_ROLE_REGISTRATION и ENABLE_DOCS")
    if not origin.startswith("https://") or origin not in settings.AUTH_TRUSTED_ORIGINS:
        errors.append("Укажите фактический HTTPS-адрес в AUTH_TRUSTED_ORIGINS")
    if not settings.AUTH_COOKIE_SECURE:
        errors.append("Для HTTPS включите AUTH_COOKIE_SECURE")
    if len(settings.JWT_SECRET_KEY) < 32 or settings.JWT_SECRET_KEY.startswith("replace-with-"):
        errors.append("Замените JWT_SECRET_KEY")
    if not settings.DB_PASS or settings.DB_PASS == "change-me-before-publishing":
        errors.append("Замените пример пароля PostgreSQL")
    if os.getenv("LLM_ANSWER_MODE") != "extractive":
        errors.append("Для проверенного режима задайте LLM_ANSWER_MODE=extractive")
    if errors:
        raise SystemExit("\n".join(errors))
    with urlopen("http://127.0.0.1:8000/api/v1/health", timeout=5) as response:
        health = json.load(response)
    if health.get("models") != "ready":
        raise SystemExit(f"Поиск не готов: {health.get('models')}, этап {health.get('stage')}")


async def check_index() -> None:
    archive = Archive()
    docs = manual_documents(archive)
    async with DBManager(async_session_maker) as db:
        # pg_dump переносит таблицы целиком, включая архивные записи.
        extra = await db.session.scalar(text(
            "SELECT count(*) FROM documents WHERE source_type <> :source OR is_archived"
        ), {"source": SOURCE})
        if extra:
            raise SystemExit(f"В таблице есть посторонние или архивные документы ({extra}). Проверьте выгрузку.")
        index = await checked_index(db, docs)
    chunks = [chunk for group in index.values() for chunk in group]
    checksum = hashlib.sha256("\0".join(chunks).encode()).hexdigest()
    print(f"Документов {len(index)}, активных фрагментов {len(chunks)}, SHA256 текстов {checksum}")


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--data-only", action="store_true", help="Сверить только локальную базу и архив")
    mode.add_argument("--origin", help="HTTPS-адрес пилота без пути и завершающего слеша")
    args = parser.parse_args()
    if args.origin is not None:
        check_server(args.origin)
    try:
        await check_index()
    finally:
        await engine.dispose()
    print("PILOT CHECK OK" if args.origin else "DATA CHECK OK")


if __name__ == "__main__":
    asyncio.run(main())
