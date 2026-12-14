"""Локальный архив. Единица сохранения и возобновления — страница ИТС."""

import hashlib
import re
from html import escape
from pathlib import Path
from tempfile import NamedTemporaryFile

from pydantic import BaseModel, TypeAdapter

from src.ai.ingestion.onec.catalog import Page
from src.ai.ingestion.onec.parser import IMAGE_MARKER, parse_article
from src.schemas.documents import DocumentAddSchema

DATA = Path(__file__).resolve().parents[4] / "data"
DIRECTORY = Path("onec/erp25ltsdoc")
CATALOG = TypeAdapter(list[Page])
IMAGE_FILE = re.compile(r"[a-f0-9]{64}\.(png|jpg|gif|webp|bmp|tif)")


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with tmp:
            tmp.write(data)
        Path(tmp.name).replace(path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


class Snapshot(BaseModel):
    page: Page
    html: str
    files: dict[str, str]
    documents: list[DocumentAddSchema]

    def summary(self) -> str:
        if not self.documents:
            return f"{self.page.path[-1]} — оглавление, статьи загружаются отдельно"
        count = sum(len(doc.images) for doc in self.documents)
        return f"{self.page.path[-1]} — документов {len(self.documents)}, иллюстраций {count}"


class Archive:
    def __init__(self, data: Path = DATA):
        self.data = data
        self.root = data / DIRECTORY
        self.catalog = self.root / "catalog.json"

    def save_catalog(self, pages: list[Page]) -> None:
        _write(self.catalog, CATALOG.dump_json(pages, indent=2))

    def pages(self) -> list[Page]:
        return CATALOG.validate_json(self.catalog.read_bytes())

    def _path(self, page: Page) -> Path:
        return self.root / "pages" / f"{page.id}.json"

    def store_image(self, body: bytes, extension: str) -> str:
        name = f"{hashlib.sha256(body).hexdigest()}.{extension}"
        if not IMAGE_FILE.fullmatch(name):
            raise ValueError("Недопустимый формат иллюстрации")
        relative = DIRECTORY / "images" / name
        target = self.data / relative
        if not target.is_file() or target.read_bytes() != body:
            _write(target, body)
        return relative.as_posix()

    def save(self, page: Page, html: str, files: dict[str, str]) -> Snapshot:
        snapshot = Snapshot(
            page=page, html=html, files=files, documents=parse_article(page, html, files)
        )
        _write(self._path(page), snapshot.model_dump_json(indent=2).encode())
        return snapshot

    def read(self, page: Page) -> Snapshot:
        snapshot = Snapshot.model_validate_json(self._path(page).read_bytes())
        if snapshot.page != page:
            raise ValueError(f"Изменилось оглавление для {page.key}. Повторите загрузку.")
        for relative in set(snapshot.files.values()):
            path = Path(relative)
            if path.parent != DIRECTORY / "images" or not IMAGE_FILE.fullmatch(path.name):
                raise ValueError("Неверный путь к локальному изображению")
            if hashlib.sha256((self.data / path).read_bytes()).hexdigest() != path.stem:
                raise ValueError(f"Файл повреждён: {relative}. Повторите загрузку.")
        return snapshot

    def cached(self, page: Page) -> Snapshot | None:
        try:
            return self.read(page)
        except (FileNotFoundError, ValueError):
            return None

    def preview(self, pages: list[Page]) -> Path:
        # Показываем результат разбора. HTML сайта и скрипты в просмотр не попадают.
        parts = [
            '<!doctype html><meta charset="utf-8"><title>1С:ERP 2.5 LTS</title>',
            '<style>body{max-width:900px;margin:40px auto;font:17px/1.6 system-ui;'
            'white-space:pre-wrap}img{display:block;max-width:100%;margin:16px 0}</style>',
        ]
        for page in pages:
            snapshot = self.read(page)
            parts.append(f"<h2>{escape(snapshot.summary())}</h2>")
            for doc in snapshot.documents:
                parts.append(f'<a href="{escape(doc.source_url)}">{escape(doc.title)}</a>\n')

                def picture(match: re.Match) -> str:
                    image = doc.images[int(match[1]) - 1]
                    filename = Path(image.local_path).name
                    return f'<img src="images/{filename}" alt="{escape(image.caption)}">'

                parts.append(IMAGE_MARKER.sub(picture, escape(doc.content)))
        target = self.root / "preview.html"
        _write(target, "\n".join(parts).encode())
        return target
