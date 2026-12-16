"""Выбор области применения цитат из руководства 1С до передачи в модель."""

import json
import re
from pathlib import Path

from src.ai.evidence import EvidencePassage
from src.ai.onec_assets import SOURCE

_PROCEDURES = json.loads(Path(__file__).with_name("onec_procedures.json").read_text(encoding="utf-8"))


class IncompleteProcedure(Exception):
    """В найденной статье нельзя подтвердить обязательные части операции."""


def _procedure_passage(procedure, documents):
    # Берём текст из актуальной статьи целиком по абзацам, в порядке руководства.
    matches = [d for d in documents if getattr(d, "source_type", None) == SOURCE
               and getattr(d, "source_url", "").endswith("/bookmark/" + procedure["article"])]
    if len(matches) != 1:
        raise IncompleteProcedure(procedure["operation"])
    doc = matches[0]
    paragraphs = (doc.content or "").split("\n\n")
    steps = []
    start = 0
    for anchors in procedure["required_paragraphs"]:
        positions = [i for i in range(start, len(paragraphs))
                     if all(term in paragraphs[i] for term in anchors)]
        if len(positions) != 1:
            raise IncompleteProcedure(procedure["operation"])
        start = positions[0] + 1
        steps.append(paragraphs[positions[0]])
    return EvidencePassage(doc.title, "", "\n".join(steps))


_OPERATION = re.compile(
    r"как\s+(?:в\s+1[сc]\s+)?(?:оформить|создать|сформировать)\s+"
    r"(?:документ\s+)?(.+?)(?:\s+в\s+1[сc])?[?.!]*", re.I,
)
_CREATION = re.compile(r"документ можно (?:создать|сформировать|оформить):", re.I)
_SELF_SERVICE = re.compile(r"самообслужив|личн\w* кабинет|портал\w* клиент", re.I)
_LOCATION = re.compile(r"\b(?:где|куда|на какой|в какой|какой командой|как (?:по)?смотр|как гляну)", re.I)
_CONTROL = re.compile(r"\b(?:закладк|вкладк|колонк|гиперссылк|функциональн\w+ опци|флаг|команд)\w*", re.I)


def prioritize_interface(ranked, question, hint):
    """Уточняем порядок цитат, сохраняя исходные оценки модели для диагностики."""
    location = _LOCATION.search(question) or _LOCATION.search(hint or "")
    standard = not _SELF_SERVICE.search(question)
    if not ranked:
        return []
    setting = re.search(r"\b(?:включ|настро|отключ)\w*", question, re.I)
    # Когда видна только часть списка, ищем управление ограничением выдачи.
    restricted = re.search(r"\b(?:одн\w+|только|тока)\b.*\b(?:остальн|друг|все)", question, re.I)
    terms = {w[:5] for w in re.findall(r"[а-яё]{5,}", (question + " " + (hint or "")).lower())}
    best = ranked[0][1]

    def priority(item):
        passage, score = item
        if standard and _SELF_SERVICE.search(passage.title):
            return -1
        if not location or not _CONTROL.search(passage.text):
            return 0
        text = passage.text.lower()
        context = text + " " + passage.title.lower()
        if sum(term in context for term in terms) < 2:
            return 0
        if restricted and re.search(r"снять (?:флаг|отбор|ограничение)", text):
            return 3
        if score < best * 0.85:
            return 0
        if setting and re.search(r"функциональн\w+ опци", text):
            return 2
        if "колонк" in text and "закладк" in text and "закладк" not in question.lower():
            return 2
        return 1

    return sorted(ranked, key=priority, reverse=True)


def _operation_name(text: str) -> str:
    name = " ".join(text.lower().replace("ё", "е").strip(' «»"').split())
    # В заголовках ИТС контрагент часто именуется клиентом.
    name = re.sub(r"\bот покупателя\b", "от клиента", name)
    return re.sub(r"\bтовар(?:а|ов) (?=от клиента\b)", "", name)


def _creation_block(document) -> EvidencePassage | None:
    """Берём определение документа и целый список способов создания до первого подзаголовка."""
    intro = re.split(r"(?m)^#{1,6} ", document.content or "", maxsplit=1)[0].split("\n\n")
    definition = intro[0].strip()
    if not re.search(r"\bпредназначен документ\b", definition, re.I):
        return None
    for i, paragraph in enumerate(intro):
        if not _CREATION.fullmatch(paragraph.strip()):
            continue
        conditions = [p for p in intro[1:i] if re.match(r"Документ .+ используется, когда\b", p, re.I)]
        lines = [definition, *conditions, paragraph.strip()]
        start = len(lines)
        for item in intro[i + 1:]:
            if not item.startswith("- "):
                break
            lines.append(item)
        if len(lines) > start:
            return EvidencePassage(document.title, "", "\n".join(lines))
    return None


def operation_scope(question, documents):
    """Точное совпадение операции без потери условий. При неоднозначности оставляем обычный поиск."""
    action = re.fullmatch(r"как (?:в 1[сc] )?(.+?)(?: в 1[сc])?[?.!]*", _operation_name(question))
    if action:
        for procedure in _PROCEDURES:
            if action[1] in (procedure["operation"], *procedure["aliases"]):
                return _procedure_passage(procedure, documents)
    match = _OPERATION.fullmatch(question.strip())
    if not match:
        return None
    operation = _operation_name(match[1])
    matches = [d for d in documents if getattr(d, "source_type", None) == SOURCE
               and _operation_name(d.title.split(" → ")[-1]) == operation]
    return _creation_block(matches[0]) if len(matches) == 1 else None


def keep_exception_conditions(passages, documents):
    """Частный сценарий не должен потерять обязательное условие из начала статьи."""
    restrictions = {}
    for doc in documents:
        if getattr(doc, "source_type", None) != SOURCE:
            continue
        opening = (doc.content or "").partition("\n\n")[0]
        if re.search(r"\bтолько в случае, если\b", opening, re.I):
            restrictions[doc.title] = opening
    result = []
    for passage in passages:
        condition = restrictions.get(passage.title)
        if condition and condition not in passage.text:
            passage = EvidencePassage(passage.title, passage.section, condition + "\n" + passage.text)
        result.append(passage)
    return result
