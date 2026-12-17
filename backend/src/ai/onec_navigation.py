"""Resolve unqualified help questions to headings in the imported 1C manual."""
import re

from src.ai.illustrations import evidence_text


# Normalize common requests separately from the names of manual sections.
_VIEW = r"(?:(?:по|про)?смотреть|проверить|увидеть|найти|узнать|открыть|глянуть|поглядеть|взглянуть на|вывести|показать)"
_CREATE = r"(?:создать|оформить|сформировать|сделать|завести|добавить|зарегистрировать)"
_STOCK = r"остат(?:ки|ок|кам|ков)"
_GOODS = r"(?:товар(?:ов|а|ы)?|номенклатур[ыау]|продукци[ию])"
_WAREHOUSE = r"(?:на (?:всех )?складах|на складе|по складам|по складу)"
_TOPICS = (
    (rf"(?:{_VIEW} )?(?:отчет (?:по |об )?)?(?:складские )?{_STOCK}"
     rf"(?: (?:по )?{_GOODS})?(?: {_WAREHOUSE})?",
     "Отчет «Остатки и доступность товаров»"),
    (rf"(?:{_VIEW} )?{_WAREHOUSE} {_STOCK}(?: {_GOODS})?",
     "Отчет «Остатки и доступность товаров»"),
    (rf"{_CREATE} заказ поставщику", "Заказ поставщику → Формирование заказов"),
    (r"(?:подобрать|добавить|выбрать) товар(?:ы)? в заказ(?:е)?(?: клиента)?",
     "Форма подбора товаров и складов из заказа"),
    (rf"(?:{_CREATE}|провести) возврат(?: товар(?:ов|а)?)? поставщику",
     "Возврат товаров поставщику"),
    (rf"(?:(?:{_CREATE}|провести) перемещение|переместить|перевести)"
     rf"(?: {_GOODS})? (?:между складами|с(?:о)? склада на склад|с одного склада на другой(?: склад)?)",
     "Операция перемещения товаров со склада на склад"),
    (rf"(?:{_CREATE} заказ|заказать) на производство", "Заказы на производство"),
    (rf"{_CREATE} кассу(?: предприятия| организации)?", "Кассы предприятия"),
)


def _normalize(question: str) -> str:
    text = normalized_heading(question)
    text = re.sub(r"\bв 1[сc](?::?erp)?\b", " ", text)
    text = re.sub(r"\b(?:подскажите|скажите|пожалуйста)\b[, ]*", " ", text)
    return " ".join(text.strip(" ,?!.").split())


def heading_for(question: str) -> str | None:
    # Restrict shortcuts to complete, general questions. Additional conditions,
    # actual balances, errors, negation and other cases go through normal retrieval.
    text = _normalize(question)
    for pattern, heading in _TOPICS:
        if re.fullmatch(r"(?:как |где |где и как |как и где )?(?:мне )?(?:можно )?" + pattern, text):
            return heading
    definition = re.fullmatch(
        r"(?:что такое|что означает(?: термин)?|для чего (?:нуж(?:ен|на|ны|но)|"
        r"предназначен[аыо]?|использу(?:ется|ются))|зачем нуж(?:ен|на|ны|но)) (.{3,130})",
        text,
    )
    if definition:
        return definition[1].strip() or None
    return None


def normalized_heading(heading: str) -> str:
    return re.sub(r'["«»“”]', "", heading.casefold().replace("ё", "е")).strip()


def introduction(content: str) -> str:
    """Keep the introductory paragraphs, including an associated list, intact."""
    paragraphs = re.split(r"\n\s*\n", evidence_text(content).strip())
    selected = []
    for paragraph in paragraphs:
        if paragraph.startswith("#"):
            if selected:
                break
            continue
        if selected and not paragraph.startswith(("- ", "• ")) and not selected[-1].endswith(":"):
            if sum(map(len, selected)) >= 500 or selected[-1].startswith(("- ", "• ")):
                break
        selected.append(paragraph)
        if sum(map(len, selected)) > 1800:
            return selected[0] if 100 <= len(selected[0]) <= 1200 and not selected[0].endswith(":") else ""
    return "\n\n".join(selected).strip()


def menu_target(question: str) -> str | None:
    text = _normalize(question)
    match = re.fullmatch(
        r"(?:где (?:можно )?(?:регистрируется|находится|найти|открыть|создать|"
        r"регистрировать|оформить)|как (?:открыть|найти)|в каком разделе (?:находится|открыть)) "
        r"(?:в 1[сc](?::?erp)? )?(?:(?:документ|отчет|справочник|журнал|список) )?(.{4,100})",
        text,
    )
    return match[1] if match else None


def menu_excerpt(content: str, target: str) -> str:
    """Use an actual path in the manual, never infer menu items from a title."""
    for paragraph in re.split(r"\n\s*\n", evidence_text(content)):
        text = normalized_heading(paragraph)
        if (len(paragraph) <= 1100 and re.search(r"\s[–—-]\s| → ", text)
                and re.search(r"(?<!\w)" + re.escape(target) + r"(?!\w)", text)
                and re.search(r"\b(?:списке|разделе|отчет|документ|меню|ссылке|справочник)\b", text)):
            return paragraph.strip()
    return ""


def matching_menu(question: str, ranked):
    """Recover an explicit menu path if the selector abstains on a navigation query."""
    match = re.fullmatch(
        rf"(?:как |где |в каком разделе )(?:можно )?(?:{_VIEW} )?(.+)", _normalize(question)
    )
    if not match:
        return None
    subject = match[1]
    if re.search(r"\b(?:не|нет|без|кроме|если|за|при|или|сейчас|сегодня|вчера|мой|наш)\b", subject):
        return None
    # Require all significant terms in the same paragraph, in addition to
    # a strong reranker score and a concrete multi-level navigation path.
    words = [w for w in re.findall(r"\w+", subject) if w not in {"в", "на", "по", "и", "для"}]
    if len(words) < 2 or any(len(w) < 4 for w in words):
        return None
    for passage, score in ranked[:8]:
        if score < 0.85:
            continue
        for paragraph in evidence_text(passage.text).split("\n\n"):
            if not 35 <= len(paragraph) <= 1000 or len(re.findall(r"\s[–—-]\s| → ", paragraph)) < 2:
                continue
            text = normalized_heading(paragraph)
            if all(re.search(r"\b" + re.escape(w[:max(4, len(w)-2)]) + r"\w*\b", text) for w in words):
                return passage.title, paragraph
    return None
