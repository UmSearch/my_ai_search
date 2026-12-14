import asyncio
import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from src.api.dependencies import check_optional_session, get_current_user_data
from src.schemas.chat import ChatRequest, ChatResponse
from src.exceptions import (
    NoConversationFoundException,
    NoConversationFoundHTTPException,
    ChatRequestConflictException,
    ChatRequestConflictHTTPException,
    AIServiceUnavailableException,
    AIServiceUnavailableHTTPException,
    RAGProcessingException,
    RAGProcessingHTTPException,
)
from src.api.dependencies import ChatServiceDep
from src.core.logging import request_id_context
chat_router = APIRouter(
    prefix="/chat/messages", dependencies=[Depends(check_optional_session)]
)


@chat_router.post("")
async def send_message(
    chat_service: ChatServiceDep, request: ChatRequest, http_request: Request
) -> ChatResponse:
    context_token = request_id_context.set(str(request.request_id))
    try:
        token = http_request.cookies.get("access_token")
        user = await get_current_user_data(chat_service.db, token) if token else None
        return await chat_service.send_message(request, user=user)
    except NoConversationFoundException:
        raise NoConversationFoundHTTPException
    except RAGProcessingException:
        raise RAGProcessingHTTPException
    except ChatRequestConflictException as error:
        raise ChatRequestConflictHTTPException from error
    except AIServiceUnavailableException as error:
        raise AIServiceUnavailableHTTPException from error
    finally:
        request_id_context.reset(context_token)


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _stream_chunks(text: str):
    """Делим проверенный ответ на ~60 кусков — плавный вывод без задержек для клиента."""
    if not text:
        return
    size = max(4, len(text) // 60)
    for start in range(0, len(text), size):
        yield text[start:start + size]


def _error_code(error: Exception) -> str:
    if isinstance(error, NoConversationFoundException):
        return "CONVERSATION_NOT_FOUND"
    if isinstance(error, ChatRequestConflictException):
        return "CONFLICT"
    if isinstance(error, AIServiceUnavailableException):
        return "AI_SERVICE_UNAVAILABLE"
    if isinstance(error, RAGProcessingException):
        return "RAG_PROCESSING_ERROR"
    return "INTERNAL_ERROR"


@chat_router.post("/stream")
async def send_message_stream(
    chat_service: ChatServiceDep, request: ChatRequest, http_request: Request
) -> StreamingResponse:
    """SSE-версия /chat/messages: фазы пайплайна, затем поблочный вывод готового ответа.

    Ответ отдаётся только после верификации модели — пользователь никогда не видит
    отозванный черновик. При разрыве соединения обработка завершается и сохраняется,
    поэтому повторный запрос с тем же request_id вернёт тот же ответ (идемпотентность).
    """
    queue: asyncio.Queue = asyncio.Queue()

    def notify(phase: str) -> None:
        queue.put_nowait(("phase", {"text": phase}))

    async def process() -> None:
        context_token = request_id_context.set(str(request.request_id))
        try:
            token = http_request.cookies.get("access_token")
            user = await get_current_user_data(chat_service.db, token) if token else None
            reply = await chat_service.send_message(request, user=user, progress=notify)
            text = reply.answer or reply.message or ""
            for chunk in _stream_chunks(text):
                await queue.put(("delta", {"text": chunk}))
                await asyncio.sleep(0.02)
            await queue.put(("done", reply.model_dump(mode="json")))
        except Exception as error:  # noqa: BLE001 — клиент откатится на обычный endpoint
            await queue.put(("error", {"code": _error_code(error), "message": str(error)}))
        finally:
            request_id_context.reset(context_token)
            await queue.put(("end", {}))

    # Не отменяем задачу при обрыве соединения: ответ всё равно сохраняется в историю.
    asyncio.create_task(process())

    async def stream():
        while True:
            try:
                kind, payload = await asyncio.wait_for(queue.get(), timeout=15)
            except asyncio.TimeoutError:
                yield ": keep-alive\n\n"
                continue
            if kind == "end":
                break
            yield _sse(kind, payload)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )