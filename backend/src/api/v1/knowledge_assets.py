import re
from uuid import UUID

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from src.ai.onec_assets import DATA, IMAGE_FILE, IMAGES
from src.api.dependencies import ConversationServiceDep, OptionalUserDep
from src.exceptions import (
    IllustrationNotFoundException,
    IllustrationNotFoundHTTPException,
    IllustrationStorageException,
    IllustrationStorageHTTPException,
)

router = APIRouter(prefix="/knowledge-assets", tags=["Knowledge assets"])
ASSETS = DATA / "knowledge_assets"


def _image_response(filename: str) -> FileResponse:
    directory = DATA / IMAGES
    path = directory / filename
    if path.is_symlink() or not path.is_file() or path.resolve().parent != directory.resolve():
        raise IllustrationNotFoundHTTPException
    return FileResponse(path, headers={
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
        "Cross-Origin-Resource-Policy": "same-origin",
    })


@router.get("/answers/{message_id}/{filename}")
async def get_answer_illustration(
    message_id: UUID, filename: str, user: OptionalUserDep, service: ConversationServiceDep,
):
    if not IMAGE_FILE.fullmatch(filename):
        raise IllustrationNotFoundHTTPException
    try:
        await service.require_illustration_access(message_id, filename, user)
        return await run_in_threadpool(_image_response, filename)
    except IllustrationNotFoundException as error:
        raise IllustrationNotFoundHTTPException from error
    except (IllustrationStorageException, OSError) as error:
        raise IllustrationStorageHTTPException from error


@router.get("/{filename}")
def get_asset(filename: str):
    if not re.fullmatch(r"(?:[a-f0-9]{64}|pirit-2f-manual)\.(?:pdf|png|jpg|jpeg|webp|gif|svg|tif|tiff|jp2)", filename):
        raise HTTPException(404, "Файл не найден")
    path = ASSETS / filename
    if not path.is_file():
        raise HTTPException(404, "Файл не найден")
    return FileResponse(path, headers={"X-Content-Type-Options": "nosniff"})
