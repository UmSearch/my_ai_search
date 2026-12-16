"""Подготовка цитат для выбора по номерам. Бюджет включает вопрос и шаблон чата."""

from src.ai.evidence import EvidencePassage, include_referenced_footnotes

SELECTION_INPUT_LIMIT = 2400
RETRY_RESERVE = 80


def selection_request(blocks: list[EvidencePassage], question: str) -> str:
    excerpts = "\n\n".join(f"Block {i}:\n{block.ranking_text}" for i, block in enumerate(blocks, 1))
    return f"{excerpts}\n\nQuestion: {question}"


def pack_blocks(blocks, question, count_tokens, limit=SELECTION_INPUT_LIMIT - RETRY_RESERVE):
    """Добавляем целые блоки со сносками. После отбора номера всегда непрерывны."""
    selected = []
    seen = set()
    for block in blocks:
        text = " ".join(block.text.split())
        # Короткие подписи могут иметь разный смысл в разных документах.
        key = (block.title if len(text) < 100 else "", block.section, text)
        if key in seen or block in selected:
            continue
        group = include_referenced_footnotes([block], blocks)
        candidate = selected + [part for part in group if part not in selected]
        if count_tokens(selection_request(candidate, question)) > limit:
            if not selected:
                raise RuntimeError("Первый блок с условиями не помещается в контекст модели")
            continue
        selected = candidate
        seen.add(key)
    return selected
