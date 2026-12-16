import json
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).parent
REFERENCE = json.loads((ROOT / "selection.json").read_text(encoding="utf-8"))
SALES = json.loads((ROOT / "sales.json").read_text(encoding="utf-8"))
MANUAL = json.loads((ROOT / "manual.json").read_text(encoding="utf-8"))
GROUPS = ("direct", "conversational", "typo", "not_found", "off_topic")


def normalize(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold().replace("ё", "е")))


@dataclass(frozen=True)
class Case:
    id: str
    group: str
    question: str
    facts: tuple[str, ...]
    urls: tuple[str, ...] = (REFERENCE["url"],)
    titles: tuple[str, ...] = ()
    supporting: tuple[tuple[str, str], ...] = ()

    @property
    def expected(self) -> str:
        return "answered" if self.facts else self.group


def load_cases(suite: str) -> list[Case]:
    groups = json.loads((ROOT / f"{suite}.json").read_text(encoding="utf-8"))
    if set(groups) != set(GROUPS):
        raise ValueError(f"Некорректные группы в {suite}")
    cases = []
    for group in GROUPS:
        for i, (question, *facts) in enumerate(groups[group], start=1):
            case = Case(f"{suite}.{group}.{i:02}", group, question, tuple(facts))
            if bool(facts) != (group in GROUPS[:3]) or set(facts) - REFERENCE["facts"].keys():
                raise ValueError(f"Некорректный эталон {case.id}")
            cases.append(case)
    if len({normalize(c.question) for c in cases}) != len(cases):
        raise ValueError(f"Повтор вопроса в {suite}")
    return cases


def validate_document(doc) -> None:
    if doc.source_url != REFERENCE["url"] or doc.checksum != REFERENCE["checksum"]:
        raise ValueError("Версия раздела 4.11 отличается от эталона. Сначала сверьте текст.")
    paragraphs = [normalize(p) for p in doc.content.split("\n\n")]
    for name, (index, *anchors) in REFERENCE["facts"].items():
        validate_paragraph(paragraphs, name, index, anchors)


def validate_paragraph(paragraphs, name, index, anchors):
    required = [normalize(a) for a in anchors]
    matches = [i for i, p in enumerate(paragraphs) if all(a in p for a in required)]
    if not required or not all(required) or matches != [index]:
        raise ValueError(f"Проверьте эталон {name}, найден в абзацах {matches}")


def rank(texts: list[str], fact: str) -> int | None:
    """Ранг первого фрагмента, содержащего все обязательные части одного факта."""
    if fact.startswith("sales."):
        entry = SALES["facts"][fact]
        variants = [entry["anchors"], *(alt["anchors"] for alt in entry.get("alternatives", ()))]
    elif fact.startswith("manual."):
        variants = [MANUAL["facts"][fact][2:]]
    else:
        variants = [REFERENCE["facts"][fact][1:]]
    required = [[normalize(a) for a in anchors] for anchors in variants]
    for i, text in enumerate(texts, start=1):
        if any(all(a in text for a in group) for group in required):
            return i
    return None
