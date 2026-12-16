import pytest

from src.ai.onec_navigation import heading_for, introduction, menu_excerpt, menu_target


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
