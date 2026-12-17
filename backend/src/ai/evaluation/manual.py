"""Полное руководство 1С:ERP. Эталоны влияют только на проверку результатов."""

import asyncio
from dataclasses import replace

from src.ai.ingestion.onec.archive import Archive
from src.ai.ingestion.onec.catalog import ROOT
from src.ai.ingestion.onec.corpus import corpus_checksum, load_documents
from .dataset import Case, GROUPS, MANUAL, normalize, validate_paragraph
from .sales import sales_cases


def manual_documents(archive: Archive):
    docs = load_documents(archive, archive.pages())
    if len(docs) != MANUAL["documents"] or corpus_checksum(docs) != MANUAL["archive"]:
        raise ValueError("Состав руководства изменился. Сверьте архив с manual.json.")
    return docs


def _with_sources(case: Case, docs) -> Case:
    if case.group not in GROUPS or bool(case.facts) != (case.group in GROUPS[:3]):
        raise ValueError(f"Некорректный эталон {case.id}")
    urls = []
    for name in case.facts:
        bookmark, index, *anchors = MANUAL["facts"][name]
        url = f"{ROOT}/bookmark/{bookmark}"
        paragraphs = [normalize(p) for p in docs[url].content.split("\n\n")]
        validate_paragraph(paragraphs, name, index, anchors)
        if url not in urls:
            urls.append(url)
    return replace(case, urls=tuple(urls), titles=tuple(docs[url].title for url in urls))


def manual_cases(docs, suite: str) -> list[Case]:
    if suite == "chapters":
        return [
            _with_sources(Case(f"chapters.{i:02}", group, question, tuple(facts)), docs)
            for i, (group, question, *facts) in enumerate(MANUAL["chapters"], 1)
        ]
    if suite != "manual":
        raise ValueError(f"Неизвестный набор вопросов: {suite}")

    # Сохраняем идентификаторы для сравнения с замером на одной главе.
    # Часть вопросов без ответа в «Продажах» теперь имеет источник в других главах.
    cases = sales_cases(docs)
    overrides = MANUAL["overrides"]
    if overrides.keys() - {case.id for case in cases if case.expected == "not_found"}:
        raise ValueError("Проверьте список изменившихся ожиданий в manual.json.")
    for i, case in enumerate(cases):
        if case.id in overrides:
            updated = replace(case, group="direct", facts=tuple(overrides[case.id]))
            cases[i] = _with_sources(updated, docs)
    return cases


async def index_manual() -> None:
    from src.ai.ingestion.onec.index import index_documents

    docs = manual_documents(Archive())
    await index_documents(docs, device="cuda", full=True)


if __name__ == "__main__":
    asyncio.run(index_manual())
