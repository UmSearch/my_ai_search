import logging
from uuid import UUID

from sqlalchemy import and_, func, select

from src.models.enums import Status, UserRole
from src.models.escalations import EscalationORM
from src.models.users import UsersORM
from src.notifications.base import NotificationProvider
from src.schemas.escalations import EscalationAddSchema, EscalationUpdateSchema
from src.services.base import BaseService

logger = logging.getLogger(__name__)

OPEN_WORK_STATUSES = ("new", "in_progress")


async def collect_notification_peers(db, provider: NotificationProvider | None) -> list[int] | None:
    """Все получатели уведомлений: дефолтный peer_id из .env + VK ID активных ИТ/админов.

    Дубли убираются; если провайдер не настроен — None (отправка пропускается вызывающим кодом).
    """
    if provider is None:
        return None

    peers: list[int] = []
    default_peer = getattr(provider, "peer_id", 0) or 0
    if default_peer:
        peers.append(default_peer)

    try:
        users = await db.users.get_all(
            UsersORM.role.in_([UserRole.it, UserRole.admin]),
            UsersORM.is_active.is_(True),
            UsersORM.vk_peer_id.is_not(None),
        )
        for user in users:
            if user.vk_peer_id and user.vk_peer_id not in peers:
                peers.append(user.vk_peer_id)
    except Exception:
        logger.exception("Failed to load VK peers from users table, using default peer only")

    return peers or None


class EscalationService(BaseService):

    def __init__(self, db, notification_provider: NotificationProvider | None):
        super().__init__(db)

        self.notification_provider = notification_provider

    @property
    def enabled(self) -> bool:
        return self.notification_provider is not None

    async def escalate(self, conversation_id: UUID, question: str, reason: str):
        assignee_id = await self._pick_least_loaded_specialist()

        escalation = await self.db.escalations.add(
            EscalationAddSchema(
                conversation_id=conversation_id,
                question=question,
                reason=reason,
                status=Status.pending,
            )
        )

        if assignee_id is not None:
            await self.db.escalations.edit(
                {"assigned_to": assignee_id}, id=escalation.id
            )

        await self.db.session.flush()

        logger.info(
            "Escalation created | escalation_id=%s | conversation_id=%s | assigned_to=%s",
            escalation.id,
            conversation_id,
            assignee_id,
        )

        if self.notification_provider is None:
            return escalation

        peers = await collect_notification_peers(self.db, self.notification_provider)

        try:
            await self.notification_provider.send_escalation(
                question=question,
                conversation_id=conversation_id,
                reason=reason,
                created_at=escalation.created_at,
                peer_ids=peers,
            )

            await self.db.escalations.edit(
                EscalationUpdateSchema(status=Status.sent), id=escalation.id
            )

            await self.db.session.flush()

            logger.info(
                "Escalation sent | escalation_id=%s | recipients=%s",
                escalation.id,
                len(peers or []),
            )

        except Exception:
            logger.exception(
                "Escalation notification failed | escalation_id=%s", escalation.id
            )

            await self.db.escalations.edit(
                EscalationUpdateSchema(status=Status.failed), id=escalation.id
            )

            await self.db.session.flush()

        return await self.db.escalations.get_one(id=escalation.id)

    async def _pick_least_loaded_specialist(self) -> int | None:
        """ИТ-специалист с минимумом открытых заявок (new/in_progress); None, если таких нет."""
        try:
            rows = (
                await self.db.session.execute(
                    select(UsersORM.id, func.count(EscalationORM.id).label("open_count"))
                    .outerjoin(
                        EscalationORM,
                        and_(
                            EscalationORM.assigned_to == UsersORM.id,
                            EscalationORM.work_status.in_(OPEN_WORK_STATUSES),
                        ),
                    )
                    .where(UsersORM.role == UserRole.it, UsersORM.is_active.is_(True))
                    .group_by(UsersORM.id)
                    .order_by(func.count(EscalationORM.id).asc(), UsersORM.id.asc())
                )
            ).all()
        except Exception:
            logger.exception("Failed to pick escalation assignee, leaving it unassigned")
            return None

        return rows[0][0] if rows else None
