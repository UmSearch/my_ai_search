"""Индексация проверенного архива. Каждый документ фиксируется своей транзакцией."""

import os
from collections import defaultdict

from src.ai.ingestion.onec.archive import Archive
from src.ai.ingestion.onec.catalog import Page
from src.ai.ingestion.onec.corpus import checked_index, load_documents
from src.schemas.documents import DocumentAddSchema


def build_indexer(db, embeddings):
    from src.ai.ingestion.onec.chunker import OneCChunker
    from src.services.document_indexer import DocumentIndexerService

    chunker = OneCChunker(embeddings.MODEL_NAME, 120, 30)
    resource = "cpu" if embeddings.device == "cpu" else "gpu"
    return DocumentIndexerService(db, chunker, embeddings, resource=resource)


def reusable_urls(docs, rows, chunker) -> set[str]:
    """Сверяем и текст, и границы фрагментов, даже если исходный документ не менялся."""
    current = defaultdict(list)
    for url, title, checksum, archived, position, content in rows:
        if url not in docs or archived:
            raise ValueError(f"В активном индексе посторонний или архивный документ: {url}")
        doc = docs[url]
        if (title, checksum) == (doc.title, doc.checksum):
            current[url].append((position, content))
    return {
        url for url, items in current.items()
        if items == list(enumerate(chunker.split(docs[url].content)))
    }


async def import_documents(db, indexer, docs, *, force=False, full=False):
    from src.exceptions import DocumentImportException, DocumentIndexingException
    from src.services.document_import import DocumentImportService

    importer = DocumentImportService(db, indexer)
    reusable = set()
    if full and not force:
        rows = await db.document_chunks.active_texts()
        await db.commit()
        reusable = reusable_urls(docs, rows, indexer.chunker)
        print(f"Проверено ранее загруженных документов: {len(reusable)}. "
              f"К индексации: {len(docs) - len(reusable)}.", flush=True)

    updated = chunks = 0
    for processed, (url, document) in enumerate(docs.items(), 1):
        if url not in reusable:
            try:
                # Для неполного индекса недостаточно совпадения контрольной суммы статьи.
                count = await importer.import_document(document, force=force or full)
            except (DocumentImportException, DocumentIndexingException) as error:
                raise RuntimeError(f"{error.detail} — {url}") from error
            if count:
                updated += 1
                chunks += count
        if processed % 10 == 0 or processed == len(docs):
            chapter = document.title.split(" → ")[0]
            print(f"[{processed}/{len(docs)}] {chapter} — обновлено {updated}, "
                  f"пропущено {processed - updated}, новых фрагментов {chunks}", flush=True)
    print(f"Обновлено: {updated}, пропущено: {len(docs) - updated}, новых фрагментов: {chunks}.")
    if full:
        active = await checked_index(db, docs)
        print(f"FULL INDEX OK | documents={len(active)} | chunks={sum(map(len, active.values()))}", flush=True)


async def index_documents(docs: dict[str, DocumentAddSchema], *, device: str, force=False, full=False):
    from src.config import settings

    if settings.DB_NAME != os.getenv("LAVR_DB_NAME", "lavr_1c_erp"):
        raise RuntimeError("Индексация разрешена только в базе пилота LAVR.")

    from src.ai.embeddings.qwen import QwenEmbeddingProvider
    from src.database import async_session_maker
    from src.utils.db import DBManager

    print(f"База {settings.DB_NAME}, документов: {len(docs)}. Загрузка модели на {device.upper()}.", flush=True)
    embeddings = QwenEmbeddingProvider(device=device)
    if embeddings.model.device.type != device:
        raise RuntimeError(f"Запрошено {device}, модель загружена на {embeddings.model.device}. Импорт остановлен.")
    print(f"Модель загружена | device={embeddings.model.device}", flush=True)
    async with DBManager(async_session_maker) as db:
        await import_documents(db, build_indexer(db, embeddings), docs, force=force, full=full)


async def index(archive: Archive, pages: list[Page], force: bool, *, full=False):
    docs = load_documents(archive, pages)
    await index_documents(docs, device="cuda" if full else "cpu", force=force, full=full)
