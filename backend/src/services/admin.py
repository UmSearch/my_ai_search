import secrets
import smtplib
from email.message import EmailMessage
import bcrypt
from src.config import settings
from src.exceptions import UserNotFoundException
import math, string, hashlib, asyncio
from sqlalchemy import text, select, func
from uuid import uuid4
from datetime import datetime, timedelta, timezone
from src.models.enums import UserRole, Status, Role
from src.models.messages import MessageORM
from src.models.escalations import EscalationORM
from src.models.conversations import ConversationORM
from src.models.documents import DocumentORM
from src.models.users import UsersORM
from src.exceptions import NotificationRetryException
from src.services.base import BaseService
from src.services.escalation import collect_notification_peers
from src.ai.ingestion.base import KnowledgeSource
from src.schemas.documents import DocumentAddSchema
from src.schemas.admin import DocumentImport
from src.schemas.admin import UnansweredResolveRequest, UnansweredDismissRequest
from src.exceptions import (
    NoResultFoundException,
    ObjectAlreadyExistsException,
    DataIntegrityException,
    DatabaseException,
    NoUserFoundException,
    NoConversationFoundException,
    NoDocumentFoundException,
    NoEscalationFoundException,
    AdminConflictException,
    AdminStorageException,
    DocumentImportException,
    DocumentIndexingException,
)

_QUESTION_EMBEDDING_CACHE: dict[str, list[float]] = {}

class AdminService(BaseService):
    def __init__(
        self,
        db,
        indexer=None,
        source: KnowledgeSource | None = None,
        indexer_factory=None,
        notification_provider=None,
        embedding_provider=None,
    ):
        super().__init__(db)
        self.notification_provider = notification_provider
        self.embedding_provider = embedding_provider
        self.indexer = indexer
        self.indexer_factory = indexer_factory
        self.source = source

    async def get_users(self, limit=50, offset=0):
        try:
            return await self.db.users.get_page(limit, offset)
        except DatabaseException as error:
            raise AdminStorageException from error

    async def get_user_by_id(self, user_id):
        try:
            return await self.db.users.get_one(id=user_id)
        except NoResultFoundException as error:
            raise NoUserFoundException from error
        except DatabaseException as error:
            raise AdminStorageException from error

    async def update_user(self, user_id, data, actor_id):
        try:
            existing = await self.db.users.get_one(id=user_id, for_update=True)
            values = data.model_dump(exclude_unset=True)
            if user_id == actor_id and (
                values.get("is_active") is False
                or ("role" in values and values["role"] != UserRole.admin)
            ):
                raise AdminConflictException
            # vk_peer_id — контактные данные, смена не должна выбивать сотрудника из сессии
            if any(
                getattr(existing, key) != value
                for key, value in values.items()
                if key != "vk_peer_id"
            ):
                values["token_version"] = existing.token_version + 1
            saved = await self.db.users.edit(values, id=user_id)
            await self.db.commit()
            return saved
        except NoResultFoundException as error:
            await self.db.rollback()
            raise NoUserFoundException from error
        except (ObjectAlreadyExistsException, DataIntegrityException) as error:
            await self.db.rollback()
            raise AdminConflictException from error
        except DatabaseException as error:
            await self.db.rollback()
            raise AdminStorageException from error

    async def get_conversations(self, limit=50, offset=0):
        try:
            return await self.db.conversations.get_page(limit, offset)
        except DatabaseException as error:
            raise AdminStorageException from error

    async def get_conversation_by_id(self, conversation_id):
        try:
            return await self.db.conversations.get_one(id=conversation_id)
        except NoResultFoundException as error:
            raise NoConversationFoundException from error
        except DatabaseException as error:
            raise AdminStorageException from error

    async def get_escalations(self, limit=50, offset=0, work_status=None):
        try:
            return await self.db.escalations.get_page(
                limit, offset, **({"work_status": work_status} if work_status else {})
            )
        except DatabaseException as error:
            raise AdminStorageException from error

    async def get_analytics(self, days: int = 30) -> dict:
        """Агрегаты для админ-дашборда: активность, качество ответов, эскалации, пробелы в базе знаний."""
        since = datetime.now(timezone.utc) - timedelta(days=days)
        try:
            session = self.db.session
            day = func.date_trunc('day', MessageORM.created_at)

            question_rows = (await session.execute(
                select(day, func.count())
                .where(MessageORM.role == Role.user, MessageORM.created_at >= since)
                .group_by(day).order_by(day)
            )).all()

            status_rows = (await session.execute(
                select(MessageORM.response_meta['status'].astext, func.count())
                .where(
                    MessageORM.role == Role.assistant,
                    MessageORM.created_at >= since,
                    MessageORM.response_meta['status'].isnot(None),
                )
                .group_by(MessageORM.response_meta['status'].astext)
            )).all()

            esc_work_rows = (await session.execute(
                select(EscalationORM.work_status, func.count())
                .where(EscalationORM.created_at >= since)
                .group_by(EscalationORM.work_status)
            )).all()

            top_unanswered = (await session.execute(
                select(EscalationORM.question, func.count().label('cnt'))
                .group_by(EscalationORM.question)
                .order_by(func.count().desc())
                .limit(10)
            )).all()

            user_rows = (await session.execute(
                select(UsersORM.role, func.count()).group_by(UsersORM.role)
            )).all()

            conversations_total = (await session.execute(
                select(func.count()).select_from(ConversationORM))).scalar_one()
            conversations_new = (await session.execute(
                select(func.count()).select_from(ConversationORM)
                .where(ConversationORM.created_at >= since))).scalar_one()

            documents_total = (await session.execute(
                select(func.count()).select_from(DocumentORM))).scalar_one()
            documents_archived = (await session.execute(
                select(func.count()).select_from(DocumentORM)
                .where(DocumentORM.is_archived.is_(True)))).scalar_one()

            statuses = {name or 'unknown': count for name, count in status_rows}
            answered = statuses.get('answered', 0)
            answered_total = sum(statuses.values())

            return {
                'period_days': days,
                'questions_per_day': [
                    {'date': day_value.date().isoformat(), 'count': count}
                    for day_value, count in question_rows
                ],
                'answer_statuses': statuses,
                'auto_answer_rate': round(answered / answered_total, 3) if answered_total else None,
                'escalations_by_work_status': {
                    work: count for work, count in esc_work_rows
                },
                'escalations_total': (await session.execute(
                    select(func.count()).select_from(EscalationORM))).scalar_one(),
                'top_unanswered': [
                    {'question': question[:200], 'count': count}
                    for question, count in top_unanswered
                ],
                'users_by_role': {role.value: count for role, count in user_rows},
                'conversations_total': conversations_total,
                'conversations_new': conversations_new,
                'documents_total': documents_total,
                'documents_archived': documents_archived,
            }
        except DatabaseException as error:
            raise AdminStorageException from error

    async def get_escalation_by_id(self, escalation_id):
        try:
            return await self.db.escalations.get_one(id=escalation_id)
        except NoResultFoundException as error:
            raise NoEscalationFoundException from error
        except DatabaseException as error:
            raise AdminStorageException from error

    async def update_escalation(self, escalation_id, data):
        try:
            existing = await self.db.escalations.get_one(
                id=escalation_id, for_update=True
            )
            values = data.model_dump(exclude_unset=True)
            assignee = values.get("assigned_to", existing.assigned_to)
            state = values.get("work_status", existing.work_status)
            if assignee is not None:
                specialist = await self.db.users.get_one_or_none(id=assignee)
                if (
                    not specialist
                    or not specialist.is_active
                    or specialist.role not in {UserRole.admin, UserRole.it}
                ):
                    raise AdminConflictException
            if state == "in_progress" and assignee is None:
                raise AdminConflictException
            if (
                state in {"resolved", "closed"}
                and not values.get("resolution", existing.resolution).strip()
            ):
                raise AdminConflictException
            saved = await self.db.escalations.edit(values, id=escalation_id)
            await self.db.commit()
            return saved
        except NoResultFoundException as error:
            await self.db.rollback()
            raise NoEscalationFoundException from error
        except (ObjectAlreadyExistsException, DataIntegrityException) as error:
            await self.db.rollback()
            raise AdminConflictException from error
        except DatabaseException as error:
            await self.db.rollback()
            raise AdminStorageException from error

    async def get_documents(self, limit=50, offset=0, archived=False):
        try:
            return await self.db.documents.get_page(limit, offset, is_archived=archived)
        except DatabaseException as error:
            raise AdminStorageException from error

    async def get_document_by_id(self, document_id):
        try:
            return await self.db.documents.get_one(id=document_id)
        except NoResultFoundException as error:
            raise NoDocumentFoundException from error
        except DatabaseException as error:
            raise AdminStorageException from error

    async def get_messages_by_conversation_id(
        self, conversation_id, limit=50, offset=0
    ):
        try:
            await self.db.conversations.get_one(id=conversation_id)
            return await self.db.messages.get_page_by_conversation_id(
                conversation_id, limit, offset
            )
        except NoResultFoundException as error:
            raise NoConversationFoundException from error
        except DatabaseException as error:
            raise AdminStorageException from error

    async def _fetch_document(self, url):
        try:
            canonical = DocumentImport(url=url).url
            document = await self.source.fetch(canonical)
            if (
                not document.content.strip()
                or len(document.content) > 300000
                or not document.title.strip()
                or len(document.title) > 512
            ):
                raise ValueError("Empty or oversized document")
            return document
        except Exception as error:
            raise DocumentImportException from error

    async def _index(self, saved):
        try:
            if self.indexer is None and self.indexer_factory is not None:
                self.indexer = await asyncio.to_thread(self.indexer_factory, self.db)
            if self.indexer is None:
                raise RuntimeError("Indexer dependency missing")
            await self.indexer.index_document(saved)
        except Exception as error:
            raise DocumentIndexingException from error

    async def _write_document(
        self, document=None, document_id=None, patch=None, force=False
    ):
        try:
            await self.db.documents.lock_catalog()
            existing = None
            if document_id is not None:
                existing = await self.db.documents.get_one(
                    id=document_id, for_update=True
                )
            elif document is not None:
                existing = await self.db.documents.find_url(document.source_url)
                if existing is not None:
                    raise AdminConflictException
            if existing and existing.is_archived:
                raise AdminConflictException
            if document is None:
                values = existing.model_dump(exclude={"id", "is_archived"})
                values.update(patch or {})
                document = DocumentAddSchema(**values)
            document.checksum = hashlib.sha256(
                document.content.encode("utf-8")
            ).hexdigest()
            if (
                existing
                and not force
                and existing.title == document.title
                and existing.content == document.content
            ):
                await self.db.commit()
                return existing
            values = document.model_dump()
            values["updated_at"] = datetime.now(timezone.utc)
            if existing:
                saved = await self.db.documents.edit(values, id=existing.id)
            else:
                saved = await self.db.documents.add(values)
            await self._index(saved)
            await self.db.commit()
            return saved
        except NoResultFoundException as error:
            await self.db.rollback()
            raise NoDocumentFoundException from error
        except (ObjectAlreadyExistsException, DataIntegrityException) as error:
            await self.db.rollback()
            raise AdminConflictException from error
        except DatabaseException as error:
            await self.db.rollback()
            raise AdminStorageException from error
        except BaseException:
            await self.db.rollback()
            raise

    async def add_document(self, data):
        document = DocumentAddSchema(
            **data.model_dump(), source_type="manual", checksum=""
        )
        return await self._write_document(document=document)

    async def import_document(self, data):
        document = await self._fetch_document(data.url)
        return await self._write_document(document=document)

    async def update_document(self, document_id, data):
        return await self._write_document(
            document_id=document_id, patch=data.model_dump(exclude_unset=True)
        )

    async def reindex_document(self, document_id):
        return await self._write_document(document_id=document_id, force=True)

    async def refresh_document(self, document_id):
        existing = await self.get_document_by_id(document_id)
        if existing.source_type not in {"confluence", "html"}:
            raise AdminConflictException
        document = await self._fetch_document(existing.source_url)
        return await self._write_document(document=document, document_id=document_id)

    async def archive_document(self, document_id):
        try:
            await self.db.documents.lock_catalog()
            await self.db.documents.get_one(id=document_id, for_update=True)
            saved = await self.db.documents.set_archived(document_id, True)
            await self.db.document_chunks.deactivate_document(document_id)
            await self.db.commit()
            return saved
        except NoResultFoundException as error:
            await self.db.rollback()
            raise NoDocumentFoundException from error
        except (DatabaseException, DataIntegrityException) as error:
            await self.db.rollback()
            raise AdminStorageException from error

    async def restore_document(self, document_id):
        try:
            await self.db.documents.lock_catalog()
            current = await self.db.documents.get_one(id=document_id, for_update=True)
            if not current.is_archived:
                await self.db.commit()
                return current
            saved = await self.db.documents.set_archived(document_id, False)
            await self._index(saved)
            await self.db.commit()
            return saved
        except NoResultFoundException as error:
            await self.db.rollback()
            raise NoDocumentFoundException from error
        except (DatabaseException, DataIntegrityException) as error:
            await self.db.rollback()
            raise AdminStorageException from error
        except BaseException:
            await self.db.rollback()
            raise

    async def retry_notification(self, escalation_id):
        try:
            current = await self.db.escalations.get_one(
                id=escalation_id, for_update=True
            )
            if current.status == Status.sent:
                raise AdminConflictException
            if self.notification_provider is None:
                raise NotificationRetryException
            try:
                peers = await collect_notification_peers(
                    self.db, self.notification_provider
                )
                await self.notification_provider.send_escalation(
                    question=current.question,
                    reason=current.reason,
                    conversation_id=current.conversation_id,
                    created_at=current.created_at,
                    peer_ids=peers,
                )
            except Exception as error:
                await self.db.escalations.edit(
                    {"status": Status.failed}, id=escalation_id
                )
                await self.db.commit()
                raise NotificationRetryException from error
            saved = await self.db.escalations.edit(
                {"status": Status.sent}, id=escalation_id
            )
            await self.db.commit()
            return saved
        except NoResultFoundException as error:
            raise NoEscalationFoundException from error
        except (DatabaseException, DataIntegrityException) as error:
            await self.db.rollback()
            raise AdminStorageException from error

    def _cosine_similarity(self, vec_a: list[float], vec_b: list[float]) -> float:
        norm_a = math.sqrt(math.sumprod(vec_a, vec_a))
        norm_b = math.sqrt(math.sumprod(vec_b, vec_b))
        if norm_a != 0.0 and norm_b != 0:
            return math.sumprod(vec_a, vec_b) / (norm_a * norm_b)
        return 0.0

    @staticmethod
    def _clean_question(text: str) -> str:
        punct = string.punctuation + "!@#$%^&*()_+-={}[]|\\/"
        return text.lower().replace("ё", "е").translate(str.maketrans("", "", punct))

    @staticmethod
    def _extract_keywords(cleaned_text: str) -> set[str]:
        stop_words = {"что", "почему", "делать", "как", "в", "на", "по", "и", "а", "но", "не", "ли"}
        words = {w for w in cleaned_text.split() if w not in stop_words and len(w) > 1}
        return words or set(cleaned_text.split())

    async def _build_semantic_clusters(self, threshold: float = 0.58):
        rows = await self.db.messages.get_raw_unanswered()
        if len(rows) == 0: return []

        unique_texts = list({r["question"].strip() for r in rows if r["question"].strip()})

        for raw_question in unique_texts:
            norm_text = self._clean_question(raw_question)

            if norm_text not in _QUESTION_EMBEDDING_CACHE:
                vec = await asyncio.to_thread(self.embedding_provider.embed_query, norm_text)
                _QUESTION_EMBEDDING_CACHE[norm_text] = vec

        clusters = []
        for row in rows:
            q_text = row["question"].strip()
            q_clean = self._clean_question(q_text)
            q_words = self._extract_keywords(q_clean)
            q_vec = _QUESTION_EMBEDDING_CACHE.get(q_clean)

            best_cluster = None 
            best_score = -1.0

            if q_vec is None: continue

            for cluster in clusters:
                union = q_words | cluster["words"]
                word_sim = (len(q_words & cluster["words"]) / len(union)) if union else 0.0

                emb_score = self._cosine_similarity(q_vec, cluster["centroid"])
                score = emb_score + 0.15 * word_sim
                if score >= threshold and score > best_score:
                    best_score = score
                    best_cluster = cluster

            if best_cluster is not None: 
                best_cluster["message_ids"].append(row["id"])
                best_cluster["users"].add(row["user_key"])
                best_cluster["total_attempts"] += 1

                if row["created_at"] > best_cluster["last_asked_at"]:
                    best_cluster["last_asked_at"] = row["created_at"]
            else:
                clusters.append({
                    "question": q_text, 
                    "centroid": q_vec,
                    "words": q_words,
                    "message_ids": [row["id"]],
                    "users": {row["user_key"]},
                    "total_attempts": 1,
                    "last_asked_at": row["created_at"],
                    "sample_conversation_id": row["conversation_id"]
                })

        result = []
        for c in clusters: 
            result.append({
                "cluster_key": ",".join(str(mid) for mid in c["message_ids"]),
                "question": c["question"],
                "unique_users_count": len(c["users"]),
                "total_attempts": c["total_attempts"],
                "last_asked_at": c["last_asked_at"],
                "sample_conversation_id": c["sample_conversation_id"]
            })

        result.sort(key=lambda item: (item["unique_users_count"], item["last_asked_at"]), reverse=True)
        return result

    async def get_unanswered(self, limit=50, offset=0):
        try:
            return await self.db.messages.get_unanswered(limit, offset)
        except DatabaseException as error:
            raise AdminStorageException from error

    async def get_specialists(self):
        try:
            return await self.db.users.get_specialists()
        except DatabaseException as error:
            raise AdminStorageException from error

    async def get_unanswered_clusters(self, limit: int = 25, offset: int = 0):
        try: 
            if self.embedding_provider is not None:
                clusters = await self._build_semantic_clusters()
                return {"items": clusters[offset : offset + limit], 
                        "total": len(clusters), 
                        "limit": limit, 
                        "offset": offset
                        }
            return await self.db.messages.get_unanswered_clusters(limit, offset)
        except DatabaseException as error:
            raise AdminStorageException from error

    async def get_analytics_overview(self, days: int = 30):
        try: 
            overview = await self.db.messages.get_analytics_overview(days)
            if self.embedding_provider is not None:
                overview["open_clusters_count"] = len (await self._build_semantic_clusters())
            return overview
        except DatabaseException as error:
            raise AdminStorageException from error 


    async def get_notifications_summary(self):
        try: 
            search_new = (await self.db.messages.session.execute(
                text("SELECT COUNT(*) FROM escalations WHERE work_status = 'new'")
            )).scalar_one()
            diag_open = (await self.db.messages.session.execute(
                text("SELECT COUNT(*) FROM support_tickets WHERE status = 'open'")
            )).scalar_one()
            return {
                "search_new": search_new,
                "diag_open": diag_open,
                "total_open": search_new + diag_open,
            }
        except DatabaseException as error:
            raise AdminStorageException from error

    async def resolve_unanswered_cluster(self, data: UnansweredResolveRequest):
        document = DocumentAddSchema(
            title = data.title,
            content = data.content,
            source_url=f"{data.source_url}#cluster-{uuid4().hex[:8]}",
            source_type = "manual",
            checksum = ""
        )

        try: 
            saved = await self._write_document(document=document)
            await self.db.messages.mark_cluster_resolved(data.cluster_key, saved.id)
            await self.db.commit()
            return saved 
        except DatabaseException as error:
            await self.db.rollback()
            raise AdminStorageException from error 

    
    async def dismiss_unanswered_cluster(self, data: UnansweredDismissRequest):
        try:
            await self.db.messages.mark_cluster_resolved(data.cluster_key, None)
            await self.db.commit()
        except DatabaseException as error:
            await self.db.rollback()
            raise AdminStorageException from error

    async def get_analytics_dashboard(self, days: int = 30):
        try:
            data = await self.db.messages.get_analytics_dashboard(days)
            if self.embedding_provider is not None:
                clusters = await self._build_semantic_clusters()
                data["overview"]["open_clusters_count"] = len(clusters)
                data["top_gaps"] = clusters[:5]
            else:
                fallback = await self.db.messages.get_unanswered_clusters(limit=5, offset=0)
                data["top_gaps"] = fallback["items"]
            return data
        except DatabaseException as error:
            raise AdminStorageException from error

    @staticmethod
    def _send_password_email(to_email: str, temp_password: str) -> bool:
        if not settings.SMTP_HOST or not settings.SMTP_USER:
            return False
        msg = EmailMessage()
        msg["Subject"] = "Временный пароль для входа в «Умный поиск»"
        msg["From"] = settings.SMTP_FROM or settings.SMTP_USER
        msg["To"] = to_email
        msg.set_content(
            f"Здравствуйте!\n\n"
            f"Администратор сбросил ваш пароль в системе «Умный поиск».\n"
            f"Ваш временный пароль: {temp_password}\n\n"
            f"Используйте его для входа в систему."
        )
        with smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as server:
            if settings.SMTP_PASSWORD:
                server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            server.send_message(msg)
        return True

    async def reset_user_password(self, user_id: int) -> dict:
        try:
            user = await self.db.users.get_one_or_none(id=user_id)
            if user is None:
                raise UserNotFoundException
            temp_password = secrets.token_urlsafe(9)
            hashed = bcrypt.hashpw(temp_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
            await self.db.users.session.execute(
                text("UPDATE users SET hashed_password = :hp, token_version = token_version + 1 WHERE id = :uid"),
                {"hp": hashed, "uid": user_id},
            )
            await self.db.commit()
        except UserNotFoundException:
            raise
        except DatabaseException as error:
            await self.db.rollback()
            raise AdminStorageException from error

        email_sent = False
        try:
            email_sent = await asyncio.to_thread(self._send_password_email, user.email, temp_password)
        except Exception:
            email_sent = False

        return {
            "email": user.email,
            "temporary_password": temp_password,
            "email_sent": email_sent,
        }
