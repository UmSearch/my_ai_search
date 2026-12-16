"""Проверка локального руководства и активного индекса без запуска нейросетей."""

import hashlib
from collections import Counter

from src.ai.ingestion.onec.archive import Archive
from src.ai.ingestion.onec.catalog import Page, ROOT, VERSION
from src.ai.ingestion.onec.parser import document_checksum
from src.ai.onec_assets import SOURCE
from src.schemas.documents import DocumentAddSchema


def load_documents(archive: Archive, pages: list[Page]) -> dict[str, DocumentAddSchema]:
    """Сначала проверяем весь диапазон. HTML страниц после проверки в памяти не остаётся."""
    docs = {}
    for number, page in enumerate(pages, 1):
        snapshot = archive.read(page)
        titles = Counter(d.title for d in snapshot.documents)
        occurrences = Counter()
        for doc in snapshot.documents:
            url = doc.source_url
            if (doc.source_type != SOURCE or doc.software_version != VERSION
                    or not url.startswith(f"{ROOT}/bookmark/{page.key}/")):
                raise ValueError(f"Неверный источник в архиве: {url}")
            if url in docs:
                raise ValueError(f"Повтор закладки в архиве: {url}")
            if not doc.content.strip() or doc.checksum != document_checksum(doc):
                raise ValueError(f"Нарушена целостность документа: {url}")
            # В ИТС внутри одной статьи встречаются одноимённые подзаголовки.
            # Модель возвращает заголовки цитат, поэтому различаем их до индексации.
            if titles[doc.title] > 1:
                occurrences[doc.title] += 1
                suffix = f" ({occurrences[doc.title]}/{titles[doc.title]})"
                title = doc.title[:512 - len(suffix)] + suffix
                doc = doc.model_copy(update={"title": title})
                doc.checksum = document_checksum(doc)
            docs[url] = doc
        if number % 25 == 0:
            print(f"Проверка архива [{number}/{len(pages)}] | документов {len(docs)}", flush=True)
    if not docs:
        raise ValueError("В выбранных страницах нет документов для индексации.")
    if len({d.title for d in docs.values()}) != len(docs):
        raise ValueError("Одинаковые заголовки разных статей. Проверьте оглавление.")
    return docs


def corpus_checksum(docs):
    digest = hashlib.sha256()
    for url, doc in sorted(docs.items()):
        digest.update(f"{url}\0{doc.title}\0{doc.checksum}\n".encode())
    return digest.hexdigest()


def validate_index(docs, rows):
    """Проверяем состав выдачи целиком, включая чужие и неактуальные источники."""
    chunks = {}
    for url, title, checksum, archived, position, content in rows:
        doc = docs.get(url)
        if not doc or archived or (title, checksum) != (doc.title, doc.checksum):
            raise ValueError(f"Лишний или устаревший документ в индексе: {url}")
        items = chunks.setdefault(url, [])
        if position != len(items) or not content.strip() or content not in doc.content:
            raise ValueError(f"Проверьте фрагмент {position} документа {url}")
        items.append(content)
    missing = docs.keys() - chunks.keys()
    if missing:
        raise ValueError(f"Без активных фрагментов: {len(missing)}. Первый документ: {min(missing)}")
    for url, items in chunks.items():
        text = docs[url].content.strip()
        if not text.startswith(items[0].strip()) or not text.endswith(items[-1].strip()):
            raise ValueError(f"В индексе отсутствует начало или конец документа: {url}")
    return chunks


async def checked_index(db, docs):
    return validate_index(docs, await db.document_chunks.active_texts())
