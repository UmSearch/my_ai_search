"""Правила поиска, не зависящие от модели и хранилища."""

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from itertools import zip_longest

from src.schemas.vector_search import VectorSearchResultSchema


@dataclass(frozen=True)
class SearchHits:
    vector: list[VectorSearchResultSchema]
    lexical: list[VectorSearchResultSchema]
    headings: list[VectorSearchResultSchema]
    scoped: list[VectorSearchResultSchema] = field(default_factory=list)


def merge_hits(results: list[SearchHits]) -> list[VectorSearchResultSchema]:
    """Чередуем каналы и обе формулировки, чтобы лимит не вытеснил целую выдачу."""
    ordered = {}
    channels = ("scoped", "headings", "vector", "lexical")
    streams = [getattr(hits, channel) for channel in channels for hits in results]
    for row in zip_longest(*streams):
        for chunk in row:
            if chunk is not None:
                ordered.setdefault(chunk.chunk_id, chunk)
    return list(ordered.values())


def consistent_winner(winner, candidates, scores_by_query, question):
    """Для глубокого попадания требуем первое место дважды и общий термин в тексте."""
    if len(scores_by_query) != 2:
        return False
    index = candidates.index(winner)
    if any(scores[index] <= max(scores[:index] + scores[index+1:], default=0) for scores in scores_by_query):
        return False
    words = _WORD.findall(question.casefold())
    return any(word[:6] in winner.content.casefold() for word in words)


_LABEL = re.compile(r'«([а-яёА-ЯЁ]{7,40})»')
_WORD = re.compile(r'\b[а-яёА-ЯЁ]{7,40}\b')


def _similar(word: str, label: str) -> bool:
    # Не подменяем термины с другой приставкой, например «необособленно».
    word, label = word.casefold().replace("ё", "е"), label.casefold().replace("ё", "е")
    return (word[:2] == label[:2] and abs(len(word) - len(label)) <= 2
            and SequenceMatcher(None, word, label).ratio() >= 0.85)


def preserve_labels(original: str, rewrite: str, hits: SearchHits) -> str:
    """Если подсказка потеряла название элемента, берём его из найденного текста."""
    return restore_labels(original, rewrite, hits.vector[:3])[0]


def restore_labels(original, rewrite, chunks):
    """Вернуть исправленный запрос и фрагменты с подтверждённым названием элемента."""
    labels = {s for chunk in chunks for s in _LABEL.findall(chunk.content)}
    replacements = {}
    for word in _WORD.findall(original):
        matches = [s for s in labels if _similar(word, s)]
        if len(matches) == 1 and not any(_similar(w, matches[0]) for w in _WORD.findall(rewrite)):
            replacements[word] = matches[0]
    if not replacements:
        return rewrite, set()
    # Меняем только распознанное слово. Исходный запрос всегда участвует в поиске.
    corrected = _WORD.sub(lambda m: replacements.get(m[0], m[0]), original)
    return corrected, set(replacements.values())


def protect_labels(original, rewrite, chunks):
    """Проверяем и вторую выдачу до ограничения кандидатов, сохраняя исходные ранги в отчёте."""
    corrected, labels = restore_labels(original, rewrite, chunks)
    if not labels:
        return rewrite, chunks
    preferred = [c for c in chunks if labels.intersection(_LABEL.findall(c.content))]
    ids = {c.chunk_id for c in preferred[:3]}
    return corrected, sorted(chunks, key=lambda c: c.chunk_id not in ids)


def corroborated(winner, candidates, vector, scores_by_query) -> bool:
    """Слабый результат требует поддержки исходного поиска и обеих формулировок."""
    if len(scores_by_query) != 2 or not any(c.chunk_id == winner.chunk_id for c in vector[:3]):
        return False
    index = next(i for i, c in enumerate(candidates) if c.chunk_id == winner.chunk_id)
    return all(index in sorted(range(len(scores)), key=scores.__getitem__, reverse=True)[:3]
               for scores in scores_by_query)
