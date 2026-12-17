from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.ai.evaluation import manual
from src.ai.evaluation.dataset import MANUAL, Case, normalize, rank
from src.ai.ingestion.onec import index
from src.ai.ingestion.onec.catalog import ROOT, VERSION, Page
from src.ai.ingestion.onec.corpus import load_documents, validate_index
from src.ai.ingestion.onec.parser import document_checksum
from src.ai.onec_assets import SOURCE
from src.schemas.documents import DocumentAddSchema


def document(key):
    doc = DocumentAddSchema(
        source_type=SOURCE, source_url=f"{ROOT}/bookmark/Test/{key}", software_version=VERSION,
        title="Одинаковый заголовок", content="one two three", checksum="",
    )
    doc.checksum = document_checksum(doc)
    return doc


def test_repeated_headings_are_stable_without_changing_archive():
    page = Page(id=1, key="Test", path=["1. Тест"])
    source = [document("a"), document("b")]
    archive = Mock()
    archive.read.return_value.documents = source
    docs = load_documents(archive, [page])
    assert docs == load_documents(archive, [page])
    assert [d.title for d in docs.values()] == ["Одинаковый заголовок (1/2)", "Одинаковый заголовок (2/2)"]
    assert all(doc.checksum == document_checksum(doc) for doc in docs.values())
    assert source[0].title == source[1].title
    with pytest.raises(ValueError, match="Повтор"):
        load_documents(archive, [page, page])
    source[1].content = "tampered"
    with pytest.raises(ValueError, match="целостность"):
        load_documents(archive, [page])


def test_incomplete_manual_is_rejected(monkeypatch):
    monkeypatch.setattr(manual, "load_documents", lambda *_: {})
    with pytest.raises(ValueError, match="manual.json"):
        manual.manual_documents(Mock())


@pytest.mark.asyncio
async def test_manual_uses_cuda(monkeypatch):
    docs = {"url": document("a")}
    monkeypatch.setattr(manual, "manual_documents", lambda _: docs)
    run = AsyncMock()
    monkeypatch.setattr(index, "index_documents", run)
    await manual.index_manual()
    run.assert_awaited_once_with(docs, device="cuda", full=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("full, device", [(True, "cuda"), (False, "cpu")])
async def test_index_device_by_scope(monkeypatch, full, device):
    docs = {"url": document("a")}
    monkeypatch.setattr(index, "load_documents", lambda *_: docs)
    run = AsyncMock()
    monkeypatch.setattr(index, "index_documents", run)
    await index.index(Mock(), [], force=False, full=full)
    run.assert_awaited_once_with(docs, device=device, force=False, full=full)


@pytest.mark.asyncio
async def test_full_import_rejects_cpu_fallback(monkeypatch):
    from src.ai.embeddings import qwen
    from src.config import settings

    monkeypatch.setenv("LAVR_DB_NAME", settings.DB_NAME)
    provider = Mock()
    provider.return_value.model.device.type = "cpu"
    monkeypatch.setattr(qwen, "QwenEmbeddingProvider", provider)
    with pytest.raises(RuntimeError, match="Запрошено cuda"):
        await index.index_documents({}, device="cuda", full=True)
    provider.assert_called_once_with(device="cuda")


def rows_for(doc):
    return [(doc.source_url, doc.title, doc.checksum, False, i, text)
            for i, text in enumerate(doc.content.split())]


@pytest.mark.asyncio
async def test_resume_reuses_only_complete_documents(monkeypatch, capsys):
    from src.services.document_import import DocumentImportService

    ready, broken, new = (document(k) for k in ("ready", "broken", "new"))
    docs = {d.source_url: d for d in (ready, broken, new)}
    before = rows_for(ready) + rows_for(broken)[::2]
    after = [row for doc in docs.values() for row in rows_for(doc)]
    db = SimpleNamespace(commit=AsyncMock(), document_chunks=SimpleNamespace(
        active_texts=AsyncMock(side_effect=[before, after])))
    indexer = SimpleNamespace(chunker=SimpleNamespace(split=str.split))
    save = AsyncMock(side_effect=lambda doc, force: 3 if force else 0)
    monkeypatch.setattr(DocumentImportService, "import_document", save)
    await index.import_documents(db, indexer, docs, full=True)
    assert [call.args[0] for call in save.await_args_list] == [broken, new]
    assert all(call.kwargs["force"] for call in save.await_args_list)
    assert "FULL INDEX OK | documents=3 | chunks=9" in capsys.readouterr().out
    with pytest.raises(ValueError):
        validate_index(docs, before)
    with pytest.raises(ValueError):
        index.reusable_urls(docs, rows_for(document("other")), indexer.chunker)


def test_other_chapters_and_month_override(monkeypatch):
    # Проверяем структуру эталона и привязку фактов без локальной выгрузки ИТС.
    paragraphs = {}
    for bookmark, position, *anchors in MANUAL["facts"].values():
        parts = paragraphs.setdefault(f"{ROOT}/bookmark/{bookmark}", {})
        parts[position] = " ".join(anchors)
    docs = {url: SimpleNamespace(title=url, content="\n\n".join(parts.get(i, "") for i in range(max(parts) + 1)))
            for url, parts in paragraphs.items()}
    cases = manual.manual_cases(docs, "chapters")
    assert len({normalize(c.question) for c in cases}) == len(cases) == 26
    assert {f for c in cases for f in c.facts} == {f"manual.chapter_{n:02}" for n in range(1, 24) if n != 4}
    original = Case("dev.not_found.04", "not_found", "Как закрыть месяц в 1С?", ())
    monkeypatch.setattr(manual, "sales_cases", lambda _: [original])
    updated, = manual.manual_cases(docs, "manual")
    assert original.expected == "not_found"
    assert updated.expected == "answered" and updated.question == original.question
    assert all(rank([normalize(docs[updated.urls[0]].content)], f) == 1 for f in updated.facts)
