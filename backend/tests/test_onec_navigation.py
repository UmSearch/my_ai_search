import pytest

from src.ai.onec_navigation import heading_for, introduction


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
