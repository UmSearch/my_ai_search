"""Формат ссылок на локальные иллюстрации в документах 1С:ERP."""

import re
from pathlib import Path

SOURCE = "onec_erp25lts"
DATA = Path(__file__).resolve().parents[2] / "data"
DIRECTORY = Path("onec/erp25ltsdoc")
IMAGES = DIRECTORY / "images"
IMAGE_MARKER = re.compile(r"\[Иллюстрация (\d{1,6})\]")
IMAGE_FILE = re.compile(r"[a-f0-9]{64}\.(?:png|jpg|gif|webp|bmp|tif)")


def image_filename(local_path: str | None) -> str | None:
    if not local_path:
        return None
    name = local_path.rsplit("/", 1)[-1]
    if IMAGE_FILE.fullmatch(name) and local_path == (IMAGES / name).as_posix():
        return name
    return None
