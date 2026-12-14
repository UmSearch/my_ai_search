"""Оглавление ИТС содержит страницы и закладки внутри этих же страниц."""

import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from pydantic import BaseModel, Field

ROOT = "https://its.1c.ru/db/erp25ltsdoc"
VERSION = "2.5 LTS"
SOURCE = "onec_erp25lts"
BOOKMARK = re.compile(re.escape(ROOT) + r"/bookmark/([A-Za-z0-9_-]+)/([^/?#]+)")
NUMBER = re.compile(r"^(\d+(?:\.(?:\d+|[A-ZА-Я]))*)\.\s+")


class Page(BaseModel):
    id: int = Field(gt=0)
    key: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    path: list[str] = Field(min_length=1)

    @property
    def url(self) -> str:
        return f"{ROOT}/bookmark/{self.key}/{self.key}"

    def matches(self, section: str) -> bool:
        for label in self.path:
            number = NUMBER.match(label)
            if number and number[1].casefold() == section.casefold().rstrip("."):
                return True
        return False


def parse_catalog(html: str) -> list[Page]:
    soup = BeautifulSoup(html, "html.parser")
    pages = {}
    for link in soup.select('li[id^="toc_"] > a[href]'):
        match = BOOKMARK.fullmatch(urljoin(ROOT, link["href"]))
        if not match or match[1] != match[2] or match[1].lower() == "index":
            continue
        page_id = int(link.parent["id"].split("_")[1])
        if page_id in pages:
            continue
        path = []
        for item in link.find_parents("li"):
            parent = item.find("a", recursive=False)
            if parent and item.get("id", "").startswith("toc_") and item["id"] != "toc_1_index":
                path.append(" ".join(parent.stripped_strings))
        pages[page_id] = Page(id=page_id, key=match[1], path=path[::-1])

    if not pages:
        raise ValueError("В оглавлении нет страниц ERP 2.5 LTS. Проверьте вход в ИТС.")
    return list(pages.values())


def select_pages(pages: list[Page], section: str | None) -> list[Page]:
    selected = [p for p in pages if section is None or p.matches(section)]
    if not selected:
        raise ValueError(f"Раздел {section} не найден в оглавлении ERP 2.5 LTS.")
    return selected
