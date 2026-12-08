from fastapi import APIRouter, Depends, Request

from src.api.dependencies import LavrChatServiceDep, check_optional_session, get_current_user_data
from src.core.logging import request_id_context
from src.exceptions import (
    AIServiceUnavailableException,
    AIServiceUnavailableHTTPException,
    ChatRequestConflictException,
    ChatRequestConflictHTTPException,
    NoConversationFoundException,
    NoConversationFoundHTTPException,
    RAGProcessingException,
    RAGProcessingHTTPException,
)
from src.schemas.chat import ChatRequest, ChatResponse


lavr_chat_router = APIRouter(
    prefix="/lavr/chat/messages", dependencies=[Depends(check_optional_session)]
)


@lavr_chat_router.post("")
async def send_lavr_message(
    chat_service: LavrChatServiceDep,
    request: ChatRequest,
    http_request: Request,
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
