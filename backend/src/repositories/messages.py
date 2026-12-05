from uuid import UUID
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from src.models.messages import MessageORM
from src.repositories.base import BaseRepository
from src.repositories.mappers.mappers import MessageDataMapper

from sqlalchemy import String, cast, desc, func, select, update 
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from src.models.conversations import ConversationORM
from src.models.enums import Role 


class MessageRepository(BaseRepository):
    mapper = MessageDataMapper
    model = MessageORM

    async def get_messages_by_conversation_id(self, conversation_id: UUID):
        query = (
            (select(self.model))
            .filter_by(conversation_id=conversation_id)
            .order_by(self.model.created_at)
        )
        result = await self.session.execute(query)
        objects = result.scalars().all()
        return [self.mapper.map_to_domain_entity(obj) for obj in objects]

    async def get_page_by_conversation_id(self, conversation_id, limit=50, offset=0):
        from sqlalchemy import func

        condition = self.model.conversation_id == conversation_id
        total = (
            await self._execute(
                select(func.count()).select_from(self.model).where(condition)
            )
        ).scalar_one()
        rows = (
            (
                await self._execute(
                    select(self.model)
                    .where(condition)
                    .order_by(self.model.created_at, self.model.id)
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )
        return {
            "items": [self.mapper.map_to_domain_entity(row) for row in rows],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    async def get_unanswered(self, limit=50, offset=0):
        from sqlalchemy import func
        from sqlalchemy.orm import aliased

        previous = aliased(self.model)
        prior_question = (
            select(previous.content)
            .where(
                previous.conversation_id == self.model.conversation_id,
                previous.role == "user",
                previous.created_at <= self.model.created_at,
            )
            .order_by(previous.created_at.desc(), previous.id.desc())
            .limit(1)
            .correlate(self.model)
            .scalar_subquery()
        )
        condition = (self.model.role == "assistant") & (
            self.model.response_meta["status"].astext == "not_found"
        )
        total = (
            await self._execute(
                select(func.count()).select_from(self.model).where(condition)
            )
        ).scalar_one()
        query = (
            select(
                self.model.id,
                self.model.conversation_id,
                self.model.created_at,
                func.coalesce(
                    self.model.response_meta["question"].astext,
                    prior_question,
                    "Вопрос в истории диалога",
                ).label("question"),
                self.model.content.label("answer"),
            )
            .where(condition)
            .order_by(self.model.created_at.desc(), self.model.id)
            .limit(limit)
            .offset(offset)
        )
        rows = (await self._execute(query)).mappings().all()
        return {
            "items": [dict(row) for row in rows],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    def _open_clusters_base(self):
        raw_q = func.coalesce(self.model.response_meta["question"].astext, "Вопрос в диалоге")
        norm_q = func.lower(func.trim(raw_q))
                
        conditions = (
            self.model.role == Role.assistant,
            self.model.response_meta["status"].astext == "not_found",
            self.model.response_meta["resolved_document_id"].astext.is_(None)
        )

        return raw_q, norm_q, conditions

    async def _count_open_clusters(self) -> int:
        _, norm_q, conditions = self._open_clusters_base()
        
        subq = select(norm_q).join(
            ConversationORM, 
            ConversationORM.id == self.model.conversation_id
        ).where(*conditions).group_by(norm_q).subquery()

        return (await self._execute(select(func.count()).select_from(subq))).scalar_one()

    async def get_unanswered_clusters(self, limit: int = 25, offset: int = 0):
        raw_q, norm_q, conditions = self._open_clusters_base()

        user_expr = func.coalesce(
            ConversationORM.support_state["_chat_owner"].astext,
            cast(ConversationORM.id, String),
        )
    
        total = await self._count_open_clusters()

        query = select(
            norm_q.label("cluster_key"),
            func.max(raw_q).label("question"),
            func.count(func.distinct(user_expr)).label("unique_users_count"),
            func.count(self.model.id).label("total_attempts"),
            func.max(self.model.created_at).label("last_asked_at"),
            cast(func.max(cast(self.model.conversation_id, String)), PGUUID(as_uuid=True)).label("sample_conversation_id")
        ).join(ConversationORM, ConversationORM.id == self.model.conversation_id).where(*conditions).group_by(norm_q).order_by(desc("unique_users_count"), desc("last_asked_at")).limit(limit).offset(offset)

        rows = (await self._execute(query)).mappings().all()

        return {"items": [dict(row) for row in rows], "total": total, "limit": limit, "offset": offset}


    async def get_analytics_overview(self, days: int = 30):
        since = datetime.now(timezone.utc) - timedelta(days=days)

        query = select(
           func.count(self.model.id).filter(self.model.response_meta["status"].astext == "answered").label("answered_count"),
           func.count(self.model.id).filter(self.model.response_meta["status"].astext == "not_found").label("unanswered_count") 
        ).where(self.model.role == Role.assistant, self.model.created_at >= since)

        rows = (await self._execute(query)).mappings().one()

        total_questions = rows["answered_count"] + rows["unanswered_count"]
        answer_rate = round((rows["answered_count"] / total_questions) * 100, 1) if total_questions > 0 else 0.0
        open_clusters_count = await self._count_open_clusters()

        return {"total_questions": total_questions,
                "answered_count": rows["answered_count"],
                "unanswered_count": rows["unanswered_count"],
                "answer_rate": answer_rate,
                "open_clusters_count": open_clusters_count }

    async def mark_cluster_resolved(self, cluster_key: str, document_id: UUID):
        
        try:
            message_ids = [
                UUID(part.strip())
                for part in cluster_key.split(",")
                if part.strip()
            ]
        except ValueError:
            message_ids = []

        if len(message_ids) != 0:
            stmt = update(self.model).where(
                self.model.role == Role.assistant, 
                self.model.response_meta["status"].astext == "not_found",
                self.model.id.in_(message_ids)
            )
        else:
            stmt = update(self.model).where(
                self.model.role == Role.assistant, 
                self.model.response_meta["status"].astext == "not_found",
                func.lower(func.trim(self.model.response_meta["question"].astext)) == cluster_key.strip().lower()
            )
        
        stmt = stmt.values(
            response_meta = self.model.response_meta.op("||")(
                {"resolved_document_id": str(document_id)}
            )
        )

        await self._execute(stmt)

    async def get_raw_unanswered(self) -> list[dict]:
        raw_q, _, conditions = self._open_clusters_base()
        user_expr = func.coalesce(
            ConversationORM.support_state["_chat_owner"].astext,
            cast(ConversationORM.id, String)
        )

        query = (
            select(
                self.model.id.label("id"),
                raw_q.label("question"),
                user_expr.label("user_key"),
                self.model.created_at.label("created_at"),
                self.model.conversation_id.label("conversation_id"),
            )
            .join(ConversationORM, ConversationORM.id == self.model.conversation_id)
            .where(*conditions)
            .order_by(self.model.created_at.desc())
        )

        rows = (await self._execute(query)).mappings().all()
        return [dict(row) for row in rows]



