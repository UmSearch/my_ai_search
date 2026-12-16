"""Проверки, для которых общего тематического сходства с вопросом недостаточно."""

import re

from src.ai.answer_policy import single_lookup


_LOOKUP = re.compile(
    r"\b(?:как|где|куда|каким образом|в каком \w+|можно ли)\b.{0,65}"
    r"\b(?:посмотр|смотр|увид|узна|провер|най|глян|откры|определ|отслед|выясн|получ|поня)\w*",
    re.I,
)
_TRANSACTION = re.compile(
    r"\b(?:оплачен|проведен|отгружен|закрыт|отменен|согласован|доставлен|исполнен|зарезервирован)"
    r"\w*\s+(?:ли\b|у нас\b|мой\b|наш\b)|\b(?:статус|состояние)\b", re.I,
)
_SPECIFIC = re.compile(
    r"\b(?:у нас|у меня|мо[ейяию]\w*|наш\w*|сегодня|вчера\w*|сейчас)\b|"
    r"(?:№|номер\w*|[а-яa-z]+-)\s*\d+|\b\d{4,}\b", re.I,
)


def transaction_status(question: str) -> bool:
    """Состояние конкретного документа нельзя определять по примеру из руководства."""
    text = question.lower().replace("ё", "е")
    return bool(_TRANSACTION.search(text) and _SPECIFIC.search(text)
                and not _LOOKUP.search(text)
                and not re.search(r"\b(?:почему|зачем|если|долж\w*|по умолчанию|как изменить|что означает)\b", text))


_EXCEL = re.compile(r"\b(?:excel|xlsx?|эксел\w*)\b", re.I)
_EXPORT = re.compile(r"\b(?:выгруз|выгруж|экспорт|сохран|вывест|вывод|перенес|скопир)\w*", re.I)
_PRINT = re.compile(r"\b(?:рас)?печат\w*", re.I)
_PICKING = re.compile(r"\b(?:из|в|через|с)\s+форм\w*\s+подбор\w*", re.I)


def requested_output_supported(question: str, passages) -> bool:
    """Действие, объект и явно названное место должны встречаться в одной цитате."""
    checks = []
    if _EXCEL.search(question) and _EXPORT.search(question):
        checks.extend((_EXCEL, _EXPORT))
    if _PRINT.search(question):
        for stem in ("ценник", "этикетк"):
            target = re.compile(rf"\b{stem}\w*", re.I)
            if target.search(question):
                checks.extend((_PRINT, target))
    if not checks:
        return True
    if _PICKING.search(question):
        checks.append(_PICKING)
    return any(all(pattern.search(p.text) for pattern in checks) for p in passages)


_SETTING = re.compile(r"\b(?:функциональн\w* опци|настройк|установи(?:ть|те) флаг|включ\w* возможност)", re.I)
_LIST = re.compile(r"\b(?:отобража|показыва|наход|доступн)\w* в списке\b", re.I)
_OPTION = re.compile(r"\bфункциональн\w* опци\w*\b.*(?:–|—| - )", re.I)
_COMPOUND = re.compile(r"\s+и\s+(?=(?:где|как|когда|что|можно ли|кто|с какой)\b)", re.I)


def _terms(text):
    return {word[:5] for word in re.findall(r"[а-яё]{5,}", text.casefold())
            if word not in {"откуда", "включить", "название", "посмотреть", "можно", "какой", "какая"}}


def compact_lookup(question, selected):
    """Оставляем адрес поля и условие открытия формы, если оно упомянуто."""
    if len(selected) < 2 or not single_lookup(question):
        return selected
    # Опечатка в глаголе может скрыть вопрос о настройке. Путь к опции
    # и условия её включения нельзя заменять ссылкой на поле документа.
    if any(_OPTION.search(p.text) for p in selected):
        return selected
    terms = _terms(question)
    if not terms:
        return selected
    locations = [p for p in selected if _LOCATION.search(p.text) and terms & _terms(p.text)]
    if not locations:
        return selected
    best = max(locations, key=lambda p: len(terms & _terms(p.text)))
    # Сохраняем ограничения. Если несколько полей отвечают на разные
    # части вопроса, не отбрасываем их по одному лишь порядку выдачи.
    covered = _terms(best.text)
    required = re.compile(
        r"\b(?:при настройке|при вводе|только при|необходимо|недоступн|запрещ|невозможн|должен|"
        r"предварительно|обязател|только если|при условии|за исключением)", re.I,
    )
    return [p for p in selected if p == best or required.search(p.text)
            or (p in locations and (terms & _terms(p.text)) - covered)]


def _matches_option(question, block):
    """Путь настройки должен относиться к запрошенному объекту, включая уточнение в заголовке."""
    terms = _terms(question)
    if len(terms) < 2 or not _OPTION.search(block.text):
        return False
    body = _terms(block.text)
    known = body | _terms(block.title.split(" → ")[-1])
    missing = terms - known
    if not terms & body or len(missing) > 1:
        return False
    # Допускается одна замена буквы в одном слове, если остальные слова совпали.
    if not missing:
        return True
    word = missing.pop()
    return any(sum(a != b for a, b in zip(word, w, strict=True)) == 1 for w in body)


def resolve_setting(question, selected, blocks):
    """Список оформленных документов не объясняет, как включить их использование."""
    if not re.search(r"\bвключить\b", question, re.I) or _COMPOUND.search(question):
        return selected
    if not any(_LIST.search(p.text) and not _SETTING.search(p.text) for p in selected):
        return selected
    remaining = [p for p in selected if not _LIST.search(p.text) or _SETTING.search(p.text)]
    if any(_SETTING.search(p.text) for p in remaining):
        return remaining
    titles = {p.title for p in selected}
    options = [p for p in blocks if p.title in titles and _matches_option(question, p)]
    return options if len(options) == 1 else []


_CAUSE = re.compile(r"\b(?:почему|из-за чего|в ч[её]м (?:может быть )?(?:дело|причина))\b", re.I)
_PROHIBITION = re.compile(r"\b(?:нельзя|невозможно|запрещ\w*|не (?:уда[её]тся|получается|могу))\b", re.I)
_SPLIT = re.compile(r"\b(?:нескольк\w*|две|двух|разн\w*)\s+строк\w*\b", re.I)


def resolve_observed_effect(question, selected, blocks):
    """Запрет ручного ввода не объясняет изменение числа строк при переносе."""
    if not (_CAUSE.search(question) and _SPLIT.search(question)
            and re.search(r"\bперен[ое]с\w*", question, re.I)):
        return selected
    if _PROHIBITION.search(question) or re.search(r"\b(?:не|корректиров\w*)\b", question, re.I):
        return selected
    if not selected or not all(_PROHIBITION.search(p.text) for p in selected):
        return selected
    # Учитываем только одну явную причину с тем же событием и результатом.
    explanations = [p for p in blocks if re.search(r"\bпри переносе\b", p.text, re.I)
                    and re.search(r"\b(?:когда|если|при условии)\b", p.text, re.I)
                    and re.search(r"\bавтоматическ\w+ (?:разбиени|разделени)\w* строк", p.text, re.I)]
    return explanations if len(explanations) == 1 else []


def _permission_and_prerequisite(first, selected):
    """Сопоставляем разрешающий флаг с описанием варианта в той же статье."""
    terms = _terms(re.sub(r"\b(?:разрешить|нескольк\w*|одном|документ\w*)\b", " ", first, flags=re.I))
    if not terms:
        return selected
    settings = [p for p in selected if _OPTION.search(p.text) and terms <= _terms(p.text)
                and re.search(r"\bпредварительно (?:нужно|необходимо|следует)\b", p.text, re.I)]
    if len(settings) != 1:
        return selected
    setting = settings[0]
    same_doc = [p for p in selected if p.title == setting.title]
    # Название должно быть подтверждено и условием, и описанием разрешённого действия.
    labels = set()
    for p in same_doc:
        flag = re.search(r"\bустановлен флаг ([^,\n.]+), позволяющ", p.text, re.I)
        if flag and terms <= _terms(p.text):
            labels.add(flag[1].casefold())
    variants = [p for p in same_doc if p.text.lstrip("- ").partition(".")[0].casefold() in labels]
    return [setting, variants[0]] if len(labels) == len(variants) == 1 else selected


_LOCATION = re.compile(r"\b(?:колонк|закладк|поле|вкладк|гиперссылк)", re.I)
_SOURCE = re.compile(r"\b(?:заполня\w*|подставля\w*|бер[её]тся)\s+из\b", re.I)
_ASSIGNEE = re.compile(r"\bесли\b[^.]*\b(?:пользовател|сотрудник|менеджер|ответственн)[^.]*", re.I)


def _condition_matches(condition, text):
    negative = bool(re.search(r"\bне\b", condition, re.I))
    return any(negative == bool(re.search(r"\bне\b", sentence, re.I))
               and _terms(condition) & _terms(sentence)
               for sentence in _ASSIGNEE.findall(text))


def _compact_lookup(first, second, selected):
    """Сокращаем только две связанные справки с явными признаками ответа на обе части."""
    if (re.search(r"\bразрешить\b", first, re.I)
            and re.search(r"\b(?:заранее|предварительно)\b", second, re.I)):
        return _permission_and_prerequisite(first, selected)
    condition = None
    if re.search(r"\bвключить\b", first, re.I) and re.match("где ", second, re.I):
        start = _SETTING
    elif re.match("откуда ", first, re.I) and re.match(r"кто .*если\b", second, re.I):
        start = _SOURCE
        condition = re.split(r"\bесли\b", second, flags=re.I)[1]
    else:
        return selected
    left, right = _terms(first), _terms(condition or second)
    if not left or not right:
        return selected
    terms = {p: _terms(p.text) for p in selected}
    candidates = []
    for p in selected:
        left_hits = len(left & terms[p])
        if not start.search(p.text) or left_hits < min(2, len(left)):
            continue
        for q in selected:
            if (p.title, p.section) != (q.title, q.section):
                continue
            right_hits = len(right & terms[q])
            if condition:
                if not _condition_matches(condition, q.text):
                    continue
            elif not _LOCATION.search(q.text) or right_hits < min(2, len(right)):
                continue
            candidates.append((left_hits + right_hits, [p] if p == q else [p, q]))
    best = max((score for score, _ in candidates), default=0)
    winners = [pair for score, pair in candidates if score == best]
    return winners[0] if len(winners) == 1 else selected


def followup_evidence(question, selected, blocks):
    """Дополняем явный второй вопрос только в пределах той же формы и раздела."""
    parts = _COMPOUND.split(question)
    if len(parts) != 2 or not selected:
        return selected
    # Для расшифровки важна привязка к исходной форме, а не только слово «резерв».
    detail = re.search(r"\bрасшифр\w*\s+(\w{4,})", parts[1], re.I)
    if not detail:
        return _compact_lookup(*parts, selected)
    target = re.compile(rf"\bрасшифр\w*\s+{re.escape(detail[1][:5])}\w*", re.I)
    matches = []
    for block in blocks:
        if not target.search(block.text):
            continue
        form = re.search(r"\bиз формы\s+(.+?)\s+предусмотрен", block.text, re.I)
        if not form:
            continue
        # Допускаем родительный падеж первого слова названия. Остальные слова
        # должны совпасть, чтобы не смешать две разные формы одного документа.
        first, _, rest = form[1].casefold().partition(" ")
        if not rest:
            continue
        name = re.compile(r"\b" + re.escape(first.removesuffix("а")) + r"а? " + re.escape(rest) + r"\b", re.I)
        for p in selected:
            if p != block and (p.title, p.section) == (block.title, block.section) and name.search(p.text):
                matches.append((p, block))
    if len(matches) != 1:
        return selected
    parent, detail_block = matches[0]
    if re.search(r"\b(?:называется|какая|какую)\b", parts[0], re.I):
        return [parent, detail_block]
    return list(dict.fromkeys([*selected, detail_block]))
