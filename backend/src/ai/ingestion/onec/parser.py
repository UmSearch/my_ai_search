"""Преобразование одной статьи ИТС в документы. Сеть и хранилище здесь не нужны."""

import hashlib
import json
import re
from urllib.parse import quote, urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from src.ai.ingestion.onec.catalog import ROOT, VERSION, Page
from src.ai.onec_assets import SOURCE
from src.schemas.documents import DocumentAddSchema, DocumentImage

HEADING = re.compile(r"h[1-6]")
BLOCKS = ["p", "table", "li", "pre", "blockquote", "img", "h1", "h2", "h3", "h4", "h5", "h6"]
CONTENT_LINK = re.compile(r"^(?:https://its\.1c\.ru)?/db/erp25ltsdoc/content/\d+/")


def article_body(html: str) -> BeautifulSoup:
    soup = BeautifulSoup(html, "html.parser")
    for node in soup.select("script, style, form, noscript"):
        node.decompose()
    if not soup.h1 or "доступ к данному материалу ограничен" in soup.h1.get_text().casefold():
        raise ValueError("Нет текста статьи. Проверьте доступ к руководству в ИТС.")
    # В некоторых разделах (например, 1.A) оглавление — всё содержимое
    # страницы. Сохраняем его в архиве, но убираем из обычных статей.
    if soup.select_one("div.index") and not _is_contents_page(soup):
        for node in soup.select("div.index"):
            node.decompose()
    return soup


def _is_contents_page(soup: BeautifulSoup) -> bool:
    if soup.find("img"):
        return False
    links = soup.find_all("a", href=CONTENT_LINK)
    if not links or not any(link.get_text(strip=True) for link in links):
        return False
    # Одного заголовка или случайной ссылки среди неразобранного текста мало.
    expected = [text for node in (soup.h1, *links) for text in node.stripped_strings]
    return list(soup.stripped_strings) == expected


def image_url(image: Tag) -> str:
    url = urlsplit(urljoin(ROOT, image.get("src", "")))
    if (
        url.scheme != "https"
        or url.netloc != "its.1c.ru"
        or not url.path.startswith("/db/content/erp25ltsdoc/")
    ):
        raise ValueError("Неизвестный источник иллюстрации. Проверьте статью в ИТС.")
    return url._replace(path=quote(url.path, safe="/%"), fragment="").geturl()


def _text(node: Tag) -> str:
    return " ".join(node.get_text().split())


def _table(table: Tag) -> str:
    # Не смешиваем соседние строки и не теряем границы ячеек.
    lines = []
    for row in table.find_all("tr"):
        if row.find_parent("table") is not table:
            continue
        cells = row.find_all(["td", "th"], recursive=False)
        if cells:
            lines.append(" | ".join(_text(cell) for cell in cells))
    return "\n".join(lines)


def _paragraph(node: Tag) -> str:
    if node.name == "table":
        return _table(node)
    if node.name == "pre":
        return node.get_text().strip()
    text = _text(node)
    if node.name == "li" and node.parent.name == "ol":
        position = int(node.parent.get("start", 1)) + len(node.find_previous_siblings("li"))
        return f"{position}. {text}"
    if node.name == "li":
        return "- " + text
    # В ИТС маркированный список часто состоит из обычных абзацев Word.
    if text.startswith(("■", "□", "•")):
        return "- " + text[1:].strip()
    return text


def document_checksum(document: DocumentAddSchema) -> str:
    values = document.model_dump(include={
        "source_type", "source_url", "title", "content", "software_version", "images",
    })
    encoded = json.dumps(values, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def _document(
    url: str, titles: list[str], lines: list[str], pictures: list[DocumentImage]
) -> DocumentAddSchema:
    values = dict(
        source_type=SOURCE,
        source_url=url,
        title=" → ".join(titles)[:512],
        content="\n\n".join(lines),
        software_version=VERSION,
        images=[image.model_dump() for image in pictures],
    )
    document = DocumentAddSchema(**values, checksum="")
    document.checksum = document_checksum(document)
    return document


def parse_article(page: Page, html: str, files: dict[str, str]) -> list[DocumentAddSchema]:
    soup = article_body(html)
    if soup.select_one("div.index"):
        # article_body оставляет этот блок только у самостоятельного оглавления.
        return []
    image_count = len(soup.find_all("img"))
    for br in soup.find_all("br"):
        br.replace_with(" ")
    for cell_line in soup.select("td p, th p, li p"):
        cell_line.insert_after(" ")

    # Ключ закладки определяет ссылку в ответе. Заголовки без закладки
    # остаются внутри родительского документа, иначе ссылки дублируются.
    documents = []
    titles = [(1, page.path[-1])]
    url = page.url
    lines = []
    pictures = []
    # Выбираем блоки до замены картинок. После replace_with у вложенного
    # img уже нет родителя и его легко ошибочно обработать второй раз.
    blocks = [node for node in soup.find_all(BLOCKS) if not node.find_parent(BLOCKS)]
    for block in blocks:
        if HEADING.fullmatch(block.name):
            anchor = block.find_parent("a", class_="bookmark")
            key = anchor.get("id") if anchor else block.get("id")
            level = int(block.name[1])
            if level == 1:
                continue
            if not key:
                lines.append("#" * level + " " + _text(block))
                continue
            if lines:
                path = page.path[:-1] + [title for _, title in titles]
                documents.append(_document(url, path, lines, pictures))
            lines, pictures = [], []
            titles = [(n, t) for n, t in titles if n < level]
            titles.append((level, _text(block)))
            url = f"{ROOT}/bookmark/{page.key}/{quote(key, safe='')}"
            continue

        images = [block] if block.name == "img" else block.find_all("img")
        for image in images:
            src = image_url(image)
            pictures.append(DocumentImage(
                source_url=src.partition("?")[0],
                local_path=files[src],
                caption=image.get("alt") or image.get("title") or "",
                position=len(pictures),
            ))
            image.replace_with(f" [Иллюстрация {len(pictures)}] ")
        if block.name == "img":
            lines.append(f"[Иллюстрация {len(pictures)}]")
        elif text := _paragraph(block):
            lines.append(text)

    if lines:
        path = page.path[:-1] + [title for _, title in titles]
        documents.append(_document(url, path, lines, pictures))
    if len({doc.source_url for doc in documents}) != len(documents):
        raise ValueError("Повторяющиеся закладки в статье")
    if image_count != sum(len(doc.images) for doc in documents):
        raise ValueError(f"При разборе потеряны иллюстрации из {image_count} исходных")
    if not documents and not _is_contents_page(soup):
        raise ValueError("В статье не найдено ни одного абзаца")
    return documents
