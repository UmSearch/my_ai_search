"""Ограничения для дополнительного поискового вопроса, предложенного моделью."""

import re


_QUESTION = re.compile(
    r"^(?:как\w*|где|почему|зачем|когда|куда|откуда|что|чем|чего|кому|кто|сколько|"
    r"можно ли|нужно ли|есть ли|в ч[её]м|в как\w*|при как\w*|из-за чего|"
    r"по какой причине|для чего|с чем|от чего)\b",
    re.IGNORECASE,
)
_TERM = re.compile(r"\b\w+(?:[./-]\w+)*\b")
_QUOTED = re.compile(r'«([^»]+)»|"([^"]+)"|“([^”]+)”')
_NEGATION = re.compile(r"\b(?:не|нет|без|нельзя|невозможно|отсутствует)\b")


def _identifiers(text: str) -> set[str]:
    # В том числе номера с ведущими нулями, версии и коды вида АБ-0012.
    return {term for term in _TERM.findall(text) if any(c.isdigit() for c in term)}


def validated_rewrite(question: str, candidate: str) -> str:
    original = question.strip()
    candidate = candidate.strip()
    if (
        not 6 <= len(candidate) <= 300
        or not _QUESTION.match(candidate)
        or not candidate.endswith("?")
        or candidate.count("?") != 1
        or "\n" in candidate or "\r" in candidate
    ):
        return original

    before = " ".join(original.casefold().split())
    after = " ".join(candidate.casefold().split())
    if before.rstrip("?.! ") == after.rstrip("?.! "):
        return original
    if _identifiers(before) != _identifiers(after):
        return original
    if any((a or b or c) not in after for a, b, c in _QUOTED.findall(before)):
        return original
    if _NEGATION.search(before) and not _NEGATION.search(after):
        return original
    return candidate
