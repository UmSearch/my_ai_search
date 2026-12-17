from unittest.mock import AsyncMock, Mock

import pytest
from sqlalchemy.dialects.postgresql import asyncpg

from src.ai.evaluation.dataset import Case, normalize, rank
from src.ai.evaluation.metrics import search_timings, valid_sources
from src.ai.evidence import EvidencePassage, serialize_evidence
from src.ai.llm.answer_scope import followup_evidence, requested_output_supported, resolve_setting, transaction_status
from src.ai.onec_scope import prioritize_interface
from src.ai.rag_trace import capture_trace, search_timer
from src.repositories.document_chunk import DocumentChunkRepository
from tests.test_decode_budget_unit import provider_class


def passage(text, title="Заказ"):
    return EvidencePassage(title, "Подбор", text)


@pytest.mark.parametrize("question,live", [
    ("Проведена ли наша реализация №481?", True),
    ("Оплачен ли заказ АА-000001?", True),
    ("Какой статус у моего заказа?", True),
    ("Как узнать, оплачен ли наш заказ вчера?", False),
    ("Где посмотреть статус заказа №1234?", False),
    ("Почему не проведена наша реализация?", False),
    ("Какой статус у нового заказа по умолчанию?", False),
])
def test_transaction_or_instruction(question, live):
    assert transaction_status(question) == live


def test_transaction_never_uses_example_if_intent_model_says_work():
    provider = object.__new__(provider_class())
    provider._complete = Mock(return_value="WORK")
    assert provider.rewrite_query("Оплачен ли наш заказ №4500?") == "NOT_FOUND"
    provider._complete.assert_called_once()


def test_output_requires_right_form_and_operation_on_the_same_block():
    export = "Как выгрузить товары в Excel?"
    assert not requested_output_supported(export, [passage("Выгрузка данных."), passage("Формат Excel.")])
    assert requested_output_supported(export, [passage("Сохраните таблицу в файл XLSX.")])
    labels = "Можно ли распечатать ценники из формы подбора?"
    default = passage("Печать ценников доступна из раздела Продажи.")
    assert not requested_output_supported(labels, [default])
    assert requested_output_supported("Где распечатать ценник?", [default])
    assert requested_output_supported(labels, [passage("Из формы подбора печать ценников недоступна.")])


def test_wrong_selection_is_rejected_even_when_correct_block_was_available():
    model = object.__new__(provider_class())
    model._selection_size = Mock(return_value=100)
    model._generate_text = Mock(return_value='{"sections":[1]}')
    blocks = [passage("Перенесите в документ."), passage("Выгрузите список в Excel.")]
    answer = model.generate_extractive("Как выгрузить список в Excel?", serialize_evidence(blocks))
    assert not answer.answerable


def test_setting_replaces_selected_list_before_verification():
    model = object.__new__(provider_class())
    model._selection_size = Mock(return_value=100)
    model._generate_text = Mock(return_value='{"sections":[2]}')
    model._complete = Mock(return_value="VALID")
    setting = passage("Использование заявки на возврат определяется функциональной опцией Продажи – Заявки на возврат.",
                      "Заявка на возврат товаров от клиента")
    listing = passage("Оформленные заявки отображаются в списке документов Продажи – Заявки.", setting.title)
    with capture_trace() as trace:
        result = model.generate_extractive("Где включить заявки на вазврат от клиента?",
                                           serialize_evidence([setting, listing]))
    assert result.answer == f"{setting.section}\n\n{setting.text}"
    assert setting.text in model._complete.call_args.args[1]
    assert trace["selection_ids"] == [2] and trace["answer_ids"] == [1]


def test_setting_does_not_borrow_other_documents_or_guess_between_options():
    question = "Как включить заявки на ремонт?"
    listing = passage("Заявки на ремонт отображаются в списке документов.")
    setting = "Использование определяется функциональной опцией Сервис – Заявки на ремонт."
    assert not resolve_setting(question, [listing], [listing, passage(setting, "Другая форма")])
    assert not resolve_setting(question, [listing], [listing, passage(setting), passage("Ещё одна " + setting)])
    assert resolve_setting("Где посмотреть заявки на ремонт?", [listing], [listing]) == [listing]


def test_compaction_preserves_unresolved_conditions_and_distinct_sections():
    question = "Откуда подставляется сотрудник и кто попадёт туда, если отдела нет?"
    blocks = [passage("Сотрудник заполняется из отдела."),
              passage("Если есть подразделение, выбирается текущий пользователь."), passage("Подробности.")]
    assert followup_evidence(question, blocks, blocks) == blocks
    question = "Как включить контроль заказа и где посмотреть статус заказа?"
    blocks = [passage("Настройка контроля заказа."), passage("Колонка статуса заказа.", "Список"), passage("Условия.")]
    assert followup_evidence(question, blocks, blocks) == blocks


def test_compound_question_keeps_matching_form_only():
    model = object.__new__(provider_class())
    model._selection_size = Mock(return_value=100)
    model._generate_text = Mock(return_value='{"sections":[1]}')
    blocks = [passage("Открывается форма Подбор склада для необособленного обеспечения."),
              passage("Из формы заявки предусмотрена расшифровка резерва."),
              passage("Из формы подбора склада для необособленного обеспечения предусмотрена расшифровка резерва.")]
    result = model.generate_extractive("Какая это форма и можно ли из неё расшифровать резерв?",
                                       serialize_evidence(blocks))
    assert blocks[2].text in result.answer
    assert blocks[1].text not in result.answer


def test_review_corrects_invalid_json_once_and_distinguishes_empty():
    model = object.__new__(provider_class())
    blocks = [passage("Пример")]
    model._generate_text = Mock(side_effect=['{"sections":[2]}', '{"sections":[1]}'])
    assert model._review_selected_blocks("Как сделать?", blocks) == blocks
    model._generate_text = Mock(return_value='{"sections":[]}')
    assert model._select_ids(model.SELECTION_PROMPT, "Как сделать?", blocks) == []
    assert model._generate_text.call_count == 1
    model._generate_text = Mock(return_value='{"sections":[0]}')
    with pytest.raises(RuntimeError, match="выбора цитат"):
        model._select_ids(model.SELECTION_PROMPT, "Как сделать?", blocks)
    assert model._generate_text.call_count == 2


def test_interface_order_retains_scores_and_explicit_self_service():
    ranked = [(passage("Доступность на складе", "Самообслуживание клиентов"), .98),
              (passage("Описание остатков"), .7),
              (passage("Для остатков по всем складам необходимо снять флаг Только склад."), .08)]
    q = "Вижу остатки одного склада, как глянуть остальные?"
    ordered = prioritize_interface(ranked, q, "")
    assert ordered == [ranked[2], ranked[1], ranked[0]]
    assert prioritize_interface(ranked, "Самообслуживание клиентов", "") == ranked


def test_extra_url_requires_main_source_and_exact_paragraph():
    case = Case("x", "direct", "?", ("filters",), ("main",), supporting=(("extra", "про фильтры"),))
    assert valid_sources(case, ["main", "extra"], "Про фильтры.")
    assert not valid_sources(case, ["extra"], "Про фильтры.")
    assert not valid_sources(case, ["main", "extra"], "Другое.")
    assert not valid_sources(case, ["main", "other"], "Про фильтры.")


def test_alternative_requires_complete_fact():
    assert not rank([normalize("Чек ККМ до закрытия смены")], "sales.cash_moves")
    assert not rank(["еще открыть виды запасов", "на форме документа выбытия"], "sales.stock_kind")


def test_timing_sums_both_queries_and_excludes_errors():
    with capture_trace() as trace:
        with search_timer("embedding_cpu"):
            pass
    assert trace["search_steps"][0]["seconds"] >= 0
    events = [{"step": "lexical_sql", "seconds": s} for s in (1, 2)]
    times = search_timings([{"search_steps": events}, {"search_steps": events, "error": "TimeoutError"}])
    assert times == {"lexical_sql": {"questions": 1, "median_seconds": 3}}


@pytest.mark.asyncio
async def test_search_sql_uses_stored_lexemes_and_skips_embedding_payload():
    session = Mock()
    session.execute = AsyncMock()
    session.execute.return_value = Mock()
    session.execute.return_value.all.return_value = []
    repo = DocumentChunkRepository(session)

    def compiled():
        return str(session.execute.await_args.args[0].compile(dialect=asyncpg.dialect()))

    await repo.search_lexical("Как не проводить заказы клиентов?", top_k=10)
    sql = compiled()
    assert "to_tsvector(" not in sql
    assert "documents.lexemes @@" in sql
    assert "document_chunks.lexemes @@" in sql
    assert "document_chunks.search_text LIKE" in sql
    assert "lower(" not in sql
    assert "UNION ALL" in sql
    assert "document_chunks.embedding" not in sql
    assert "ORDER BY lexical_score DESC" in sql
    assert "document_chunks.is_active IS true" in sql
    await repo.search_lexical("XML JSON")
    assert "plainto_tsquery" not in compiled()
    await repo.search_similar([0.1] * 1024, 5)
    assert "document_chunks.embedding," not in compiled()
