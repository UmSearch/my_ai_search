from fastapi import APIRouter
from src.api.dependencies import ChatServiceDep, SearchUserDep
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
from src.core.logging import request_id_context

chat_router = APIRouter(prefix="/chat/messages")


@chat_router.post("")
async def send_message(
    user: SearchUserDep, chat_service: ChatServiceDep, request: ChatRequest
) -> ChatResponse:
    context_token = request_id_context.set(str(request.request_id))
    try:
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
