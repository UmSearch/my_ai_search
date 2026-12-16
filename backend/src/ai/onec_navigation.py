"""Resolve unqualified help questions to headings in the imported 1C manual."""
import re

from src.ai.illustrations import evidence_text


# User vocabulary -> manual headings. Never answer from this list.
_TOPICS = (
    (r"(?:посмотреть|проверить|увидеть|найти|узнать|посмотреть отчет по) "
     r"остат(?:ки|ок|кам)(?: товар(?:ов|а)| номенклатуры)?(?: на (?:всех )?складах| на складе| по складам)?",
     "Отчет «Остатки и доступность товаров»"),
    (r"(?:создать|оформить|сформировать|сделать|завести) заказ поставщику",
     "Заказ поставщику → Формирование заказов"),
    (r"(?:подобрать|добавить|выбрать) товар(?:ы)? в заказ(?:е)?(?: клиента)?",
     "Форма подбора товаров и складов из заказа"),
    (r"(?:создать|сделать|оформить|провести) возврат(?: товар(?:ов|а)?)? поставщику",
     "Возврат товаров поставщику"),
)


def heading_for(question: str) -> str | None:
    # Restrict shortcuts to complete, general questions. Additional conditions,
    # actual balances, errors, negation and other cases go through normal retrieval.
    text = question.lower().replace("ё", "е")
    text = re.sub(r"\bв 1[сc](?::?erp)?\b", " ", text)
    text = " ".join(text.strip(" ?!.").split())
    for pattern, heading in _TOPICS:
        if re.fullmatch(r"(?:как |где |где и как )?(?:можно )?" + pattern, text):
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
    text = normalized_heading(question).strip(" ?!.")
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
