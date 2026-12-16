import json
from collections import Counter
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.ai.evaluation import __main__ as evaluation
from src.ai.evaluation.dataset import Case, SALES, load_cases, normalize, rank
from src.ai.llm.answer_scope import followup_evidence, resolve_observed_effect
from src.ai.evaluation.metrics import evaluate
from src.ai.evidence import EvidencePassage, collect_evidence, split_evidence_blocks
from src.ai.onec_scope import keep_exception_conditions, operation_scope
from src.ai.evaluation.sales import (
    Archive, REGRESSION_IDS, SMOKE_IDS, sales_cases, sales_documents, select_pages,
)
from src.ai.ingestion.onec.corpus import validate_index
from src.repositories.document_chunk import DocumentChunkRepository


@pytest.fixture(scope="module")
def chapter():
    archive = Archive()
    if not archive.catalog.exists():
        pytest.skip("Архив ИТС хранится локально")
    return sales_documents(archive, select_pages(archive.pages(), "4"))


def test_sales_questions_and_coverage(chapter):
    cases = sales_cases(chapter)
    original = load_cases("dev") + load_cases("holdout")
    assert len(chapter) == 391
    assert len(cases) == 144
    assert len(set(REGRESSION_IDS)) == len(REGRESSION_IDS) == 22
    assert set(REGRESSION_IDS) <= {c.id for c in cases}
    assert [(c.id, c.question) for c in cases[:84]] == [(c.id, c.question) for c in original]
    assert [c.id for c, old in zip(cases[:84], original, strict=True)
            if c.expected != old.expected] == ["dev.not_found.05"]
    assert Counter(c.expected for c in cases) == {"answered": 105, "not_found": 19, "off_topic": 20}
    assert {f for c in cases for f in c.facts if f.startswith("sales.")} == SALES["facts"].keys()
    sections = {label.split()[0] for c in cases if c.facts for label in c.titles[0].split(" → ")}
    assert all(f"4.{n}." in sections for n in range(1, 16))
    assert all(f"4.A.{n}." in sections for n in range(1, 14))


def test_archived_followup_stays_in_the_same_form(chapter):
    case = next(c for c in sales_cases(chapter) if c.id == "holdout.direct.05")
    doc = chapter[case.urls[0]]
    passages = collect_evidence(f"Документ: {doc.title}\n{doc.content}", case.question,
                                paragraph_titles={doc.title})
    selected = [p for p in passages if rank([normalize(p.text)], "group_form")]
    assert len(selected) == 1
    result = followup_evidence(case.question, selected, passages)
    assert len(result) == 2 and rank([normalize(result[1].text)], "group_details")
    other_form = EvidencePassage("Заказ", "", result[1].text)
    noisy = [*selected, other_form, *result[1:]]
    assert followup_evidence(case.question, noisy, noisy) == result


@pytest.mark.parametrize("case_id,chosen,expected", [
    ("dev.direct.14", [28, 27, 22, 21, 30, 15], [27, 28]),
    ("sales.dev.18", [0, 16, 6, 8], [0]),
])
def test_linked_answers_use_only_relevant_archived_paragraphs(chapter, case_id, chosen, expected):
    case = next(c for c in sales_cases(chapter) if c.id == case_id)
    doc = chapter[case.urls[0]]
    paragraphs = [EvidencePassage(doc.title, "", p) for p in doc.content.split("\n\n")]
    blocks = [paragraphs[i] for i in chosen] + [EvidencePassage("Другой раздел", "", "Нерелевантный пример.")]
    result = followup_evidence(case.question, blocks, blocks)
    assert result == [paragraphs[i] for i in expected]


def test_observed_row_split_is_not_a_prohibition_in_another_document(chapter):
    case = next(c for c in sales_cases(chapter) if c.id == "holdout.conversational.01")
    manual = chapter[case.urls[0]]
    correct = EvidencePassage(manual.title, "", manual.content.split("\n\n")[4])
    adjustment = next(doc for doc in chapter.values() if doc.source_url.endswith("/adjustmentbeforeentryofbalances1"))
    restriction = next(p for p in adjustment.content.split("\n\n") if "в нескольких строках" in p)
    other = EvidencePassage(adjustment.title, "", restriction)
    assert resolve_observed_effect(case.question, [other], [correct, other]) == [correct]
    assert resolve_observed_effect(case.question, [other], [other]) == []
    blocked = "Почему в корректировке при переносе нельзя указать товар в нескольких строках?"
    assert resolve_observed_effect(blocked, [other], [correct, other]) == [other]


def test_permission_keeps_setup_and_the_matching_flag(chapter):
    case = next(c for c in sales_cases(chapter) if c.id == "sales.dev.04")
    doc = chapter[case.urls[0]]
    passages = collect_evidence(f"Документ: {doc.title}\n{doc.content}", case.question,
                                paragraph_titles={doc.title})
    paragraphs = doc.content.split("\n\n")
    blocks = split_evidence_blocks(passages, preserve_procedures=True)
    other = EvidencePassage("Другой документ", "", "Указание группы складов в заказе клиента.")
    selected = [p for p in blocks if p.text in paragraphs and not p.text.startswith("[")] + [other]
    result = followup_evidence(case.question, selected, selected)
    assert [p.text for p in result] == [paragraphs[0], paragraphs[5]]
    # Если описание флага отсутствует в этой статье, не подставляем одноимённый из соседней.
    incomplete = [p for p in selected if p.text != paragraphs[5]]
    incomplete.append(EvidencePassage(other.title, "", paragraphs[5]))
    assert followup_evidence(case.question, incomplete, incomplete) == incomplete


def test_return_procedure_and_retail_exception_in_archived_manual(chapter):
    docs = chapter.values()
    procedure = operation_scope("Как в 1С оформить возврат от покупателя?", docs)
    assert procedure.title.endswith("Возврат товаров от клиента")
    assert "с типом операции Возврат товаров от клиента" in procedure.text
    assert "физическое товародвижение" in procedure.text
    assert "на основании документа Реализация товаров и услуг" in procedure.text
    assert "Возвраты товаров от клиентов" in procedure.text
    assert "розничного покупателя" not in procedure.text
    assert split_evidence_blocks([procedure], preserve_procedures=True) == [procedure]
    for question in ("Как оформить возврат от покупателя через РМК?",
                     "Как оформить возврат от розничного покупателя?",
                     "Как оформить возврат товаров от клиента после закрытия смены?",
                     "Как создать заявку на возврат товаров от клиента?"):
        assert operation_scope(question, docs) is None
    retail = next(d for d in docs if d.source_url.endswith("/RetailChecksMethodics/returndoc"))
    excerpt = EvidencePassage(retail.title, "", retail.content.split("\n\n")[1])
    guarded = keep_exception_conditions([excerpt], docs)
    assert "только в случае, если оформить возврат из РМК не получается" in guarded[0].text
    assert guarded[0].text.endswith(excerpt.text)
    assert keep_exception_conditions(guarded, docs) == guarded


def test_wrong_article_does_not_count_or_shift_rank():
    fact = "sales.open_shift"
    case = Case("test", "direct", "Как открыть смену?", (fact,), ("right",), ("РМК",))
    text = "Операции с ККМ – Открыть смену"
    chunks = [SimpleNamespace(document_url=url, content=text, chunk_index=0) for url in ("wrong", "right")]
    passages = [SimpleNamespace(title=t, text=text) for t in ("Другое", "РМК")]
    trace = dict(candidates=chunks, original=SimpleNamespace(vector=chunks),
                 ranked=list(zip(chunks, [0.8, 0.6])), threshold=0.03, confidence=0.8,
                 context=[f"Документ: {p.title}\n{text}" for p in passages],
                 evidence=list(zip(passages, [0.8, 0.6])), model_input=passages, model_selection=passages[1:])
    result = SimpleNamespace(status=SimpleNamespace(value="answered"), answer=text, illustrations=[],
                             sources=[SimpleNamespace(url="wrong")])
    row = evaluate(case, trace, [text], result)
    assert row["issues"] == ["source"]
    for stage in ("candidates", "ranked", "context", "evidence", "model_input"):
        assert row["ranks"][stage][fact] == 2
    assert row["search"]["original"]["vector"]["top_urls"] == ["wrong", "right"]
    result.sources[0].url = "right"
    assert evaluate(case, trace, [text], result)["issues"] == []


def test_sales_index_rejects_foreign_missing_archived_old_and_partial_documents():
    docs = {"url": SimpleNamespace(title="title", checksum="hash", content="one two")}
    first = ("url", "title", "hash", False, 0, "one")
    second = ("url", "title", "hash", False, 1, "two")
    assert validate_index(docs, [first, second]) == {"url": ["one", "two"]}
    for rows in ([], [first], [second], [first, first], [("foreign", *first[1:])],
                 [("url", "title", "old", False, 0, "one two")],
                 [("url", "title", "hash", True, 0, "one two")]):
        with pytest.raises(ValueError):
            validate_index(docs, rows)


@pytest.mark.asyncio
async def test_sales_full_report_without_models(tmp_path, monkeypatch, chapter):
    from src.api import dependencies
    from src.config import settings
    from src.utils.db import DBManager

    chunks = [(url, doc.title, doc.checksum, False, 0, doc.content) for url, doc in chapter.items()]
    db = SimpleNamespace(session=SimpleNamespace(execute=AsyncMock(return_value=chunks)))
    db.document_chunks = DocumentChunkRepository(db.session)
    monkeypatch.setenv("LAVR_DB_NAME", settings.DB_NAME)
    monkeypatch.setattr(DBManager, "__aenter__", AsyncMock(return_value=db))
    monkeypatch.setattr(DBManager, "__aexit__", AsyncMock(return_value=False))
    for name in ("get_embedding_provider", "get_llm_provider", "get_reranker_provider"):
        monkeypatch.setattr(dependencies, name, lambda: SimpleNamespace(MODEL_NAME="test"))

    async def timeout(rag, case, index):
        assert bool(index) == bool(case.facts)
        return evaluate(case, {}, index, None, "TimeoutError") | {"seconds": 0}

    monkeypatch.setattr(evaluation, "run_case", timeout)
    monkeypatch.setattr(evaluation, "prepare_models", AsyncMock())
    report = tmp_path / "sales.jsonl"
    with pytest.raises(ValueError, match="IndexSales"):
        await evaluation.run("sales", report, reindex=True)
    await evaluation.run("sales", report)
    rows = [json.loads(line) for line in report.read_text(encoding="utf-8").splitlines()]
    assert rows[-1] == {"type": "complete", "count": 144}
    assert [r["suite"] for r in rows if r["type"] == "summary"] == [
        "dev", "holdout", "sales.dev", "sales.holdout", "sales"]
    assert rows[-2]["issues"]["technical_error"] == 144
    assert not rows[-2]["checks"]["no_errors"]
    assert db.session.execute.await_count == 2
    smoke_report = tmp_path / "smoke.jsonl"
    await evaluation.run("smoke", smoke_report)
    rows = [json.loads(line) for line in smoke_report.read_text(encoding="utf-8").splitlines()]
    assert rows[-1] == {"type": "complete", "count": 16}
    assert tuple(r["id"] for r in rows if r["type"] == "case") == SMOKE_IDS
    assert all(name.startswith("dev.") for name in SMOKE_IDS)
