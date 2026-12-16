from uuid import UUID

from src.services.base import BaseService
from src.schemas.conversations import ConversationAddSchema
from src.schemas.messages import MessageSchema
from src.exceptions import (
    DatabaseException,
    IllustrationNotFoundException,
    IllustrationStorageException,
    NoResultFoundException,
    NoConversationFoundException,
)
from src.models.enums import UserRole
from src.schemas.users import UserDepSchema


class ConversationService(BaseService):
    async def create_conversation(self, user=None):
        data = ConversationAddSchema()
        result = await self.db.conversations.add(data)
        if user is not None:
            await self.db.conversations.save_state(result.id, {"_chat_owner": user.id})
        await self.db.commit()
        return result

    async def accessible_state(self, conversation_id, user=None, *, for_update=False):
        try:
            state = await self.db.conversations.get_state(
                conversation_id, for_update=for_update
            )
        except NoResultFoundException as error:
            raise NoConversationFoundException from error
        owner = state.get("_chat_owner")
        if state.get("_chat_deleted") or (owner is not None and (user is None or user.id != owner)):
            raise NoConversationFoundException
        return state

    async def get_messages(self, conversation_id: UUID, user=None) -> list[MessageSchema]:
        await self.accessible_state(conversation_id, user)
        return await self.db.messages.get_messages_by_conversation_id(conversation_id)

    async def list_conversations(self, user):
        return await self.db.conversations.get_by_owner(user.id)

    async def delete_conversation(self, conversation_id, user):
        state = await self.accessible_state(conversation_id, user, for_update=True)
        if state.get("_chat_owner") != (user.id if user else None):
            raise NoConversationFoundException
        await self.db.conversations.remove_from_history(conversation_id, state)
        await self.db.commit()

    async def search_history(self, search, user):
        return await self.db.messages.search_history(search, user.id if user else None)

    async def rate_answer(self, conversation_id, message_id, helpful, user):
        state = await self.accessible_state(conversation_id, user, for_update=True)
        if state.get("_chat_owner") != (user.id if user else None):
            raise NoConversationFoundException
        if not await self.db.messages.set_feedback(conversation_id, message_id, helpful):
            raise NoConversationFoundException
        await self.db.commit()

    async def require_illustration_access(
        self, message_id: UUID, filename: str, user: UserDepSchema | None,
    ) -> None:
        try:
            context = await self.db.messages.get_illustration_context(message_id, filename)
        except DatabaseException as error:
            raise IllustrationStorageException from error
        if context is None:
            raise IllustrationNotFoundException
        owner, has_ticket, deleted = context
        if user and user.role is UserRole.it:
            allowed = has_ticket
        elif user and user.role is UserRole.admin:
            allowed = True
        else:
            allowed = not deleted and (owner is None or (user is not None and user.id == owner))
        if not allowed:
            raise IllustrationNotFoundException
