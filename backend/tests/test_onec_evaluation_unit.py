import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from src.ai.evaluation.__main__ import run_case
from src.ai.evaluation import __main__ as evaluation
from src.ai.evaluation.dataset import REFERENCE, ROOT, load_cases, normalize, validate_document
from src.ai.evaluation.metrics import evaluate, summarize
from src.ai.ingestion.onec.chunker import OneCChunker
from src.ai.rag_trace import capture_trace, record
from src.middleware.ai_capacity import run_model
from src.schemas.rag import RAGResultSchema, RAGStatus
from src.schemas.vector_search import VectorSearchResultSchema
from src.services.rag import RAGService
from tests.test_decode_budget_unit import provider_class


def test_suites_are_disjoint():
    dev, holdout = load_cases("dev"), load_cases("holdout")
    assert len(dev) == 60 and len(holdout) == 24
    assert len({normalize(c.question) for c in dev + holdout}) == 84
    assert {f for c in dev + holdout for f in c.facts} == set(REFERENCE["facts"])


def test_archive_when_available():
    path = ROOT.parents[2] / "data/onec/erp25ltsdoc/pages/321.json"
    if not path.exists():
        pytest.skip("Локальная копия ИТС не входит в репозиторий")
    doc = json.loads(path.read_text(encoding="utf-8"))["documents"][0]
    validate_document(SimpleNamespace(**doc))


def test_onec_packs_complete_paragraphs_and_preserves_long_text():
    chunker = object.__new__(OneCChunker)
    chunker.tokenizer = lambda s, **kw: {"input_ids": list(s), "offset_mapping": [(i, i+1) for i in range(len(s))]}
    chunker.chunk_size, chunker.chunk_overlap = 28, 5
    paragraphs = ["Короткий текст", "Текст подлиннее", "## Резервы\n\nПодробности",
                  "Схема ввода\n\n[Иллюстрация 1]"]
    text = "\n\n".join(paragraphs)
    assert chunker.split(text) == paragraphs
    assert not chunker.split("")
    lengthy = "1234567890" * 4
    assert chunker.split(lengthy) == [lengthy[:28], lengthy[23:]]


def test_partial_constraint_and_negative_answers_are_not_successes():
    cases = load_cases("dev")
    case = next(c for c in cases if c.facts == ("split",))
    partial = "Были подобраны разные серии, произошло автоматическое разбиение строк."
    answer = RAGResultSchema(status=RAGStatus.ANSWERED, answer=partial, confidence=0.4)
    row = evaluate(case, {}, [partial], answer)
    assert row["index_split"] == ["split"]
    assert row["ranks"]["answer"]["split"] is None
    assert "source" in row["issues"]
    negative = next(c for c in cases if c.group == "not_found")
    assert evaluate(negative, {}, [], answer)["issues"] == ["unsupported_answer"]


@pytest.mark.asyncio
async def test_context_isolated_and_available_in_model_thread():
    async def request(value):
        with capture_trace() as events:
            await run_model(record, intent=value)
        record(intent="outside")
        return events["intent"]

    assert await asyncio.gather(request("A"), request("B")) == ["A", "B"]


@pytest.mark.asyncio
@pytest.mark.parametrize("score, original_hit, answer, issues", [
    (0.0135, False, False, ["threshold"]),
    (0.0135, True, True, []),
    (0.0082, True, True, []),
    (0.0049, True, False, ["threshold"]),
    (0.03, False, True, []),
])
async def test_point_of_loss_and_rewrite(monkeypatch, score, original_hit, answer, issues):
    monkeypatch.setenv("LLM_ANSWER_MODE", "extractive")
    case = next(c for c in load_cases("dev") if c.id == "dev.conversational.02")
    provider = object.__new__(provider_class())
    provider._selection_size = Mock(return_value=100)
    rewrite = "Почему происходит разбиение строк при подборе?"
    provider._generate_text = Mock(side_effect=["REWRITE", rewrite, '{"sections":[1]}' if answer else "WORK"])
    text = "Когда перераспределено не все количество или были подобраны разные серии, возможно автоматическое разбиение строк."
    chunk = VectorSearchResultSchema(
        chunk_id=uuid4(), document_id=uuid4(), chunk_index=0, content=text,
        document_title="Подбор товаров", document_url=REFERENCE["url"], similarity=0.8,
    )
    db = SimpleNamespace(
        document_chunks=SimpleNamespace(search_lexical=AsyncMock(return_value=[]),
                                        get_neigbors=AsyncMock(return_value=[])),
        documents=SimpleNamespace(get_one=AsyncMock(return_value=SimpleNamespace(
            title=chunk.document_title, content=text, source_type="onec_erp25lts", images=[]))),
    )
    reranker = Mock()
    reranker.rerank.side_effect = lambda q, texts: [score if q == rewrite else 0.0044] * len(texts)
    vector = SimpleNamespace(
        search_with_scope=AsyncMock(return_value=([chunk] if original_hit else [], [])),
        search=AsyncMock(return_value=[chunk]),
    )
    rag = RAGService(db, vector, provider, reranker)
    row = await run_case(rag, case, [text])
    assert row["issues"] == issues
    assert row["search"]["original"]["vector"]["ranks"]["split"] == (1 if original_hit else None)
    assert row["search"]["rewrite"]["vector"]["ranks"]["split"] == 1
    assert row["search"]["rewrite"]["rerank"]["scores"]["split"] == score
    assert row["search_query"] == rewrite
    assert row["intent"] == "REWRITE"
    if answer:
        assert row["ranks"]["model_input"]["split"] == 1
    summary = summarize([row])
    assert summary["evidence_at_8"] == int(answer)
    assert summary["thresholds"]["0.03"]["rejected_positive"] == int(score < 0.03)
    assert summary["rewrite_comparison"]["vector"]["gained"] == int(not original_hit)
    assert row.get("corroborated", False) == (answer and score < 0.03)
    assert summary["prompt_hits"] == int(answer)
    assert row["search"]["rewrite"]["rerank"]["top_indices"] == [0]
    assert row["search"]["original"]["vector"]["top_indices"] == ([0] if original_hit else [])
    json.dumps([row, summary])


@pytest.mark.asyncio
@pytest.mark.parametrize("passed, expected", [(False, 60), (True, 84)])
async def test_combined_run_checks_dev_before_holdout(tmp_path, monkeypatch, passed, expected):
    from src.api import dependencies
    from src.config import settings
    from src.utils.db import DBManager

    doc = SimpleNamespace(id=uuid4(), checksum=REFERENCE["checksum"])
    db = SimpleNamespace(session=AsyncMock(), document_chunks=SimpleNamespace(get_all=AsyncMock(return_value=[])))
    monkeypatch.setenv("LAVR_DB_NAME", settings.DB_NAME)
    monkeypatch.setattr(DBManager, "__aenter__", AsyncMock(return_value=db))
    monkeypatch.setattr(DBManager, "__aexit__", AsyncMock(return_value=False))
    monkeypatch.setattr(evaluation, "checked_document", AsyncMock(return_value=doc))
    reindex = AsyncMock()
    monkeypatch.setattr(evaluation, "reindex_document", reindex)
    for name in ("get_embedding_provider", "get_llm_provider", "get_reranker_provider"):
        monkeypatch.setattr(dependencies, name, lambda: SimpleNamespace(MODEL_NAME="test"))
    suites = AsyncMock(side_effect=[(60, passed), (24, True)])
    monkeypatch.setattr(evaluation, "run_suite", suites)
    warmup = AsyncMock()
    monkeypatch.setattr(evaluation, "prepare_models", warmup)
    report = tmp_path / "combined.jsonl"
    await evaluation.run("both", report)
    warmup.assert_awaited_once()
    reindex.assert_not_awaited()
    assert [c.args[0] for c in suites.await_args_list] == (["dev", "holdout"] if passed else ["dev"])
    rows = [json.loads(line) for line in report.read_text(encoding="utf-8").splitlines()]
    assert rows[-1] == {"type": "complete", "count": expected}
    assert any(r["type"] == "skipped" for r in rows) == (not passed)


@pytest.mark.asyncio
async def test_reindex_failure_rolls_back(monkeypatch):
    from src.utils.db import DBManager

    session = AsyncMock()
    indexer = SimpleNamespace(index_document=AsyncMock(side_effect=RuntimeError("index failed")))
    monkeypatch.setattr("src.ai.ingestion.onec.index.build_indexer", Mock(return_value=indexer))
    monkeypatch.setattr(evaluation, "checked_document", AsyncMock())
    with pytest.raises(RuntimeError, match="index failed"):
        async with DBManager(lambda: session) as db:
            db.documents.lock_catalog = AsyncMock()
            await evaluation.reindex_document(db, Mock())
    session.commit.assert_not_awaited()
    session.rollback.assert_awaited_once()
