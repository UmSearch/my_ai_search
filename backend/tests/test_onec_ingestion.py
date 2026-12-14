"""Синтетические страницы. Доступ к ИТС и модели не нужны."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.ai.ingestion.onec.archive import Archive
from src.ai.ingestion.onec.catalog import ROOT, Page, parse_catalog, select_pages
from src.ai.ingestion.onec.parser import article_body, parse_article
from src.exceptions import DocumentIndexingException
from src.services.document_import import DocumentImportService


PAGE = Page(id=321, key="SelectionForm", path=["4. Продажи", "4.11. Подбор"])
IMAGE = "https://its.1c.ru/db/content/erp25ltsdoc/src/_img/sample.png"
HTML = f"""
<a class="bookmark" id="selectionform"><h1>Подбор</h1></a>
<p>Откройте <span>форму</span>.</p>
<p class="Picture"><img src="{IMAGE}" alt="Форма"></p>
<h2>Пример без отдельной ссылки</h2>
<p class="Bullet1">■ Выберите склад</p>
<a class="bookmark" id="details"><h2>Подробности</h2></a>
<table><tr><td>Склад</td><td>Остаток</td></tr><tr><td>Юг</td><td>10</td></tr></table>
"""


def test_catalog_groups_bookmarks_and_matches_exact_sections():
    pages = parse_catalog(f"""
    <ul><li id="toc_33_sale"><a href="{ROOT}/bookmark/Sale/Sale">4. Продажи</a>
      <ul><li id="toc_321_selectionform">
        <a href="{PAGE.url}">4.11. Подбор</a>
        <ul><li id="toc_321_details"><a href="{ROOT}/bookmark/SelectionForm/Details">Вид</a></li></ul>
      </li></ul>
    </li></ul>
    """)
    assert len(select_pages(pages, "4")) == 2
    assert select_pages(pages, "4.11") == [PAGE]
    with pytest.raises(ValueError):
        select_pages(pages, "4.1")


def test_offline_archive_keeps_illustrations_and_bookmarks(tmp_path):
    archive = Archive(tmp_path)
    path = archive.store_image(b"sample", "png")
    snapshot = archive.save(PAGE, HTML, {IMAGE: path})
    first, second = snapshot.documents
    assert first.source_url == PAGE.url
    assert first.content == (
        "Откройте форму.\n\n[Иллюстрация 1]\n\n## Пример без отдельной ссылки\n\n- Выберите склад"
    )
    assert first.images[0].local_path == path
    assert second.title == "4. Продажи → 4.11. Подбор → Подробности"
    assert second.source_url == f"{ROOT}/bookmark/SelectionForm/details"
    assert second.content == "Склад | Остаток\nЮг | 10"
    assert not second.images
    assert archive.read(PAGE) == snapshot
    assert archive.preview([PAGE]).read_text(encoding="utf-8").count("<img ") == 1
    (tmp_path / path).write_bytes(b"corrupt")
    assert archive.cached(PAGE) is None


def test_rejected_page_does_not_replace_good_snapshot(tmp_path):
    archive = Archive(tmp_path)
    snapshot = archive.save(PAGE, "<h1>Подбор</h1><p>Описание</p>", {})
    with pytest.raises(ValueError):
        archive.save(PAGE, "<h1>Доступ к данному материалу ограничен</h1>", {})
    assert archive.read(PAGE) == snapshot


def test_contents_page_survives_download_and_offline_parsing(tmp_path):
    archive = Archive(tmp_path)
    html = """
    <a class="bookmark" id="selectionform"><h1>Подбор</h1></a>
    <div class="index">
        <a href="/db/erp25ltsdoc/content/9/hdoc">Первый раздел</a><br>
        <a href="/db/erp25ltsdoc/content/10/hdoc">Второй раздел</a><br>
    </div>
    """
    # Браузер очищает HTML до передачи в архив.
    snapshot = archive.save(PAGE, str(article_body(html)), {})
    assert snapshot.documents == []
    assert archive.cached(PAGE) == snapshot
    assert "Второй раздел" in snapshot.html
    assert parse_article(PAGE, snapshot.html, {}) == []
    doc, = parse_article(PAGE, html + "<p>Основной текст.</p>", {})
    assert doc.content == "Основной текст."
    with pytest.raises(ValueError, match="ни одного абзаца"):
        parse_article(PAGE, "<h1>Подбор</h1><div class='index'></div>", {})


def test_image_retries_connection_reset_without_printing_headers(capsys, monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    from src.ai.ingestion.onec.browser import ManualReader

    monkeypatch.setattr("src.ai.ingestion.onec.browser.sleep", lambda _: None)
    tab = Mock()
    tab.is_closed.return_value = False
    response = Mock(status=200, headers={"content-type": "image/png"})
    response.body.return_value = b"\x89PNG\r\n\x1a\n"
    tab.request.get.side_effect = [
        playwright.Error("read ECONNRESET\nCall log:\nCookie: test-only"),
        response,
    ]
    assert ManualReader(tab).image(IMAGE) == (response.body.return_value, "png")
    response.dispose.assert_called_once()
    log = capsys.readouterr().out
    assert "ECONNRESET" in log
    assert "Cookie" not in log and "test-only" not in log


def test_article_retries_navigation_without_requiring_previous_frame():
    playwright = pytest.importorskip("playwright.sync_api")
    from src.ai.ingestion.onec.browser import ManualReader

    tab = Mock(url=ROOT)
    tab.is_closed.return_value = False
    tab.goto.side_effect = [playwright.TimeoutError("timeout"), Mock(status=200)]
    tab.locator.return_value.count.return_value = 0
    frame = tab.frame_locator.return_value
    body = Mock()
    body.count.return_value = 1
    body.evaluate.return_value = {"html": HTML, "base_uri": PAGE.url}
    frame.locator.side_effect = lambda selector: body if selector == "body" else tab.locator()
    assert "Откройте" in ManualReader(tab).article(PAGE)
    assert tab.goto.call_count == 2


@pytest.mark.asyncio
async def test_import_skips_unchanged_and_rolls_back_index_failure():
    document, = parse_article(PAGE, "<h1>Подбор</h1><p>Описание</p>", {})
    existing = SimpleNamespace(id=1, is_archived=False, **document.model_dump())
    db = AsyncMock()
    db.documents.get_one_or_none.return_value = existing
    indexer = AsyncMock()
    service = DocumentImportService(db, indexer)
    assert await service.import_document(document) == 0
    indexer.index_document.assert_not_awaited()

    indexer.index_document.side_effect = RuntimeError("model unavailable")
    with pytest.raises(DocumentIndexingException):
        await service.import_document(document, force=True)
    db.rollback.assert_awaited_once()
    assert db.commit.await_count == 1
