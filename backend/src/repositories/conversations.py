from sqlalchemy import delete, func, select, true, update
from src.models.enums import Role
from src.models.escalations import EscalationORM
from src.models.message_sources import MessageSourceORM
from src.models.messages import MessageORM
from src.exceptions import NoResultFoundException
from src.repositories.base import BaseRepository
from src.models.conversations import ConversationORM
from src.repositories.mappers.mappers import ConversationDataMapper


class ConversationsRepository(BaseRepository):
    mapper = ConversationDataMapper
    model = ConversationORM

    async def get_page(self, limit=50, offset=0, **filter_by):
        return await super().get_page(
            limit,
            offset,
            order_by=(self.model.created_at.desc(), self.model.id),
            **filter_by
        )

    async def get_by_owner(self, user_id):
        # One indexed lookup per conversation, including histories older than 50 chats.
        last = (
            select(
                MessageORM.id.label("last_message_id"),
                MessageORM.created_at,
                func.left(MessageORM.content, 100).label("preview"),
            )
            .where(MessageORM.conversation_id == self.model.id)
            .order_by(MessageORM.created_at.desc(), MessageORM.id.desc())
            .limit(1)
            .lateral()
        )
        # Older chats had a title only in localStorage.
        first_question = (
            select(func.left(MessageORM.content, 60))
            .where(MessageORM.conversation_id == self.model.id, MessageORM.role == Role.user)
            .order_by(MessageORM.created_at, MessageORM.id)
            .limit(1)
            .scalar_subquery()
        )
        title = func.coalesce(
            func.nullif(self.model.title, "Новый диалог"), first_question, self.model.title
        )
        updated = func.coalesce(last.c.created_at, self.model.created_at)
        query = (
            select(
                self.model.id, self.model.created_at, title.label("title"),
                updated.label("updated_at"), last.c.preview, last.c.last_message_id,
            )
            .select_from(self.model)
            .outerjoin(last, true())
            .where(
                self.model.support_state["_chat_owner"].as_integer() == user_id,
                self.model.support_state["_chat_deleted"].as_boolean().is_not(True),
            )
            .order_by(updated.desc(), self.model.id)
        )
        return (await self._execute(query)).mappings().all()

    async def rename_if_default(self, conversation_id, message):
        title = " ".join(message.split())[:60]
        if title:
            await self._execute(
                update(self.model)
                .where(self.model.id == conversation_id, self.model.title == "Новый диалог")
                .values(title=title)
            )

    async def remove_from_history(self, conversation_id, state):
        ticket = select(EscalationORM.id).where(EscalationORM.conversation_id == conversation_id)
        if (await self._execute(select(ticket.exists()))).scalar_one():
            # Keep the transcript and the owner link for the IT queue and My tickets.
            await self.save_state(conversation_id, {**state, "_chat_deleted": True})
            return
        messages = MessageORM.conversation_id == conversation_id
        await self._execute(
            delete(MessageSourceORM).where(
                MessageSourceORM.message_id.in_(select(MessageORM.id).where(messages))
            )
        )
        await self._execute(delete(MessageORM).where(messages))
        await self._execute(delete(self.model).where(self.model.id == conversation_id))

    async def get_state(self, conversation_id, *, for_update=False):
        query = select(self.model.support_state).where(self.model.id == conversation_id)
        if for_update:
            query = query.with_for_update()
        state = (await self._execute(query)).scalar_one_or_none()
        if state is None:
            raise NoResultFoundException
        return dict(state)

    async def save_state(self, conversation_id, state):
        result = await self._execute(
            update(self.model).where(self.model.id == conversation_id)
            .values(support_state=state)
        )
        if result.rowcount != 1:
            raise NoResultFoundException
