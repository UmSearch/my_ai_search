"""Область поиска в оглавлении ИТС. Решение принимается по словам пользователя."""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class ProcessScope:
    name: str
    # Достаточно одного из фрагментов пути в оглавлении, включая родительские разделы.
    titles: tuple[str, ...]
    restrict: bool = True

    def matches(self, title: str) -> bool:
        return any(term in title.lower() for term in self.titles)


_SELECTION = "форма подбора товаров"
_SERIES = "указание серий при подборе"
_GOODS = r"\b(?:т[оа]вар|номенклатур|п[оа]зиц|строк|строчк|к[оа]рзин)"
_PICK = r"\bп[оа]д(?:б[оo]р|бир|[оo]?бра)"
_QUANTITY = r"\b(?:ввод\w*|ввожу|ввести)\s+(?:количеств|кол ва)"
_FROM_ORDER = r"\bиз (?:заказ|ордер)"
_TO_ORDER = r"\bв заказ\b"
_CUSTOMER = r"\bот (?:клиент|покупател)"
_SUPPLIER = r"\bпостав[щш]ик"
_RETURN = r"\bв[оа]зврат"


def _return_scope(text: str) -> ProcessScope | None:
    if re.search(r"\b(?:денег|денежн|оплат|аванс|тар[аыуе]|сертификат|комиссионер|комитент|егаис)", text):
        return None
    if re.search(r"\b(?:ос\b|основн\w* средств)", text):
        if re.search(_CUSTOMER, text):
            return ProcessScope("asset_return", ("принятие к учету → возврат от покупателя",))
        return None
    if re.search(r"\bсредств\b", text):
        return None
    if re.search(r"\b(?:розниц|рознич|рмк\b|кассов\w* смен)", text):
        return ProcessScope("retail_return", ("розничные продажи",))
    if re.search(r"\bпостав[щш]ику\b", text):
        return ProcessScope("supplier_return", (". возврат товаров поставщику",))
    if re.search(_CUSTOMER, text):
        return ProcessScope("customer_return", ("возврат товаров от клиента",))
    return None


def _selection_scope(text: str) -> ProcessScope | None:
    # Подбор ИЗ заказа заполняет другой документ, подбор В заказ наполняет корзину.
    if re.search(_FROM_ORDER, text) and not re.search(r"\bформ\w* подбора", text):
        if re.search(_TO_ORDER, text):
            return None
        sales = re.search(r"\b(?:реализац|отгруз|продаж|клиент|покупател)", text)
        purchase = re.search(r"\b(?:приобретен|поступлен|закуп|постав[щш]ик)", text)
        if sales and purchase:
            return None
        if sales:
            return ProcessScope("sales_from_orders", ("реализация товаров и услуг → подбор товаров из",))
        if purchase:
            return ProcessScope("purchase_from_orders", ("приобретение товаров и услуг → подбор товаров из",))
        return ProcessScope("from_orders", ("подбор товаров из заказов/ордеров",), restrict=False)
    if re.search(r"\b(?:ордер|производств|ремонт|сборк|закуп|поступлени[ея] товаров|возврат|планирован)", text):
        return None
    if re.search(_SUPPLIER, text):
        return None
    # Обе формы описывают распределение по группе складов и разбиение строк заказа.
    if re.search(r"\b(?:сери|групп\w* склад|разби\w* (?:на \w+ )?(?:строк|строчк)|задво)", text):
        return ProcessScope("series_selection", (_SERIES, _SELECTION))
    if re.search(_GOODS, text) or re.search(r"\b(?:заказ|цен[аыуе]\b|скидк|резерв|остатк|склад|количеств)", text):
        return ProcessScope("order_selection", (_SELECTION,))
    return None


def identify_process(question: str) -> ProcessScope | None:
    text = " ".join(re.findall(r"[а-яa-z0-9]+", question.lower().replace("ё", "е")))
    if re.search(r"\b(?:отличи|отлича|сравни|разниц)", text):
        return None
    if re.search(_SUPPLIER, text) and re.search(r"\b(?:покупател|клиент)", text):
        return None
    if re.search(r"\bбизнес сеть\b", text):
        if re.search(r"\b(?:эдо|доставк|подпис)", text):
            return None
        return ProcessScope("business_network", (
            "с помощью сервиса 1с:бизнес-сеть", "1с:бизнес-сеть. торговая площадка",
            "взаимодействие с партнерами с использованием сервиса «1с:бизнес-сеть»",
        ))
    if re.search(_RETURN, text):
        return _return_scope(text)
    if re.search(r"\bзаказ\w* на доставк", text):
        return ProcessScope("delivery_order", ("заказ на доставку", "заказа на доставку"))
    if re.search(_PICK, text) or re.search(_QUANTITY, text) or re.search(r"\bколонк\w* в резерве\b", text):
        return _selection_scope(text)
    if re.search(_TO_ORDER, text) and re.search(_GOODS, text) and re.search(r"\bперетащ|\bперетяг", text):
        return _selection_scope(text)
    if re.search(r"\bоптов\w* продаж", text):
        return ProcessScope("wholesale", ("оптовые продажи",))
    if re.search(r"\bреализац", text) and re.search(r"\bнескольк\w* склад", text):
        return ProcessScope("sales_warehouses", ("реализация товаров и услуг",))
    if re.search(r"\bагент?ск", text) and "продаж" in text and "услуг" in text:
        return ProcessScope("agent_sales", ("агентские (комиссионные) услуги",))
    # По одному остатку или цвету нельзя установить форму. Только расширяем выдачу.
    if re.search(r"\bостатк", text) and re.search(r"\b(?:одного|один|только) склад", text):
        return ProcessScope("warehouse_visibility", (_SELECTION, _SERIES), restrict=False)
    if re.search(_GOODS, text) and re.search(r"\b(?:полоск|черточк|черта\b)", text):
        return ProcessScope("list_marker", (_SELECTION,), restrict=False)
    return None
