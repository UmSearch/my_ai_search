"""Запуск на локальных моделях, без чатов и эскалаций."""

import argparse
import asyncio
import hashlib
import inspect
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from src.ai.rag_trace import capture_trace, stage_times
from src.middleware.ai_capacity import wait_for_model_workers
from .dataset import ROOT, REFERENCE, load_cases, validate_document
from .metrics import evaluate, summarize
from .resources import ResourceMonitor
from .warmup import prepare_models


def fingerprint(files):
    digest = hashlib.sha256()
    for path in sorted(files):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


async def run_case(rag, case, index, **options):
    started_at = datetime.now(timezone.utc).isoformat()
    started = time.perf_counter()
    with capture_trace() as trace:
        result, error = None, None
        try:
            result = await rag.answer(case.question, **options)
        except (TimeoutError, RuntimeError) as exc:
            error = type(exc).__name__
            detail = str(exc).splitlines()[0][:200] if str(exc) else "Request deadline exceeded"
        finished = time.perf_counter()
        timings = stage_times(trace, finished)
        if error:
            await wait_for_model_workers()
        recovery = time.perf_counter() - finished
        row = evaluate(case, trace, index, result, error)
        if error:
            row["error_detail"] = detail
    row.update(started_at=started_at, seconds=round(finished - started, 3), recovery_seconds=round(recovery, 3),
               stage_seconds=timings, failed_stage=next(reversed(timings), None) if error else None)
    return row


async def checked_document(db):
    from sqlalchemy import select
    from src.models.document_chunk import DocumentChunkORM

    doc = await db.documents.get_one_or_none(source_url=REFERENCE["url"], is_archived=False)
    if not doc:
        raise ValueError("Не найден активный документ 4.11.")
    validate_document(doc)
    active = select(DocumentChunkORM.document_id).filter_by(is_active=True).distinct().limit(2)
    if (await db.session.scalars(active)).all() != [doc.id]:
        raise ValueError("Набор рассчитан на индекс одного раздела 4.11. Состав базы изменился.")
    return doc


async def reindex_document(db, embeddings):
    from src.ai.ingestion.onec.index import build_indexer

    await db.documents.lock_catalog()
    doc = await checked_document(db)
    count = await build_indexer(db, embeddings).index_document(doc)
    await db.commit()
    print(f"Обновлён индекс раздела 4.11. Фрагментов {count}.", flush=True)


async def run_suite(suite, rag, index, write, *, monitor, cases=None):
    if cases is None:
        cases = load_cases(suite)
    rows = []
    for i, case in enumerate(cases, 1):
        monitor.case_id = case.id
        # Эталон ограничивает только сверку. RAG ищет по всему активному индексу.
        chunks = [text for url in case.urls for text in index[url]] if case.facts else []
        row = await run_case(rag, case, chunks)
        monitor.case_id = None
        rows.append(row)
        write(dict(type="case", **row))
        selection = row.get("selection", {})
        tokens = [d["input_tokens"] for d in row.get("decodes", []) if d["stage"] == "SELECTION_PROMPT"]
        print(f"[{i}/{len(cases)}] {case.id}  {row['actual']}  {row['issues']}  {row['seconds']}s"
              f" | blocks={selection.get('sent', 0)} tokens={tokens} recovery={row.get('recovery_seconds', 0)}s",
              flush=True)
    if suite in ("sales", "manual"):
        for prefix in ("dev", "holdout", "sales.dev", "sales.holdout"):
            part = [r for r in rows if r["id"].startswith(prefix + ".")]
            write(dict(type="summary", suite=prefix, **summarize(part)))
            print(f"{prefix} | passed={sum(not r['issues'] for r in part)}/{len(part)}")
    summary = summarize(rows)
    write(dict(type="summary", suite=suite, **summary))
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    # Контрольный эксперимент только для отклонённых запросов. Не меняет основной замер.
    if suite == "dev":
        for case, row in zip(cases, rows, strict=True):
            if (not row["error"] and not row.get("corroborated")
                    and 0.005 <= row.get("confidence", 0) < row.get("threshold", 0)):
                print(f"Повтор с порогом 0.005 в тесте: {case.id}", flush=True)
                monitor.case_id = f"probe.{case.id}"
                write(dict(type="probe", **await run_case(rag, case, index[REFERENCE["url"]], threshold=0.005)))
                monitor.case_id = None
    return len(rows), all(summary["checks"].values())


def prepare_corpus(suite):
    """Проверяем файлы до открытия транзакции. Для одной статьи достаточно БД."""
    from src.ai.ingestion.onec.archive import Archive
    from src.ai.ingestion.onec.catalog import select_pages
    from .dataset import MANUAL, SALES
    from .manual import manual_cases, manual_documents
    from .sales import REGRESSION_IDS, SMOKE_IDS, sales_cases, sales_documents

    archive = Archive()
    datasets = [ROOT / f"{name}.json" for name in ("sales", "selection", "dev", "holdout")]
    if suite in ("manual", "chapters"):
        docs = manual_documents(archive)
        datasets.append(ROOT / "manual.json")
        return docs, manual_cases(docs, suite), MANUAL["archive"], datasets

    docs = sales_documents(archive, select_pages(archive.pages(), "4"))
    cases = sales_cases(docs)
    if suite in ("smoke", "regression"):
        by_id = {c.id: c for c in cases}
        cases = [by_id[name] for name in (SMOKE_IDS if suite == "smoke" else REGRESSION_IDS)]
    return docs, cases, SALES["archive"], datasets


async def run(suite, output, reindex=False):
    from sqlalchemy import text
    from src.api.dependencies import get_embedding_provider, get_llm_provider, get_reranker_provider
    from src.config import settings
    from src.database import async_session_maker
    from src.services.rag import RAGService
    from src.services.vector_search import VectorSearchService
    from src.utils.db import DBManager

    suites = ("dev", "holdout") if suite == "both" else (suite,)
    if settings.DB_NAME != os.getenv("LAVR_DB_NAME", "lavr_1c_erp"):
        raise ValueError("Для прогона нужна база пилота LAVR.")
    full_run = suite in ("manual", "chapters")
    sales_run = suite in ("sales", "smoke", "regression")
    if full_run and reindex:
        raise ValueError("Для индексации руководства используйте -IndexAll отдельно.")
    if sales_run and reindex:
        raise ValueError("Для индексации главы используйте -IndexSales отдельно.")
    if reindex:
        embeddings = get_embedding_provider()
        async with DBManager(async_session_maker) as db:
            await reindex_document(db, embeddings)

    cases = None
    if sales_run or full_run:
        docs, cases, checksum, datasets = prepare_corpus(suite)
    else:
        datasets = [ROOT / f"{suites[0]}.json", ROOT / "selection.json"]

    async with DBManager(async_session_maker) as db:
        await db.session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        if sales_run or full_run:
            from src.ai.ingestion.onec.corpus import checked_index

            index = await checked_index(db, docs)
            del docs
        else:
            doc = await checked_document(db)
            chunks = await db.document_chunks.get_all(document_id=doc.id, is_active=True)
            index = {REFERENCE["url"]: [c.content for c in sorted(chunks, key=lambda c: c.chunk_index)]}
            checksum = doc.checksum
        chunk_count = sum(map(len, index.values()))
        print(f"Документов {len(index)}, фрагментов {chunk_count}. Загружаю модели.", flush=True)
        llm, reranker, embedding = get_llm_provider(), get_reranker_provider(), get_embedding_provider()
        rag = RAGService(db, VectorSearchService(db, embedding), llm, reranker)
        params = inspect.signature(rag.answer).parameters
        src = ROOT.parents[1]
        pipeline = [*(src / "ai").rglob("*.py"), src / "services/rag.py",
                    src / "services/vector_search.py", src / "repositories/document_chunk.py",
                    src / "repositories/lexical_search.py", src / "ai/onec_procedures.json",
                    src / "services/search_warmup.py"]
        metadata = dict(type="run", suite=suite, started_at=datetime.now(timezone.utc).isoformat(),
                        dataset=fingerprint(datasets),
                        reindexed=reindex,
                        pipeline=fingerprint(pipeline), document=checksum, documents=len(index), chunks=chunk_count,
                        index=hashlib.sha256("\0".join(c for group in index.values() for c in group).encode()).hexdigest(),
                        models=[m.MODEL_NAME for m in (llm, reranker, embedding)],
                        mode=os.getenv("LLM_ANSWER_MODE", "grounded"),
                        params={k: params[k].default for k in ("threshold", "candidate_k", "lexical_k", "top_k")})
        if suite == "both":
            metadata["holdout_dataset"] = fingerprint([ROOT / "holdout.json", ROOT / "selection.json"])
        with output.open("x", encoding="utf-8") as file:
            def write(data):
                print(json.dumps(data, ensure_ascii=False), file=file, flush=True)

            write(metadata)
            total = 0
            async with ResourceMonitor(write) as monitor:
                await prepare_models(rag, write)
                for name in suites:
                    count, passed = await run_suite(name, rag, index, write, monitor=monitor, cases=cases)
                    total += count
                    if suite == "both" and name == "dev" and not passed:
                        print("Критерии основного набора не выполнены. Отложенные вопросы не запускались.")
                        write(dict(type="skipped", suite="holdout", reason="dev_checks"))
                        break
            write(dict(type="complete", count=total))
            if sales_run or full_run:
                print(f"{suite.upper()} TEST COMPLETE | questions={total} | checks={'PASS' if passed else 'FAIL'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=["dev", "holdout", "both", "sales", "smoke", "regression",
                                            "manual", "chapters"], default="dev")
    parser.add_argument("--reindex", action="store_true", help="Заменить индекс статьи 4.11 перед проверкой")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(exist_ok=True, parents=True)
    if args.output.exists():
        parser.error("Файл уже существует. Выберите новое имя.")
    asyncio.run(run(args.suite, args.output, args.reindex))


if __name__ == "__main__":
    main()
