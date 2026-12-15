from sqlalchemy import func, select, Integer
from src.models.conversations import ConversationORM
from src.repositories.base import BaseRepository
from src.repositories.mappers.mappers import EscalationDataMapper
from src.models.escalations import EscalationORM


class EscalationRepository(BaseRepository):
    mapper = EscalationDataMapper
    model = EscalationORM

    async def count_new(self) -> int:
        query = select(func.count()).select_from(self.model).where(self.model.work_status == "new")
        return (await self._execute(query)).scalar_one()

    async def get_page(self, limit=50, offset=0, **filter_by):
        return await super().get_page(
            limit,
            offset,
            order_by=(self.model.created_at.desc(), self.model.id),
            **filter_by
        )

    async def get_by_user_id(self, user_id: int):
        query = (
            select(self.model)
            .join(ConversationORM, ConversationORM.id == self.model.conversation_id)
            .where(ConversationORM.support_state["_chat_owner"].astext.cast(Integer) == user_id)
            .order_by(self.model.created_at.desc())
        )
        rows = (await self._execute(query)).scalars().all()
        return [self.mapper.map_to_domain_entity(row) for row in rows]
