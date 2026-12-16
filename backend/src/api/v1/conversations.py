from uuid import UUID

from fastapi import APIRouter
from src.api.dependencies import ConversationServiceDep, DBDep, SearchUserDep, UserDataDep
from src.exceptions import UserNotAuthenticatedHTTPException
from src.schemas.escalations import EscalationSchema
from src.schemas.messages import AnswerFeedback, MessageSchema
from src.schemas.conversations import ConversationSchema, ConversationSummary, HistorySearch, HistoryResults
from src.exceptions import NoConversationFoundHTTPException, NoConversationFoundException


conversation_router = APIRouter(prefix="/conversations")


@conversation_router.post("")
async def add_conversation(
    conversation_service: ConversationServiceDep, user: SearchUserDep,
) -> ConversationSchema:
    return await conversation_service.create_conversation(user)


@conversation_router.get("")
async def list_my_conversations(
    conversation_service: ConversationServiceDep, user: SearchUserDep,
) -> list[ConversationSummary]:
    if user is None:
        raise UserNotAuthenticatedHTTPException
    return await conversation_service.list_conversations(user)


@conversation_router.delete("/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: UUID, conversation_service: ConversationServiceDep, user: SearchUserDep,
) -> None:
    try:
        await conversation_service.delete_conversation(conversation_id, user)
    except NoConversationFoundException as error:
        raise NoConversationFoundHTTPException from error


@conversation_router.post("/search")
async def search_history(
    data: HistorySearch, conversation_service: ConversationServiceDep, user: SearchUserDep,
) -> HistoryResults:
    return await conversation_service.search_history(data, user)


@conversation_router.put("/{conversation_id}/messages/{message_id}/feedback")
async def rate_answer(
    conversation_id: UUID,
    message_id: UUID,
    data: AnswerFeedback,
    conversation_service: ConversationServiceDep,
    user: SearchUserDep,
) -> AnswerFeedback:
    try:
        await conversation_service.rate_answer(conversation_id, message_id, data.helpful, user)
    except NoConversationFoundException as error:
        raise NoConversationFoundHTTPException from error
    return data


@conversation_router.get("/my-escalations", response_model=list[EscalationSchema])
async def get_my_escalations(user: UserDataDep, db: DBDep):
    return await db.escalations.get_by_user_id(user.id)

@conversation_router.get("/{conversation_id}/messages")
async def get_messages_by_conversation_id(
    conversation_service: ConversationServiceDep, conversation_id: UUID, user: SearchUserDep,
) -> list[MessageSchema]:
    try:
        return await conversation_service.get_messages(conversation_id, user)
    except NoConversationFoundException as error:
        raise NoConversationFoundHTTPException from error
