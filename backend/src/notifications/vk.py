import logging
import secrets
from datetime import datetime
from uuid import UUID

import httpx

from src.notifications.base import NotificationProvider


logger = logging.getLogger(__name__)


class VKNotificationProvider(NotificationProvider):

    def __init__(
        self,
        token: str,
        peer_id: int,
        group_id: int,
        api_version: str
    ):
        self.token = token
        self.peer_id = peer_id
        self.group_id = group_id
        self.api_version = api_version

    async def send_escalation(
        self,
        question: str,
        conversation_id: UUID,
        reason: str,
        created_at: datetime,
        peer_ids: list[int] | None = None
    ):
        message = (
            "\u26a0 \u041d\u043e\u0432\u044b\u0439 \u043d\u0435\u0440\u0435\u0448\u0451\u043d\u043d\u044b\u0439 \u0432\u043e\u043f\u0440\u043e\u0441\n"
            f"\u0412\u043e\u043f\u0440\u043e\u0441: {question}\n"
            f"\u0414\u0430\u0442\u0430: {created_at}\n"
            f"Conversation: {conversation_id}\n"
            f"\u041f\u0440\u0438\u0447\u0438\u043d\u0430: {reason}"
        )

        recipients = self._resolve_recipients(peer_ids)
        errors: list[int] = []
        sent = 0

        async with httpx.AsyncClient(timeout=10.0) as client:
            for peer_id in recipients:
                data = {
                    "access_token": self.token,
                    "peer_id": peer_id,
                    "group_id": self.group_id,
                    "message": message,
                    "random_id": secrets.randbelow(2_147_483_647) + 1,
                    "v": self.api_version
                }

                try:
                    response = await client.post(
                        "https://api.vk.com/method/messages.send",
                        data=data
                    )

                    response.raise_for_status()

                    result = response.json()

                    if "error" in result:
                        error = result["error"]
                        raise RuntimeError(
                            f"VK API error {error.get('error_code')}: {error.get('error_msg')}"
                        )

                    sent += 1
                    logger.info(
                        "VK notification sent | peer_id=%s | conversation_id=%s",
                        peer_id, conversation_id
                    )
                except Exception:
                    logger.exception(
                        "VK notification failed for one recipient | peer_id=%s | conversation_id=%s",
                        peer_id, conversation_id
                    )
                    errors.append(peer_id)

        if not sent:
            raise RuntimeError(
                f"VK API: \u043d\u0438 \u043e\u0434\u043d\u043e\u043c\u0443 \u043f\u043e\u043b\u0443\u0447\u0430\u0442\u0435\u043b\u044e \u043d\u0435 \u043e\u0442\u043f\u0440\u0430\u0432\u043b\u0435\u043d\u043e (peer_id={errors})"
            )

        if errors:
            logger.warning(
                "VK notification partially sent | sent=%s | failed_peers=%s | conversation_id=%s",
                sent, errors, conversation_id
            )

    def _resolve_recipients(self, peer_ids: list[int] | None) -> list[int]:
        """\u041f\u043e\u043b\u0443\u0447\u0430\u0442\u0435\u043b\u0438 \u0431\u0435\u0437 \u0434\u0443\u0431\u043b\u0435\u0439: \u044f\u0432\u043d\u044b\u0439 peer_ids, \u0438\u043d\u0430\u0447\u0435 \u0434\u0435\u0444\u043e\u043b\u0442\u043d\u044b\u0439 peer_id."""
        candidates = peer_ids if peer_ids else [self.peer_id]
        recipients: list[int] = []
        for peer_id in candidates:
            if peer_id and peer_id not in recipients:
                recipients.append(peer_id)
        return recipients
