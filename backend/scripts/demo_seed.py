"""Демо-данные для продажи/показов: пользователи, документы, диалоги, эскалации.

Запуск (из каталога backend/, с живой БД):
    PYTHONPATH=. python scripts/demo_seed.py          # создать демо-данные
    PYTHONPATH=. python scripts/demo_seed.py --reset  # удалить прежние демо-данные

Демо-данные помечены: письма @demo.local, документы demo://, диалоги «Демо: …» —
реальные данные клиентов не затрагиваются.
Пароль всем демо-пользователям: Demo1234!
"""

import argparse
import asyncio
import hashlib
import random
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select

from src.database import async_session_maker_null_pool
from src.models.conversations import ConversationORM
from src.models.documents import DocumentORM
from src.models.escalations import EscalationORM
from src.models.messages import MessageORM
from src.models.users import UsersORM
from src.models.enums import Role, Status, UserRole

import bcrypt

PASSWORD = "Demo1234!"
NOW = datetime.now(timezone.utc)

USERS = [
    ("admin@demo.local", UserRole.admin),
    ("it1@demo.local", UserRole.it),
    ("it2@demo.local", UserRole.it),
    ("cashier1@demo.local", UserRole.kassir),
    ("cashier2@demo.local", UserRole.kassir),
    ("cashier3@demo.local", UserRole.kassir),
]

DOCUMENTS = [
    ("Запуск смены на ФPrint-22ПТК",
     "Чтобы начать смену, откройте раздел «Смены» и нажмите «Открыть смену». "
     "Укажите кассира, при необходимости внесите сумму в кассовый ящик. "
     "Закрытие смены выполняется тем же разделом после окончания рабочего дня. "
     "Закрытие смены и завершение покупки — разные операции."),
    ("Печать чека и частые ошибки принтера",
     "Если чек не печатается, проверьте: питание ФPrint-22ПТК, состояние крышки "
     "темоголавлины, наличие ленты. Ошибка E-51 означает перегрев печатающей "
     "головы — дайте принтеру остыть 10 минут. Перезагрузка драйвера выполняется "
     "в «Устройствах и принтерах»."),
    ("Настройка подключения кассы к серверу",
     "Для подключения к сервера SetRetail10 откройте «Администрирование → "
     "Подключение», укажите IP сервера и порт 7777. Роль кассы и роль сервера "
     "настраиваются раздельно. Проверка связи: «Диагностика → Пинг сервера»."),
]

QA = [
    ("Как закрыть смену на ФPrint-22ПТК?",
     "Откройте «Смены → Закрыть смену», проверьте сумму в ящике и подтвердите. "
     "Закрытие смены выполняется в конце рабочего дня.", "answered"),
    ("Не печатается чек, что делать?",
     "Проверьте питание, крышку темоголавлины и ленту. Если горит ошибка E-51 — "
     "перегрев головки, подождите 10 минут.", "answered"),
    ("Какая версия прошивки у nossoго принтера?", None, "not_found"),
    ("Как подключить кассу к серверу?",
     "«Администрирование → Подключение»: укажите IP сервера и порт 7777, "
     "затем выполните «Диагностика → Пинг сервера».", "answered"),
    ("Можно ли работать без сервера?",
     "Да, касса работает в автономном режиме, но данные о продажах "
     "синхронизируются при первом подключении.", "answered"),
    ("Кто отвечает за установку нового ПО на кассы?", None, "not_found"),
    ("Как пробить чек возврата?",
     "В разделе «Продажи» откройте чек и выберите «Возврат». Возврат оформляется "
     "только тем же кассиром или администратором смены.", "answered"),
    ("Что означает ошибка E-12?",
     "Ошибка E-12 — открыта крышка темоголавлины. Закройте крышку и повторите "
     "печать.", "answered"),
    ("Как настроен наш корпоративный прокси?", None, "not_found"),
    ("Где посмотреть отчёт по продажам смены?",
     "«Отчёты → Продажи за смену». Отчёт формируется после закрытия смены.", "answered"),
    ("Где хранится внутренний регламент инвентаризации?", None, "not_found"),
]

ESCALATIONS = [
    ("Не печатается чек на кассе №3", "RAG не нашёл подтверждённого ответа в документации.", "new", None),
    ("Кассир не может открыть смену — ошибка доступа", "Требуется проверка учётной записи кассира.", "new", None),
    ("Ошибка E-51 повторяется каждый час", "В документации описан только разовый перегрев; нужна диагностика.", "in_progress", "it1@demo.local"),
    ("Касса не видит сервер после обновления", "Проверяем сетевые настройки и версию драйвера.", "in_progress", "it2@demo.local"),
    ("Как настроить печать этикеток?", "Ответ дан специалистом: раздел «Оборудование → Этикетки».", "resolved", "it1@demo.local"),
    ("Старый вопрос про архив чеков", "Закрыт как дубль существующего документа.", "closed", "it2@demo.local"),
]


async def reset(session) -> int:
    demo_users = (await session.execute(
        select(UsersORM.id).where(UsersORM.email.like("%@demo.local")))).scalars().all()
    demo_convs = (await session.execute(
        select(ConversationORM.id).where(ConversationORM.title.like("Демо:%")))).scalars().all()
    removed = 0
    if demo_convs:
        removed += (await session.execute(
            delete(MessageORM).where(MessageORM.conversation_id.in_(demo_convs)))).rowcount
        removed += (await session.execute(
            delete(EscalationORM).where(EscalationORM.conversation_id.in_(demo_convs)))).rowcount
        removed += (await session.execute(
            delete(ConversationORM).where(ConversationORM.id.in_(demo_convs)))).rowcount
    removed += (await session.execute(
        delete(DocumentORM).where(DocumentORM.source_url.like("demo://%")))).rowcount
    removed += (await session.execute(
        delete(UsersORM).where(UsersORM.id.in_(demo_users)))).rowcount
    await session.commit()
    return removed


async def seed(session) -> None:
    hashed = bcrypt.hashpw(PASSWORD.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    users = {}
    for index, (email, role) in enumerate(USERS):
        # Демо-VK ID: в админке уstaff зазвенит «колокольчик», а в списке
        # ответственных появится пометка «· VK».
        vk_peer = 200000001 + index if role.value in ("it", "admin") else None
        user = UsersORM(email=email, role=role, hashed_password=hashed, vk_peer_id=vk_peer)
        session.add(user)
        users[email] = user
    await session.flush()

    for title, content in DOCUMENTS:
        session.add(DocumentORM(
            source_type="text", source_url=f"demo://{title.lower().replace(' ', '-')}",
            title=title, content=content,
            checksum=hashlib.sha256(content.encode("utf-8")).hexdigest(),
        ))

    cashiers = [users["cashier1@demo.local"], users["cashier2@demo.local"], users["cashier3@demo.local"]]
    rng = random.Random(42)
    conversations = []
    for index in range(12):
        cashier = cashiers[index % len(cashiers)]
        day_offset = rng.randint(0, 13)
        hour = rng.choice([9, 10, 10, 11, 12, 14, 15, 15, 16, 17, 18])
        created = NOW - timedelta(days=day_offset, minutes=rng.randint(0, 59), hours=0)
        created = created.replace(hour=hour, minute=rng.randint(0, 59))
        question, answer, status = QA[index % len(QA)]
        conversation = ConversationORM(
            title=f"Демо: {question[:120]}",
            support_state={"_chat_owner": cashier.id},
            created_at=created,
        )
        session.add(conversation)
        conversations.append((conversation, cashier, question, answer, status, created))
    await session.flush()

    for conversation, cashier, question, answer, status, created in conversations:
        session.add(MessageORM(
            conversation_id=conversation.id, role=Role.user, content=question,
            created_at=created,
        ))
        reply_time = created + timedelta(seconds=rng.randint(3, 40))
        if answer:
            meta = {"status": status, "question": question, "sources": [], "confidence": round(rng.uniform(0.4, 0.95), 2)}
            session.add(MessageORM(
                conversation_id=conversation.id, role=Role.assistant, content=answer,
                response_meta=meta, created_at=reply_time,
            ))
        else:
            meta = {"status": "not_found", "question": question}
            session.add(MessageORM(
                conversation_id=conversation.id, role=Role.assistant,
                content="В документации не найден ответ. Обращение сохранено для специалиста.",
                response_meta=meta, created_at=reply_time,
            ))

    it1, it2 = users["it1@demo.local"], users["it2@demo.local"]
    assignees = {"it1@demo.local": it1.id, "it2@demo.local": it2.id}
    for index, (question, reason, work_status, assignee) in enumerate(ESCALATIONS):
        conversation = conversations[(index * 2) % len(conversations)][0]
        session.add(EscalationORM(
            conversation_id=conversation.id, question=question, reason=reason,
            status=Status.sent, work_status=work_status,
            assigned_to=assignees.get(assignee),
            resolution="Ответ специалиста добавлен в базу знаний." if work_status == "resolved" else "",
            created_at=NOW - timedelta(days=rng.randint(0, 10), hours=rng.randint(0, 20)),
        ))

    await session.commit()


async def main() -> None:
    parser = argparse.ArgumentParser(description="Демо-данные для показов")
    parser.add_argument("--reset", action="store_true", help="удалить прежние демо-данные")
    args = parser.parse_args()

    async with async_session_maker_null_pool() as session:
        if args.reset:
            removed = await reset(session)
            print(f"Удалено демо-записей: {removed}")
        existing = (await session.execute(
            select(UsersORM.id).where(UsersORM.email == "admin@demo.local"))).first()
        if existing:
            print("Демо-данные уже существуют. Сначала выполните --reset.")
            return
        await seed(session)

    print("Демо-данные созданы.")
    print("Вход: admin@demo.local / it1@demo.local / cashier1@demo.local, пароль: Demo1234!")


if __name__ == "__main__":
    asyncio.run(main())
