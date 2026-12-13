import base64
import binascii
from typing import Annotated

from pydantic import BeforeValidator

MAX_SUPPORT_PHOTOS = 3
MAX_PHOTO_BYTES = 2 * 1024 * 1024


def photo_media_type(content: bytes) -> str:
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"RIFF") and content[8:12] == b"WEBP":
        return "image/webp"
    raise ValueError("Разрешены только изображения JPEG, PNG и WebP")


def decode_photo(value: object) -> bytes:
    if not isinstance(value, str) or len(value) > 4 * ((MAX_PHOTO_BYTES + 2) // 3):
        raise ValueError("Размер фото не должен превышать 2 МБ")
    try:
        content = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error) as error:
        raise ValueError("Не удалось прочитать фото") from error
    if len(content) > MAX_PHOTO_BYTES:
        raise ValueError("Размер фото не должен превышать 2 МБ")
    photo_media_type(content)
    return content


SupportPhoto = Annotated[bytes, BeforeValidator(decode_photo)]
