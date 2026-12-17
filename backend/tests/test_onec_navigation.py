import pytest

from src.ai.onec_navigation import heading_for, introduction, matching_menu, menu_excerpt, menu_target
from src.ai.evidence import EvidencePassage


@pytest.mark.parametrize(("question", "heading"), [
    ("Как посмотреть остатки товаров на складе в 1С?", "Остатки и доступность"),
    ("Где проверить остатки по складам?", "Остатки и доступность"),
    ("Что такое заказ поставщику?", "заказ поставщику"),
    ("Для чего нужен отчёт Остатки и доступность товаров?", "остатки и доступность товаров"),
    ("Как оформить заказ поставщику?", "Формирование заказов"),
    ("Как подобрать товары в заказе клиента?", "Форма подбора"),
    ("Как в 1С:ERP оформить возврат поставщику?", "Возврат товаров поставщику"),
])
def test_general_manual_questions(question, heading):
    assert heading in heading_for(question)


@pytest.mark.parametrize("question", [
    "Как оформить заказ поставщику на основании заказа клиента?",
    "Почему не получается создать заказ поставщику?",
    "Как узнать остатки товаров на складе за прошлый год?",
    "Сколько у нас осталось товара?",
    "Как оформить возврат от покупателя?",
])
def test_specific_conditions_require_full_search(question):
    assert heading_for(question) is None


def test_extract_introduction_includes_the_list_but_not_another_operation():
    opening = "Варианты оформления:\n\n- Первый вариант.\n\n- Второй вариант."
    assert introduction(opening + "\n\nДругая операция.") == opening
    assert introduction("Большой раздел " * 200) == ""


def test_menu_answer_requires_named_object_and_a_real_path_in_one_paragraph():
    target = menu_target("Где регистрируется документ «Пересчёт товаров»?")
    assert target == "пересчет товаров"
    intro = "Документ Пересчет товаров хранит результат."
    path = "Документ регистрируется в списке Склад – Проверки – Пересчет товаров."
    assert menu_excerpt(intro + "\n\n" + path, target) == path
    assert not menu_excerpt(intro, target)
    assert not menu_excerpt(path, "заказ клиента")
    assert menu_target("Почему не открывается документ Пересчет товаров?") is None


@pytest.mark.parametrize("question", [
    "как просмотреть остаток товаров на складе?",
    "Подскажите, где просмотреть остатки товара на складе в 1С?",
    "Где найти остатки по складам?",
    "Как в 1С:ERP посмотреть на складе остаток товара?",
    "Где проверить складские остатки?",
    "Как мне увидеть остаток товаров по складу?",
])
def test_stock_report_rephrasing(question):
    assert heading_for(question) == "Отчет «Остатки и доступность товаров»"


@pytest.mark.parametrize(("question", "expected"), [
    ("Как оформить перемещение товара между складами?", "со склада на склад"),
    ("Как переместить товары с одного склада на другой?", "со склада на склад"),
    ("как заказать на производство", "Заказы на производство"),
    ("как создать кассу?", "Кассы предприятия"),
])
def test_document_navigation(question, expected):
    assert expected in heading_for(question)


def test_menu_fallback_requires_textual_evidence_and_no_special_conditions():
    text = "Отчет Продажи по клиентам находится в разделе Продажи – Анализ – Отчеты."
    p = EvidencePassage("Продажи", "", text)
    question = "Где посмотреть продажи по клиентам?"
    assert matching_menu(question, [(p, 0.95)]) == ("Продажи", text)
    assert not matching_menu(question, [(p, 0.2)])
    assert not matching_menu(question, [(EvidencePassage("Продажи", "", "Продажи по клиентам"), 0.98)])
    for q in ("Где посмотреть продажи по клиентам за июнь?", "Где посмотреть закупки по клиентам?",
              "Сколько продаж у нас сегодня?", "Как удалить продажи по клиентам?",
              "Как просмотреть остатки товаров на складе за прошлый год?"):
        assert not matching_menu(q, [(p, 0.99)])
        assert heading_for(q) is None
