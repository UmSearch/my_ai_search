"""Прогрев моделей и обоих поисковых запросов без записи диалога в БД."""

from time import perf_counter

from src.ai.evidence import EvidencePassage, serialize_evidence
from src.middleware.ai_capacity import run_model


async def warm_up(rag) -> dict:
    # Прямые вызовы запускают генерацию даже при пустом индексе.
    question = "Как открыть учебный список документов в программе?"
    example = EvidencePassage("Учебный пример", "Документы", "Нажмите «Открыть список документов».")
    timings = {}

    async def measure(stage, operation, *args):
        start = perf_counter()
        result = await operation(*args)
        timings[stage] = round(perf_counter() - start, 3)
        return result

    await measure("intent", run_model, rag.llm.rewrite_query, question)
    hits = await measure("vector", rag.vector_search.search, question, 40)
    await measure("lexical", rag.db.document_chunks.search_lexical, question, 20)
    texts = [hit.content for hit in hits] or [example.ranking_text]
    await measure("rerank", run_model, rag.reranker.rerank, question, texts)
    await measure("generation", run_model, rag.llm.generate, question, question, serialize_evidence([example]))
    return timings
