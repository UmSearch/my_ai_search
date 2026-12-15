from uuid import UUID

from fastapi import APIRouter
from src.api.dependencies import ConversationServiceDep, DBDep, SearchUserDep, UserDataDep
from src.schemas.escalations import EscalationSchema
from src.schemas.messages import MessageSchema
from src.schemas.conversations import ConversationSchema
from src.exceptions import NoConversationFoundHTTPException, NoConversationFoundException


conversation_router = APIRouter(prefix="/conversations")


@conversation_router.post("")
async def add_conversation(
    conversation_service: ConversationServiceDep, user: SearchUserDep,
) -> ConversationSchema:
    return await conversation_service.create_conversation(user)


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
