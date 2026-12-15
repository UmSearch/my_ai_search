import os

from src.ai.ingestion.onec.archive import Archive
from src.ai.ingestion.onec.catalog import Page, ROOT
from src.ai.onec_assets import SOURCE


async def index(archive: Archive, pages: list[Page], force: bool) -> None:
    from src.config import settings

    if settings.DB_NAME != os.getenv("LAVR_DB_NAME", "lavr_1c_erp"):
        raise RuntimeError("Индексация разрешена только в базе пилота LAVR.")

    # Проверяем весь выбранный диапазон до загрузки модели и первой записи.
    total = 0
    for page in pages:
        snapshot = archive.read(page)
        for doc in snapshot.documents:
            if doc.source_type != SOURCE or not doc.source_url.startswith(f"{ROOT}/bookmark/{page.key}/"):
                raise ValueError(f"Неверный источник в архиве: {page.key}")
        total += len(snapshot.documents)
    if not total:
        raise ValueError("В выбранных страницах нет документов для индексации.")
    print(f"База {settings.DB_NAME}, документов: {total}. Загрузка модели на CPU.", flush=True)

    from src.ai.chunking.token import TokenChunker
    from src.ai.embeddings.qwen import QwenEmbeddingProvider
    from src.database import async_session_maker
    from src.exceptions import DocumentImportException, DocumentIndexingException
    from src.services.document_import import DocumentImportService
    from src.services.document_indexer import DocumentIndexerService
    from src.utils.db import DBManager

    embeddings = QwenEmbeddingProvider()
    chunker = TokenChunker(embeddings.MODEL_NAME, 120, 30)
    processed = updated = chunks = 0
    async with DBManager(async_session_maker) as db:
        importer = DocumentImportService(db, DocumentIndexerService(db, chunker, embeddings))
        for page in pages:
            for document in archive.read(page).documents:
                try:
                    count = await importer.import_document(document, force=force)
                except (DocumentImportException, DocumentIndexingException) as error:
                    raise RuntimeError(f"{error.detail} — {document.source_url}") from error
                processed += 1
                if count:
                    updated += 1
                    chunks += count
            print(f"[{processed}/{total}] {page.path[-1]} — обновлено {updated}", flush=True)
    print(f"Обновлено: {updated}, пропущено: {processed - updated}, новых фрагментов: {chunks}.")
