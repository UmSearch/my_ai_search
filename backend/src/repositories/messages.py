from uuid import UUID
from datetime import datetime, timedelta, timezone

from sqlalchemy import String, case, cast, desc, func, select, text, update
from sqlalchemy.orm import aliased

from src.models.messages import MessageORM
from src.repositories.base import BaseRepository
from src.repositories.mappers.mappers import MessageDataMapper

from sqlalchemy.dialects.postgresql import UUID as PGUUID
from src.models.conversations import ConversationORM
from src.models.escalations import EscalationORM
from src.models.enums import Role 


class MessageRepository(BaseRepository):
    mapper = MessageDataMapper
    model = MessageORM

    async def search_history(self, search, user_id):
        owner = ConversationORM.support_state["_chat_owner"].as_integer()
        if user_id is None:
            # A guest can only search unowned conversations whose UUIDs they know.
            scope = owner.is_(None) & ConversationORM.id.in_(search.guest_ids)
        else:
            scope = owner == user_id

        content = self.model.content
        position = func.strpos(func.lower(content), func.lower(search.query))
        start = func.greatest(1, position - 32)
        length = len(search.query) + 96
        excerpt = func.concat(
            case((start > 1, "…"), else_=""),
            func.substr(content, start, length),
            case((func.length(content) >= start + length, "…"), else_=""),
        )
        query = (
            select(
                self.model.conversation_id,
                self.model.id.label("message_id"),
                self.model.role,
                self.model.created_at,
                excerpt.label("excerpt"),
            )
            .join(ConversationORM, ConversationORM.id == self.model.conversation_id)
            .where(
                scope, position > 0,
                ConversationORM.support_state["_chat_deleted"].as_boolean().is_not(True),
            )
            .order_by(self.model.created_at.desc(), self.model.id)
            .offset(search.offset)
            .limit(search.limit + 1)
        )
        rows = (await self._execute(query)).mappings().all()
        return {"items": rows[:search.limit], "has_more": len(rows) > search.limit}

    async def set_feedback(self, conversation_id: UUID, message_id: UUID, helpful: bool | None):
        # Replaying a PUT must not move an old vote into a new reporting period.
        rated_at = None if helpful is None else case(
            (self.model.helpful.is_(helpful), self.model.rated_at),
            else_=func.clock_timestamp(),
        )
        query = (
            update(self.model)
            .where(
                self.model.conversation_id == conversation_id,
                self.model.id == message_id,
                self.model.role == Role.assistant,
            )
            .values(helpful=helpful, rated_at=rated_at)
            .returning(self.model.id)
        )
        return (await self._execute(query)).scalar_one_or_none() is not None

    async def get_illustration_context(self, message_id: UUID, filename: str) -> tuple[int | None, bool, bool] | None:
        """Владелец и наличие заявки только для иллюстрации из сохранённого ответа."""
        has_ticket = select(EscalationORM.id).where(
            EscalationORM.conversation_id == self.model.conversation_id
        ).exists()
        query = (
            select(
                ConversationORM.support_state["_chat_owner"].as_integer(),
                has_ticket,
                ConversationORM.support_state["_chat_deleted"].as_boolean().is_(True),
            )
            .select_from(self.model)
            .join(ConversationORM, self.model.conversation_id == ConversationORM.id)
            .where(
                self.model.id == message_id,
                self.model.role == Role.assistant,
                self.model.response_meta.contains({"reply": {"illustrations": [{"filename": filename}]}}),
            )
        )
        row = (await self._execute(query)).one_or_none()
        return tuple(row) if row is not None else None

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

    def _answer_question(self, fallback="Вопрос в истории диалога"):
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
        return func.coalesce(
            self.model.response_meta["question"].astext,
            prior_question,
            fallback,
        )

    async def get_unanswered(self, limit=50, offset=0):
        condition = (
            (self.model.role == Role.assistant)
            & (self.model.response_meta["status"].astext == "not_found")
            & self._is_question(self._answer_question(""))
            & self.model.response_meta["resolved_document_id"].astext.is_distinct_from("dismissed")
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
                self._answer_question().label("question"),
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

    async def feedback_summary(self, since):
        query = select(
            func.count().filter(self.model.helpful.is_(True)).label("positive"),
            func.count().filter(self.model.helpful.is_(False)).label("negative"),
        ).where(self.model.role == Role.assistant, self.model.rated_at >= since)
        return dict((await self._execute(query)).mappings().one())

    async def negative_answers(self, since, limit=None, offset=0):
        query = (
            select(
                self.model.id,
                self.model.conversation_id,
                self.model.rated_at,
                self._answer_question().label("question"),
                self.model.content.label("answer"),
                self.model.response_meta["status"].astext.label("status"),
            )
            .where(
                self.model.role == Role.assistant,
                self.model.helpful.is_(False),
                self.model.rated_at >= since,
            )
            .order_by(self.model.rated_at.desc(), self.model.id)
            .limit(limit)
            .offset(offset)
        )
        return (await self._execute(query)).mappings().all()

    @staticmethod
    def _is_question(value):
        text = func.btrim(value)
        # Do not hide short but meaningful ERP terms along with test input.
        return text.op("~")("[А-Яа-яЁёA-Za-z]") & (
            (func.length(text) >= 4)
            | func.lower(text).in_(["1с", "1c", "erp", "ндс", "инн", "упд", "эдо", "ип"])
        )

    def _open_clusters_base(self):
        raw_q = self._answer_question("")
        norm_q = func.lower(func.trim(raw_q))
                
        conditions = (
            self.model.role == Role.assistant,
            self.model.response_meta["status"].astext == "not_found",
            self.model.response_meta["resolved_document_id"].astext.is_(None),
            self._is_question(raw_q),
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

    async def mark_cluster_resolved(self, cluster_key: str, document_id: UUID | None):
        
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
                func.lower(func.trim(self._answer_question(""))) == cluster_key.strip().lower()
            )
        
        stmt = stmt.where(
            self.model.response_meta["resolved_document_id"].astext.is_(None)
        ).values(
            response_meta=self.model.response_meta.op("||")(
                {"resolved_document_id": str(document_id) if document_id else "dismissed"}
            )
        )
        return (await self._execute(stmt)).rowcount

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

    async def get_analytics_dashboard(self, days: int = 30):
        since = datetime.now(timezone.utc) - timedelta(days=days)

        unit = "hour" if days == 1 else "day"
        bucket_expr = func.date_trunc(unit, self.model.created_at)

        query = select(
            bucket_expr.label("bucket"),
            func.count(self.model.id).filter(self.model.response_meta["status"].astext == "answered").label("answered_count"),
            func.count(self.model.id).filter(self.model.response_meta["status"].astext.in_(["not_found", "error"])).label("problems")
        ).where(self.model.role == Role.assistant, self.model.created_at >= since).group_by(bucket_expr).order_by(bucket_expr)

        rows = (await self._execute(query)).mappings().all()
        timeline = []

        for row in rows:
            label = row["bucket"].strftime("%H:00") if days == 1 else row["bucket"].strftime("%d.%m")
            timeline.append({"label": label, "bucket": row["bucket"], "answered": row["answered_count"], "problems": row["problems"]})

        spike_alert = None 
        if timeline:
            avg = sum(p["problems"] for p in timeline) / len(timeline)
            worst = max(timeline, key=lambda p: p["problems"])

            if worst["problems"] >= 2 and worst["problems"] > avg * 1.4:
                q_expr = func.coalesce(self.model.response_meta["question"].astext, "Нераспознанный запрос")

                top_q = select(q_expr).where(
                    self.model.role == Role.assistant, 
                    self.model.response_meta["status"].astext.in_(["not_found", "error"]), 
                    bucket_expr == worst["bucket"]
                ).group_by(q_expr).order_by(func.count().desc()).limit(1)

                top_q_val = (await self._execute(top_q)).scalar_one_or_none()

                spike_alert = {"time": worst["label"], "problems_count": worst["problems"], "top_question": top_q_val or "Неизвестный запрос"}

        hour_expr = func.extract("hour", self.model.created_at)
        hr_query = select(
            hour_expr.label("hr"),
            func.count(self.model.id).label("total"),
            func.count(self.model.id).filter(self.model.response_meta["status"].astext.in_(["not_found", "error"])).label("problems"),
        ).where(self.model.role == Role.assistant, self.model.created_at >= since).group_by(hour_expr)


        hr_rows = (await self._execute(hr_query)).mappings().all()
        hr_map = {int(r["hr"]) : r for r in hr_rows}
        hourly_distribution = []

        for h in range(24):
            item = hr_map.get(h)
            hourly_distribution.append({"hour": f"{h:02d}:00", 
                                        "total": item["total"] if item else 0, 
                                        "problems": item["problems"] if item else 0})

        content_low = func.lower(self.model.content)
        model_expr = case(
            (content_low.like("%атол%") | content_low.like("%atol%"), "АТОЛ"),
            (content_low.like("%пирит%") | content_low.like("%pirit%"), "Пирит 2Ф"),
            (content_low.like("%вики%") | content_low.like("%viki%"), "Вики Принт"),
            else_="Общие вопросы",
        )

        eq_query = select(
            model_expr.label("name"), 
            func.count(self.model.id).label("count")
        ).where(
            self.model.role == Role.user, 
            self.model.created_at >= since
        ).group_by(model_expr).order_by(func.count(self.model.id).desc())

        eq_rows = (await self._execute(eq_query)).mappings().all()

        eq_map = [dict(r) for r in eq_rows]

        docs_count = (
            await self._execute(text("SELECT COUNT(*) FROM documents WHERE is_archived = false"))
        ).scalar_one()

        esc_stats = (
            await self._execute(text("""
                SELECT
                    COUNT(*) FILTER (WHERE work_status = 'new') AS new_cnt,
                    COUNT(*) FILTER (WHERE work_status = 'in_progress') AS work_cnt,
                    COUNT(*) FILTER (WHERE work_status IN ('resolved', 'closed')) AS done_cnt
                FROM escalations
            """))
        ).mappings().one()

        diag_stats = (
            await self._execute(text("""
                SELECT
                    COUNT(*) FILTER (WHERE status = 'open') AS new_cnt,
                    COUNT(*) FILTER (WHERE status = 'in_progress') AS work_cnt,
                    COUNT(*) FILTER (WHERE status = 'resolved') AS done_cnt
                FROM support_tickets
            """))
        ).mappings().one()

        tickets_by_status = [
            {"status": "Новые", "count": esc_stats["new_cnt"] + diag_stats["new_cnt"]},
            {"status": "В работе", "count": esc_stats["work_cnt"] + diag_stats["work_cnt"]},
            {"status": "Решённые", "count": esc_stats["done_cnt"] + diag_stats["done_cnt"]},
        ]

        spec_res = await self._execute(text("""
            SELECT u.email,
                   COALESCE(e.cnt, 0) + COALESCE(t.cnt, 0) AS total_tickets,
                   COALESCE(e.done, 0) + COALESCE(t.done, 0) AS resolved_tickets
            FROM users u
            LEFT JOIN (
                SELECT assigned_to, COUNT(*) AS cnt, COUNT(*) FILTER (WHERE work_status IN ('resolved', 'closed')) AS done
                FROM escalations WHERE assigned_to IS NOT NULL GROUP BY assigned_to
            ) e ON e.assigned_to = u.id
            LEFT JOIN (
                SELECT assigned_to, COUNT(*) AS cnt, COUNT(*) FILTER (WHERE status = 'resolved') AS done
                FROM support_tickets WHERE assigned_to IS NOT NULL GROUP BY assigned_to
            ) t ON t.assigned_to = u.id
            WHERE u.role IN ('it', 'admin') AND u.is_active = true
            ORDER BY resolved_tickets DESC, total_tickets DESC
        """))
        specialists_load = [
            {"email": r[0], "total": r[1], "resolved": r[2]}
            for r in spec_res.all()
        ]

        for item in timeline:
            item.pop("bucket", None)

        overview = await self.get_analytics_overview(days)

        return {
            "overview": {
                **overview,
                "active_documents_count": docs_count,
                "total_tickets": sum(item["count"] for item in tickets_by_status),
                "open_tickets": tickets_by_status[0]["count"] + tickets_by_status[1]["count"],
            },
            "spike_alert": spike_alert,
            "timeline": timeline,
            "hourly_distribution": hourly_distribution,
            "equipment_breakdown": eq_map,
            "tickets_by_status": tickets_by_status,
            "specialists_load": specialists_load,
        }
