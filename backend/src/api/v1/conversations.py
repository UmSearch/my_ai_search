from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, update
from typing import Literal
from datetime import datetime, timezone
from src.models.conversations import ConversationORM
from src.models.messages import MessageORM
from src.models.enums import Role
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

class HistorySearch(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    conversation_ids: list[UUID] = Field(max_length=500)


@conversation_router.post("/search", response_model=list[UUID])
async def search_history(data: HistorySearch, user: SearchUserDep, db: DBDep):
    query = data.query.strip().lower()
    if not query or not data.conversation_ids:
        return []
    owner = ConversationORM.support_state["_chat_owner"].as_integer()
    access = owner.is_(None) if user is None else or_(owner == user.id, owner.is_(None))
    statement = (
        select(ConversationORM.id)
        .join(MessageORM, MessageORM.conversation_id == ConversationORM.id)
        .where(ConversationORM.id.in_(data.conversation_ids), access,
               func.lower(MessageORM.content).contains(query, autoescape=True))
        .distinct()
    )
    return list((await db.session.scalars(statement)).all())


class AnswerFeedback(BaseModel):
    rating: Literal["up", "down"] | None


@conversation_router.put("/{conversation_id}/messages/{message_id}/feedback")
async def rate_answer(conversation_id: UUID, message_id: UUID, data: AnswerFeedback,
                      user: UserDataDep, db: DBDep):
    # Only the authenticated owner may rate an actual assistant message.
    owned = select(ConversationORM.id).where(
        ConversationORM.id == conversation_id,
        ConversationORM.support_state["_chat_owner"].as_integer() == user.id,
    )
    feedback = {"rating": data.rating, "rated_at": datetime.now(timezone.utc).isoformat()} if data.rating else None
    statement = (
        update(MessageORM)
        .where(MessageORM.id == message_id, MessageORM.conversation_id.in_(owned),
               MessageORM.role == Role.assistant)
        .values(response_meta=MessageORM.response_meta.op("||")({"feedback": feedback}))
        .returning(MessageORM.id)
    )
    if (await db.session.execute(statement)).scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Ответ не найден")
    await db.commit()
    return {"rating": data.rating}
