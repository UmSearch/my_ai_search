"""Привязка иллюстраций ИТС к дословным выдержкам из выбранных документов."""

from collections.abc import Iterable
from dataclasses import dataclass, field

from src.ai.onec_assets import IMAGE_MARKER, SOURCE, image_filename
from src.schemas.documents import DocumentImage, DocumentSchema
from src.schemas.rag import AnswerIllustration


def _only_pictures(line: str) -> bool:
    return bool(IMAGE_MARKER.search(line)) and not IMAGE_MARKER.sub("", line).strip()


def evidence_text(text: str) -> str:
    # Отдельный скриншот не является ответом. Значки внутри фраз оставляем
    # на своих местах до окончательного выбора текста.
    return "\n".join(line for line in text.split("\n") if not _only_pictures(line))


@dataclass
class _LineImages:
    by_number: dict[int, DocumentImage]
    following: list[int] = field(default_factory=list)


def _match_lines(lines: set[str], documents: Iterable[DocumentSchema]) -> dict[str, _LineImages | None]:
    matches = {}
    for doc in documents:
        # Нумерация начинается заново в каждой закладке ИТС.
        images = {image.position + 1: image for image in doc.images} if doc.source_type == SOURCE else {}
        anchor = None
        for raw in doc.content.splitlines():
            line = raw.strip()
            if not line:
                continue
            if _only_pictures(line):
                if anchor is not None:
                    anchor.following.extend(int(n) for n in IMAGE_MARKER.findall(line))
                continue
            anchor = None
            if line in lines:
                # У одинаковых фраз в разных местах могут быть разные снимки.
                if line not in matches:
                    anchor = _LineImages(images)
                matches[line] = anchor
    return matches


def illustrate_answer(
    answer: str, documents: list[DocumentSchema],
    *, picture_limit: int | None = None,
) -> tuple[str, list[AnswerIllustration]]:
    if not any(getattr(doc, "source_type", None) == SOURCE for doc in documents):
        return answer, []

    lines = evidence_text(answer).split("\n")
    matches = _match_lines({line.strip() for line in lines}, documents)
    illustrations = []
    seen = set()
    for index, line in enumerate(lines):
        match = matches.get(line.strip())
        # Встроенные значки могут повторяться в разных шагах. В текстовой
        # копии и при ошибке загрузки на их месте остаётся подпись.
        rendered = ""
        start = 0
        for marker in IMAGE_MARKER.finditer(line):
            rendered += line[start:marker.start()]
            image = match.by_number.get(int(marker[1])) if match else None
            caption = " ".join(image.caption.split()) if image else ""
            caption = caption or "[значок]"
            if image and (filename := image_filename(image.local_path)):
                illustrations.append(AnswerIllustration(
                    filename=filename, caption=caption, line_index=index, inline_offset=len(rendered),
                ))
            rendered += caption
            start = marker.end()
        lines[index] = rendered + line[start:]

        if match is None:
            continue
        for number in match.following:
            if picture_limit is not None and len(seen) >= picture_limit:
                break
            image = match.by_number.get(number)
            filename = image_filename(image.local_path) if image else None
            if not filename or filename in seen:
                continue
            seen.add(filename)
            illustrations.append(AnswerIllustration(
                filename=filename, line_index=index,
                caption=image.caption.strip() or f"Иллюстрация {number} из руководства 1С:ERP",
            ))
    return "\n".join(lines), illustrations
