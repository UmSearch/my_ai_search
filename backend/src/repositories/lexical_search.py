"""Лексический рейтинг 1С. Сначала ищем совпадения в каждом индексе отдельно."""

import re

from sqlalchemy import case, func, literal_column, or_, select, union_all

from src.models.document_chunk import DocumentChunkORM as Chunk
from src.models.documents import DocumentORM as Document


def _word_match(body, lexemes, term: str):
    exact = body.like(f"%{term}%")
    if not re.fullmatch(r"[а-яё]{3,}", term):
        return exact
    query = func.plainto_tsquery(literal_column("'russian'::regconfig"), term)
    return or_(exact, lexemes.bool_op("@@")(query))


def _score(matches):
    return sum(case((predicate, weight), else_=0) for predicate, weight in matches).label("points")


def lexical_hits(terms: list[str], query_text: str, top_k: int):
    """Возвращает лучшие ID и максимальный возможный балл для нормализации."""
    title = Document.search_text
    body = Chunk.search_text
    titles = [(_word_match(title, Document.lexemes, term), 2) for term in terms]
    chunks = [(_word_match(body, Chunk.lexemes, term), 1) for term in terms]
    if len(terms) >= 2:
        phrase = "%" + " ".join(terms) + "%"
        titles.append((title.like(phrase), 6))
        chunks.append((body.like(phrase), 4))
    negatives = re.findall(r"\bне\s+[а-яёa-z][а-яёa-z-]{2,}\b", query_text.lower())
    for phrase in list(dict.fromkeys(negatives))[:5]:
        chunks.append((body.like(f"%{phrase}%"), 4))

    # Условие OR между разными таблицами мешает PostgreSQL отбирать строки по GIN.
    # Баллы заголовка начисляются каждому активному фрагменту его документа.
    title_hits = (
        select(Document.id, _score(titles))
        .where(or_(*(predicate for predicate, _ in titles)))
        .cte("title_hits").prefix_with("MATERIALIZED", dialect="postgresql")
    )
    by_title = (
        select(Chunk.id, Chunk.chunk_index, title_hits.c.points)
        .join(title_hits, title_hits.c.id == Chunk.document_id)
        .where(Chunk.is_active.is_(True))
    )
    by_content = (
        select(Chunk.id, Chunk.chunk_index, _score(chunks))
        .where(Chunk.is_active.is_(True), or_(*(predicate for predicate, _ in chunks)))
    )
    matches = union_all(by_title, by_content).subquery()
    score = func.sum(matches.c.points).label("lexical_score")
    hits = (
        select(matches.c.id, score)
        .group_by(matches.c.id, matches.c.chunk_index)
        .order_by(score.desc(), matches.c.chunk_index, matches.c.id)
        .limit(top_k).subquery()
    )
    return hits, sum(weight for _, weight in titles + chunks)
