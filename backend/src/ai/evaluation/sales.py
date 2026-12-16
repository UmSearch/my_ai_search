"""Подготовка воспроизводимого замера на главе «Продажи» из локального архива ИТС."""

import argparse
import asyncio
from dataclasses import replace

from src.ai.ingestion.onec.archive import Archive
from src.ai.ingestion.onec.catalog import ROOT, select_pages
from src.ai.ingestion.onec.corpus import checked_index, corpus_checksum, load_documents
from .dataset import Case, GROUPS, REFERENCE, SALES, load_cases, normalize, validate_document, validate_paragraph

# Таймауты, следующий запрос после таймаута, выбор источника, пороги и отказы.
# Только основной набор. Отложенные вопросы не участвуют в настройке.
SMOKE_IDS = (
    "dev.direct.07", "dev.direct.08", "dev.direct.09", "dev.direct.11", "dev.direct.13",
    "dev.conversational.01", "dev.conversational.02", "dev.conversational.05",
    "dev.conversational.07", "dev.conversational.14", "dev.typo.03", "dev.typo.08",
    "dev.not_found.04", "dev.not_found.05", "dev.not_found.06", "dev.off_topic.01",
)


# Разобранные ошибки декабрьского прогона и четыре контрольных вопроса.
# Вопросы, уже разобранные в этом наборе, не являются независимой проверкой.
REGRESSION_IDS = (
    "dev.direct.01", "dev.conversational.04", "dev.typo.10", "dev.not_found.09",
    "holdout.direct.05", "holdout.not_found.04", "sales.dev.12", "sales.dev.18",
    "sales.dev.19", "sales.dev.21", "sales.dev.22", "sales.dev.28", "sales.dev.29",
    "sales.dev.30", "sales.holdout.05", "sales.holdout.17",
    "dev.direct.14", "dev.conversational.15", "sales.holdout.06", "dev.off_topic.01",
    "holdout.conversational.01", "sales.dev.04",
)


def sales_documents(archive, pages):
    by_url = load_documents(archive, pages)
    if len(by_url) != SALES["documents"] or corpus_checksum(by_url) != SALES["archive"]:
        raise ValueError("Состав или версия главы 4 изменились. Сверьте архив с эталоном sales.json.")
    validate_document(by_url[REFERENCE["url"]])
    return by_url


def sales_cases(docs) -> list[Case]:
    def source(name, location, anchors):
        bookmark, index = location
        url = f"{ROOT}/bookmark/{bookmark}"
        paragraphs = [normalize(p) for p in docs[url].content.split("\n\n")]
        validate_paragraph(paragraphs, name, index, anchors)
        return url

    sources = {}
    for name, fact in SALES["facts"].items():
        sources[name] = tuple(source(name, loc, fact["anchors"]) for loc in fact["paragraphs"])
        for alt in fact.get("alternatives", ()):
            if source(name, alt["paragraph"], alt["anchors"]) not in sources[name]:
                raise ValueError(f"Другая формулировка должна быть в том же документе: {name}")
    supporting = {}
    for name, (bookmark, index, *anchors) in SALES["supporting"].items():
        url = source(name, (bookmark, index), anchors)
        supporting[name] = (url, normalize(docs[url].content.split("\n\n")[index]))
    for name, loc in SALES["selection_alternatives"].items():
        sources[name] = (REFERENCE["url"], source(name, loc, REFERENCE["facts"][name][1:]))

    cases = load_cases("dev") + load_cases("holdout")
    for split in ("dev", "holdout"):
        for i, (group, question, *facts) in enumerate(SALES[split], 1):
            if group not in GROUPS or bool(facts) != (group in GROUPS[:3]) or set(facts) - sources.keys():
                raise ValueError(f"Некорректный эталон sales.{split}.{i}")
            cases.append(Case(f"sales.{split}.{i:02}", group, question, tuple(facts)))

    result = []
    for case in cases:
        # В 4.11 ответа нет, но после расширения базы он есть в разделе 4.2.
        if case.id == "dev.not_found.05":
            case = replace(case, group="direct", facts=("sales.return_client",))
        urls = sources.get(case.facts[0], case.urls) if case.facts else ()
        extra = tuple(supporting[f] for f in case.facts if f in supporting)
        result.append(replace(case, urls=urls, titles=tuple(docs[url].title for url in urls), supporting=extra))
    if len({normalize(c.question) for c in result}) != len(result):
        raise ValueError("В наборе по продажам повторяется вопрос.")
    return result


async def index_sales(device: str = "cpu"):
    from src.ai.ingestion.onec.index import index_documents
    from src.database import async_session_maker
    from src.utils.db import DBManager

    archive = Archive()
    pages = select_pages(archive.pages(), "4")
    docs = sales_documents(archive, pages)
    sales_cases(docs)
    await index_documents(docs, device=device)
    async with DBManager(async_session_maker) as db:
        chunks = await checked_index(db, docs)
    print(f"SALES INDEX OK | documents={len(chunks)} | chunks={sum(map(len, chunks.values()))}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    asyncio.run(index_sales(parser.parse_args().device))
