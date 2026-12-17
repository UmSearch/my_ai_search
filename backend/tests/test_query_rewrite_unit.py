"""Проверки маршрутизации и поиска без загрузки моделей."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call
from uuid import uuid4

import pytest

from src.ai.llm.query_rewrite import validated_rewrite
from src.schemas.chat import ChatRequest, ChatStatus
from src.schemas.rag import RAGStatus
from src.schemas.vector_search import VectorSearchResultSchema
from src.services.chat import ChatService
from src.services.rag import RAGService
from tests.test_decode_budget_unit import provider_class


def model_with_outputs(*outputs):
    provider = object.__new__(provider_class())
    provider._generate_text = Mock(side_effect=outputs)
    return provider


@pytest.mark.parametrize(("question", "rewrite"), [
    ("Как глянуть цены?", "KEEP"),
    ("Как глянуть цены?", "OFF_TOPIC"),
    ("Как глянуть цены?", "Нажмите кнопку цен."),
    ("Как глянуть цены?", "Как посмотреть цены?\nОтвет: в меню"),
    ("Как глянуть цены?", "как глянуть цены"),
    ("Не проводится заказ", "Как провести заказ?"),
    ("Ошибка АБ-0012, что за фигня?", "Как исправить ошибку АБ-0013?"),
    ("Где галка «Только склад»?", "Где находится флаг «Обособленно»?"),
    ("Почему поле пустое?", "Почему пустое поле в заказе 123?"),
])
def test_unsafe_or_redundant_rewrite_uses_original(question, rewrite):
    assert validated_rewrite(question, rewrite) == question


def test_work_and_local_facts_are_separate_from_rewrite():
    question = "Как посмотреть остатки по складам?"
    model = model_with_outputs("WORK")
    assert model.rewrite_query(question) == question
    assert model._generate_text.call_count == 1
    model = model_with_outputs("LOCAL_FACT", "OBSERVED")
    assert model.rewrite_query("Кто провёл заказ АБ-0012?") == "NOT_FOUND"
    model = model_with_outputs("REWRITE", TimeoutError())
    assert model.rewrite_query("Где глянуть цены?") == "Где глянуть цены?"


def test_off_topic_requires_confirmation_for_colloquial_work_questions():
    question = "В подборе цифры по остаткам за сегодня или на дату заказа?"
    model = model_with_outputs("OFF_TOPIC", "WORK")
    assert model.rewrite_query(question) == question
    assert model._generate_text.call_args.args[0] == model.TOPIC_CHECK_PROMPT


@pytest.mark.asyncio
@pytest.mark.parametrize(("question", "outputs"), [
    ("Сколько будет 2 на 2?", []),
    ("Напиши стих про склад в 1С", ["OFF_TOPIC", "OFF_TOPIC"]),
    ("Кто написал роман «Война и мир»?", ["OFF_TOPIC", "OFF_TOPIC"]),
])
async def test_off_topic_stops_before_search_and_ticket(question, outputs, monkeypatch):
    model = model_with_outputs(*outputs)
    search = SimpleNamespace(search=AsyncMock())
    db = SimpleNamespace(
        conversations=SimpleNamespace(
            get_state=AsyncMock(return_value={}), rename_if_default=AsyncMock(),
        ),
        messages=SimpleNamespace(
            get_messages_by_conversation_id=AsyncMock(return_value=[]),
            add=AsyncMock(return_value=SimpleNamespace(id=uuid4())),
        ),
        commit=AsyncMock(),
    )
    tickets = SimpleNamespace(escalate=AsyncMock())
    chat = ChatService(db, RAGService(db, search, model, None), tickets)
    cid = uuid4()
    response = await chat.send_message(ChatRequest(conversation_id=cid, message=question))
    db.conversations.rename_if_default.assert_awaited_once_with(cid, question)
    assert response.status == ChatStatus.OFF_TOPIC
    assert model._generate_text.call_count == len(outputs)
    search.search.assert_not_awaited()
    tickets.escalate.assert_not_awaited()


@pytest.mark.asyncio
async def test_colloquial_search_uses_both_queries_and_preserves_source(monkeypatch):
    monkeypatch.setenv("LLM_ANSWER_MODE", "extractive")
    original = "Как быстро закинуть товар в заказ?"
    rewrite = "Как добавить товар в заказ?"
    model = model_with_outputs("REWRITE", rewrite, '{"sections":[1]}')
    model._selection_size = Mock(return_value=100)
    text = "Для подбора товара дважды щёлкните по его строке."
    chunk = VectorSearchResultSchema(
        chunk_id=uuid4(), document_id=uuid4(), chunk_index=0, content=text,
        document_title="Подбор товаров", document_url="https://example.com/doc", similarity=0.8,
    )
    search = SimpleNamespace(search=AsyncMock(side_effect=[[], [chunk]]))
    db = SimpleNamespace(
        document_chunks=SimpleNamespace(
            search_lexical=AsyncMock(side_effect=[[], [chunk]]),
            get_neigbors=AsyncMock(return_value=[]),
        ),
        documents=SimpleNamespace(get_one=AsyncMock(return_value=SimpleNamespace(
            title=chunk.document_title, content=text, source_type="onec_erp25lts", images=[],
        ))),
    )
    ranker = Mock()
    ranker.rerank.side_effect = lambda q, texts: [0.0002 if q == original else 0.8] * len(texts)
    answer = await RAGService(db, search, model, ranker).answer(original)
    assert answer.status == RAGStatus.ANSWERED
    assert answer.answer == text
    assert [s.chunk_id for s in answer.sources] == [chunk.chunk_id]
    assert search.search.await_args_list == [call(original, 40), call(rewrite, 40)]
    assert db.document_chunks.search_lexical.await_args_list == [call(original, 20), call(rewrite, 20)]
    assert [entry.args[0] for entry in ranker.rerank.call_args_list] == [original, rewrite] * 2
    selection = model._generate_text.call_args.args[1]
    assert original in selection and rewrite in selection
