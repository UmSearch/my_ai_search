import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from src.ai.evaluation.__main__ import run_case
from src.ai.evaluation.dataset import load_cases
from src.ai.evidence import EvidencePassage, collect_evidence, prioritize_passages, serialize_evidence
from src.ai.llm.selection import pack_blocks, selection_request
from src.ai.onec_scope import operation_scope
from src.ai.rag_trace import capture_trace, count_inputs
from src.ai.retrieval_policy import SearchHits, consistent_winner, merge_hits, protect_labels
from src.middleware import ai_capacity
from src.schemas.llm import LLMAnswerSchema
from src.schemas.vector_search import VectorSearchResultSchema
from src.services.rag import RAGService
from tests.test_decode_budget_unit import provider_class


def test_block_budget_counts_question_and_keeps_steps_and_footnotes():
    procedure = EvidencePassage("Документ", "", "1. Откройте список.\n2. Сохраните изменения1.")
    note = EvidencePassage("Документ", "", "1 – Если есть разрешение.")
    other = EvidencePassage("Другой", "", "Подробности " * 100)
    limit = len(selection_request([procedure, note], "Вопрос"))
    assert pack_blocks([procedure, other, note], "Вопрос", len, limit) == [procedure, note]
    with pytest.raises(RuntimeError):
        pack_blocks([procedure, note], "Длинный вопрос", len, limit)


def test_matching_long_excerpts_are_sent_once_with_the_best_source():
    text = "Сведения о наличии и доступности товаров. " * 4
    a, b = [EvidencePassage(title, "", text) for title in ("первый", "второй")]
    assert pack_blocks([a, b], "Вопрос", len) == [a]
    short = [EvidencePassage(t, "", "Нельзя.") for t in ("первый", "второй")]
    assert pack_blocks(short, "Вопрос", len) == short


def test_its_passages_keep_scope_and_prioritize_matching_paragraph():
    body = "## Условия\n\n" + "\n\n".join(f"Строка {n}." for n in range(50))
    passages = collect_evidence("Документ: Продажи\n" + body, "Что?", paragraph_titles={"Продажи"})
    assert len(passages) == 50
    result = prioritize_passages(passages, [("Продажи", "Строка 49.")])
    assert len(result) == 32
    assert result[0] == EvidencePassage("Продажи", "Условия", "Строка 49.")


def test_two_queries_and_lexical_hits_share_shortlist():
    a, b, c, d = [SimpleNamespace(chunk_id=i) for i in range(4)]
    assert merge_hits([SearchHits([a, b], [c], []), SearchHits([d], [a], [])]) == [a, d, c, b]


def test_weak_winner_requires_agreement_and_a_matching_term():
    first = SimpleNamespace(content="Коричневой черточкой обозначено")
    items = [first, SimpleNamespace(content="Иное")]
    scores = [0.008, 0.007]
    question = "Коричневая полоска?"
    assert consistent_winner(first, items, [scores, scores], question)
    assert not consistent_winner(first, items, [scores, scores[::-1]], question)
    assert not consistent_winner(first, items, [scores, scores], "Синий значок?")
    assert not consistent_winner(first, items, [scores, [0.01, 0.01]], question)


@pytest.mark.asyncio
@pytest.mark.parametrize("target,counts", [(0, [48]), (59, [48]), (39, [48, 12])])
async def test_second_pass_uses_only_unscored_chunks(target, counts):
    def item(i):
        return VectorSearchResultSchema(document_title=f"Документ {i}", document_id=uuid4(), chunk_id=uuid4(),
                                        content=f"Текст {i}.", document_url=f"https://example.org/{i}",
                                        chunk_index=0, similarity=0.8)
    hits = [item(i) for i in range(60)]
    selected = hits[target]
    llm = Mock()
    llm.rewrite_query.return_value = "Вопрос"
    llm.generate.return_value = LLMAnswerSchema(answerable=True, answer=selected.content,
                                               source_titles=[selected.document_title])
    db = SimpleNamespace(document_chunks=SimpleNamespace(search_lexical=AsyncMock(return_value=hits[40:]),
                                                         get_neigbors=AsyncMock(return_value=[])),
                         documents=SimpleNamespace(get_one=AsyncMock(return_value=SimpleNamespace(
                             content=selected.content, title=selected.document_title,
                             source_type="onec_erp25lts", images=[]))))
    search = SimpleNamespace(search=AsyncMock(return_value=hits[:40]))
    ranker = Mock()
    ranker.rerank.side_effect = lambda q, texts: [0.95 if selected.content in t else 0.001 for t in texts]
    with capture_trace() as trace:
        result = await RAGService(db, search, llm, ranker).answer("Вопрос")
    assert result.sources[0].url == selected.document_url
    assert [len(call.args[1]) for call in ranker.rerank.call_args_list[:-1]] == counts
    assert len(trace["candidates"]) == sum(counts)
    assert trace["retrieved"] == 60


def test_token_metrics_only_when_tracing():
    tokenizer = Mock(return_value={"input_ids": [[1], [1, 2]]})
    count_inputs("reranker", tokenizer, ["a", "b"])
    tokenizer.assert_not_called()
    with capture_trace() as trace:
        count_inputs("reranker", tokenizer, ["a", "b"])
    assert trace["token_counts"] == [dict(stage="reranker", items=2, total=3, longest=2)]


def test_creation_requires_one_exact_title_and_documented_actions():
    doc = SimpleNamespace(source_type="onec_erp25lts", title="Продажи → Заказ клиента",
                          content="Для оформления заказа предназначен документ Заказ клиента.\n\n"
                                  "Документ можно создать:\n\n- из списка заказов;\n\n- по заявке.")
    question = "Как создать заказ клиента в 1С?"
    assert operation_scope(question, [doc]).text.endswith("- из списка заказов;\n- по заявке.")
    assert operation_scope(question, [doc, doc]) is None
    assert operation_scope("Как создать заказ клиента без соглашения?", [doc]) is None
    doc.content = doc.content.partition("\n\n")[0]
    assert operation_scope(question, [doc]) is None


def test_actual_chat_template_is_counted():
    model = object.__new__(provider_class())
    model.tokenizer = Mock(return_value={"input_ids": list(range(123))})
    model.tokenizer.apply_chat_template.return_value = "Промпт вместе с вопросом"
    assert model._selection_size("Вопрос") == 123
    model.tokenizer.assert_called_once_with("Промпт вместе с вопросом")


def test_rare_label_survives_candidate_limit_and_replaces_wrong_hint():
    pool = [SimpleNamespace(chunk_id=i, content="Другие сведения") for i in range(67)]
    label = SimpleNamespace(chunk_id=67, content="Установите флаг «Обособленно».")
    pool.append(label)
    hint = "Как посмотреть количество забронированных товаров?"
    corrected, ranked = protect_labels("Как посмотреть обасобленное кол-во таваров?", hint, pool)
    assert corrected == "Как посмотреть Обособленно кол-во таваров?"
    assert ranked[0] == label and pool[-1] == label
    assert protect_labels("Как посмотреть необособленное количество?", hint, pool) == (hint, pool)


def test_article_introduction_survives_passage_limit():
    body = [EvidencePassage("Заказ", "", f"Строка {n}.") for n in range(61)]
    intro = EvidencePassage("Возврат", "", "Для оформления возврата предназначен документ.")
    ranked = prioritize_passages(body + [intro], [("Заказ", p.text) for p in body])
    assert len(ranked) == 32 and ranked[0] == body[0] and intro in ranked


def test_general_order_entry_and_picking_are_separate():
    context = ("Документ: Продажи → Сборка заказа и корректировка заказа\nСканировать товар."
               "\n\n---\n\nДокумент: Форма подбора\nВыбрать товар.")
    regular = collect_evidence(context, "Как мне быстро закинуть товар в заказ?")
    assert [p.text for p in regular] == ["Выбрать товар."]
    explicit = collect_evidence(context, "Как добавить товар в заказ при сборке?")
    assert any(p.text == "Сканировать товар." for p in explicit)


def test_location_question_keeps_best_selected_form_and_conditions():
    model = object.__new__(provider_class())
    model._selection_size = Mock(return_value=100)
    model._generate_text = Mock(return_value='{"sections":[1,2,3]}')
    passages = [EvidencePassage("Подбор", "", "Колонка в резерве."),
                EvidencePassage("Заказ", "", "Соседняя форма."),
                EvidencePassage("Подбор", "", "При вводе количества.")]
    result = model.generate_extractive("Где посмотреть резерв?", serialize_evidence(passages))
    assert result.source_titles == ["Подбор"]
    assert result.answer == "Колонка в резерве.\n\nПри вводе количества."
    assert model._generate_text.call_count == 1


def test_review_has_own_budget_and_rejects_malformed_result():
    model = object.__new__(provider_class())
    model._generate_text = Mock(side_effect=['{"sections":[2]}', '{"sections":[', '{"sections":[3]}'])
    passages = [EvidencePassage("Заявка", "", "Первый текст."), EvidencePassage("Возврат", "", "Второй текст.")]
    assert model._review_selected_blocks("Как оформить возврат?", passages) == passages[1:]
    assert model._generate_text.call_args.kwargs["max_new_tokens"] == 24
    with pytest.raises(RuntimeError):
        model._review_selected_blocks("Как оформить возврат?", passages)


@pytest.mark.asyncio
async def test_test_runner_waits_for_timed_out_model_without_charging_next_request(monkeypatch):
    from src.services.rag import settings

    monkeypatch.setattr(ai_capacity, "_gpu_lock", asyncio.Lock())
    monkeypatch.setattr(settings, "RAG_MODEL_BUDGET_SECONDS", 0.05)
    release = threading.Event()
    entered = threading.Event()

    def slow(question):
        entered.set()
        release.wait(2)
        return "OFF_TOPIC"

    rag = RAGService(None, None, SimpleNamespace(rewrite_query=slow), None)
    case = load_cases("dev")[-1]
    task = asyncio.create_task(run_case(rag, case, []))
    try:
        async with asyncio.timeout(1):
            while not ai_capacity._draining:
                await asyncio.sleep(.005)
        assert entered.is_set() and not task.done()
        with pytest.raises(TimeoutError, match="still finishing"):
            await rag.answer("Вопрос")
        await asyncio.sleep(.02)
    finally:
        release.set()
    row = await task
    assert row["failed_stage"] == "rewrite"
    assert row["recovery_seconds"] >= .015
    assert row["operations"][0]["compute_seconds"] > row["seconds"]
    assert not ai_capacity._gpu_lock.locked()
    assert (await run_case(rag, case, []))["issues"] == []
