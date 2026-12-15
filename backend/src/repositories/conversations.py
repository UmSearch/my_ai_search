from sqlalchemy import delete as sa_delete, select, update
from src.exceptions import NoResultFoundException
from src.repositories.base import BaseRepository
from src.models.conversations import ConversationORM
from src.models.messages import MessageORM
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

    async def get_state(self, conversation_id, *, for_update=False):
        query = select(self.model.support_state).where(self.model.id == conversation_id)
        if for_update:
            query = query.with_for_update()
        state = (await self._execute(query)).scalar_one_or_none()
        if state is None:
            raise NoResultFoundException
        return dict(state)

    async def get_by_owner(self, user_id, limit=50):
        query = (
            select(self.model)
            .where(self.model.support_state.op('->>')('_chat_owner') == str(user_id))
            .order_by(self.model.created_at.desc(), self.model.id)
            .limit(limit)
        )
        return (await self._execute(query)).scalars().all()

    async def get_last_preview(self, conversation_id):
        query = (
            select(MessageORM.content)
            .where(MessageORM.conversation_id == conversation_id)
            .order_by(MessageORM.created_at.desc(), MessageORM.id.desc())
            .limit(1)
        )
        return (await self._execute(query)).scalar_one_or_none()

    async def get_last_message(self, conversation_id):
        """Последнее сообщение диалога: (content, created_at) или None."""
        query = (
            select(MessageORM.content, MessageORM.created_at)
            .where(MessageORM.conversation_id == conversation_id)
            .order_by(MessageORM.created_at.desc(), MessageORM.id.desc())
            .limit(1)
        )
        return (await self._execute(query)).first()

    async def rename_if_default(self, conversation_id, text):
        """Ставит заголовок диалога по первому сообщению, если заголовок ещё дефолтный.

        Благодаря этому имя чата одинаково на всех устройствах пользователя.
        """
        title = " ".join((text or "").split())[:60]
        if not title:
            return
        await self._execute(
            update(self.model)
            .where(
                self.model.id == conversation_id,
                self.model.title == "Новый диалог",
            )
            .values(title=title)
        )

    async def delete_conversation_cascade(self, conversation_id):
        await self._execute(
            sa_delete(MessageORM).where(MessageORM.conversation_id == conversation_id)
        )
        result = await self._execute(
            sa_delete(self.model).where(self.model.id == conversation_id)
        )
        if result.rowcount != 1:
            raise NoResultFoundException

    async def save_state(self, conversation_id, state):
        result = await self._execute(
            update(self.model).where(self.model.id == conversation_id)
            .values(support_state=state)
        )
        if result.rowcount != 1:
            raise NoResultFoundException
