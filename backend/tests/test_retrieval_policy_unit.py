from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.ai.evidence import EvidencePassage, display_section, serialize_evidence
from src.ai.retrieval_policy import SearchHits, corroborated, preserve_labels
from tests.test_decode_budget_unit import provider_class


def test_rewrite_cannot_replace_documented_label_with_another_concept():
    original = "Как посмотреть обасобленное кол-во таваров?"
    rewrite = "Как посмотреть количество забронированных товаров?"
    chunk = SimpleNamespace(content="Необходимо установить флаг «Обособленно».")
    hits = SearchHits([chunk], [], [])
    assert preserve_labels(original, rewrite, hits) == "Как посмотреть Обособленно кол-во таваров?"
    correct = "Как посмотреть обособленное количество товаров?"
    assert preserve_labels(original, correct, hits) == correct
    assert preserve_labels(original, rewrite, SearchHits([], [], [])) == rewrite
    assert preserve_labels("Как посмотреть необособленное количество?", rewrite, hits) == rewrite


def test_weak_candidate_needs_support_in_both_rankings_and_vector_search():
    chunks = [SimpleNamespace(chunk_id=i) for i in range(4)]
    scores = [0.008, 0.007, 0.006, 0.001]
    assert corroborated(chunks[0], chunks, chunks, [scores, scores])
    assert not corroborated(chunks[0], chunks, chunks[::-1], [scores, scores])
    assert not corroborated(chunks[0], chunks, chunks, [scores[::-1], scores])
    assert not corroborated(chunks[0], chunks, chunks, [scores])


@pytest.mark.parametrize("question, text, verdict, answered", [
    ("Как отключить разбиение строк?", "При подборе разных серий происходит разбиение строк.", "INVALID", False),
    ("Как убрать ограничение по складу?", "Снимите флаг «Только склад».", "VALID", True),
    ("Как отключить проверку?", "Отключить проверку нельзя.", "VALID", True),
    ("Когда происходит разбиение строк?", "При подборе разных серий.", None, True),
])
def test_action_check_uses_original_question(question, text, verdict, answered):
    model = object.__new__(provider_class())
    model._selection_size = Mock(return_value=100)
    model._generate_text = Mock(side_effect=['{"sections":[1]}', verdict])
    context = serialize_evidence([EvidencePassage("Подбор", "", text)])
    result = model.generate_extractive(question, context, "Подсказка для поиска")
    assert result.answerable is answered
    assert model._generate_text.call_count == (2 if verdict else 1)
    if verdict:
        prompt, request, _ = model._generate_text.call_args.args
        assert prompt == model.ACTION_PROMPT
        assert question in request and text in request and "Подсказка" not in request


def test_display_section_skips_repeated_headings():
    assert display_section("Продажи → Резервы → Резервы") == "Продажи → Резервы"
