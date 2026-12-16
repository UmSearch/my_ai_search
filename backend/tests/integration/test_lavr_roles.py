from datetime import datetime, timedelta, timezone
from io import BytesIO
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from openpyxl import load_workbook
from sqlalchemy import delete, update

from src.api.dependencies import get_notification_provider, get_rag_service
from src.api.v1 import knowledge_assets
from src.ai.onec_assets import IMAGES
from src.config import settings
from src.main import app
from src.schemas.rag import AnswerIllustration, RAGResultSchema, RAGStatus
from src.models.conversations import ConversationORM
from src.models.document_chunk import DocumentChunkORM
from src.models.documents import DocumentORM
from src.models.message_sources import MessageSourceORM
from src.models.messages import MessageORM
from tests.conftest import test_session_maker as session_maker
from tests.fakes.rag import AnsweredFakeRAGService, NotFoundFakeRAGService


@pytest.fixture
def local_demo(client, monkeypatch):
    client.headers["host"] = "localhost"
    monkeypatch.setattr(settings, "BIND_ADDRESS", "127.0.0.1")
    monkeypatch.setattr(settings, "DEMO_ROLE_REGISTRATION", True)
    monkeypatch.setattr(settings, "ENABLE_DIAGNOSTICS", False)
    app.dependency_overrides[get_notification_provider] = lambda: None
    app.dependency_overrides[get_rag_service] = NotFoundFakeRAGService
    return client


async def sign_up(client, role):
    login = {"email": f"{role}@example.com", "password": "Example-password-123"}
    response = await client.post("/api/v1/auth/register", json={**login, "role": role})
    assert response.status_code == 200
    assert (await client.post("/api/v1/auth/login", json=login)).status_code == 200
    return (await client.get("/api/v1/auth/me")).json()


@pytest.mark.parametrize(
    "enabled,bind,host",
    [(False, "127.0.0.1", "localhost"), (True, "0.0.0.0", "localhost"), (True, "127.0.0.1", "other.example")],
)
async def test_staff_self_registration_requires_local_demo(local_demo, monkeypatch, enabled, bind, host):
    client = local_demo
    monkeypatch.setattr(settings, "BIND_ADDRESS", bind)
    monkeypatch.setattr(settings, "DEMO_ROLE_REGISTRATION", enabled)
    client.headers["host"] = host
    assert (await client.get("/api/v1/auth/registration-roles")).json() == ["user"]
    for role in ("it", "admin"):
        response = await client.post("/api/v1/auth/register", json={
            "email": f"{role}@example.com", "password": "Example-password-123", "role": role,
        })
        assert response.status_code == 403
    assert (await sign_up(client, "kassir"))["role"] == "user"


async def test_answer_image_history_and_access(local_demo, monkeypatch, tmp_path):
    client = local_demo
    await sign_up(client, "user")
    owner = dict(client.cookies)
    cid = (await client.post("/api/v1/conversations")).json()["id"]
    filename = "a" * 64 + ".png"
    monkeypatch.setattr(knowledge_assets, "DATA", tmp_path)
    directory = tmp_path / IMAGES
    directory.mkdir(parents=True)
    (directory / filename).write_bytes(b"image")
    other = "b" * 64 + ".png"
    (directory / other).write_bytes(b"another image")

    rag = AsyncMock()
    rag.answer.return_value = RAGResultSchema(
        status=RAGStatus.ANSWERED, answer="Снимите флаг «Только склад».",
        illustrations=[AnswerIllustration(filename=filename, caption="Остатки", line_index=0)],
    )
    app.dependency_overrides[get_rag_service] = lambda: rag
    body = {"conversation_id": cid, "message": "Как увидеть все склады?", "request_id": str(uuid4())}
    reply = (await client.post("/api/v1/chat/messages", json=body)).json()
    assert reply["illustrations"][0]["filename"] == filename
    assert (await client.post("/api/v1/chat/messages", json=body)).json() == reply
    rag.answer.assert_awaited_once()
    history = (await client.get(f"/api/v1/conversations/{cid}/messages")).json()
    assert history[-1]["response_meta"]["reply"]["illustrations"] == reply["illustrations"]

    base = f"/api/v1/knowledge-assets/answers/{reply['message_id']}/"
    assert (await client.get(base + filename)).content == b"image"
    assert (await client.get(base + other)).status_code == 404
    client.cookies.clear()
    assert (await client.get(base + filename)).status_code == 404
    await sign_up(client, "it")
    staff = dict(client.cookies)
    assert (await client.get(base + filename)).status_code == 404

    client.cookies.clear()
    client.cookies.update(owner)
    rag.answer.return_value = RAGResultSchema(status=RAGStatus.NOT_FOUND, answer=None)
    ticket = await client.post("/api/v1/chat/messages", json={"conversation_id": cid, "message": "Другой вопрос"})
    assert ticket.json()["illustrations"] == []
    client.cookies.clear()
    client.cookies.update(staff)
    assert (await client.get(base + filename)).content == b"image"
    (directory / filename).unlink()
    assert (await client.get(base + filename)).status_code == 404


async def test_lavr_search_ticket_and_staff_access(local_demo):
    client = local_demo
    assert (await client.get("/api/v1/auth/registration-roles")).json() == ["user", "it", "admin"]
    assert (await sign_up(client, "user"))["role"] == "user"
    owner = dict(client.cookies)
    assert (await client.get("/api/v1/admin/escalations")).status_code == 403
    assert (await client.post("/api/v1/support/sessions")).status_code == 404
    cid = (await client.post("/api/v1/conversations")).json()["id"]
    body = {"conversation_id": cid, "message": "Не печатается чек"}
    reply = (await client.post("/api/v1/chat/messages", json=body)).json()
    assert reply["status"] == "not_found" and not reply["choices"]
    tickets = (await client.get("/api/v1/conversations/my-escalations")).json()
    assert len(tickets) == 1
    ticket = f"/api/v1/admin/escalations/{tickets[0]['id']}"

    it = await sign_up(client, "it")
    assert it["role"] == "it"
    assert (await client.post("/api/v1/conversations")).status_code == 403
    assert (await client.post("/api/v1/chat/messages", json=body)).status_code == 403
    assert (await client.get("/api/v1/admin/users")).status_code == 403
    assert (await client.get("/api/v1/admin/analytics/unanswered-clusters")).status_code == 403
    assert (await client.get(f"/api/v1/admin/conversations/{cid}/messages")).status_code == 403
    assert (await client.get(ticket + "/messages")).json()["total"] == 2
    result = await client.patch(ticket, json={
        "assigned_to": it["id"], "work_status": "resolved", "resolution": "Вопрос решён.",
    })
    assert result.status_code == 200

    assert (await sign_up(client, "admin"))["role"] == "admin"
    assert (await client.get("/api/v1/admin/users")).status_code == 200
    client.cookies.clear()
    client.cookies.update(owner)
    tickets = (await client.get("/api/v1/conversations/my-escalations")).json()
    assert tickets[0]["resolution"] == "Вопрос решён."


async def ask(client, cid, message):
    reply = await client.post("/api/v1/chat/messages", json={"conversation_id": cid, "message": message})
    assert reply.status_code == 200
    return reply.json()["message_id"]


async def test_search_scopes_and_feedback_access(local_demo):
    client = local_demo
    app.dependency_overrides[get_rag_service] = AnsweredFakeRAGService
    conversations = "/api/v1/conversations"
    search = conversations + "/search"
    guest = (await client.post(conversations)).json()["id"]
    gid = await ask(client, guest, "Остатки 10%_")
    guest_vote = f"{conversations}/{guest}/messages/{gid}/feedback"
    assert (await client.put(guest_vote, json={"helpful": True})).status_code == 200
    assert not (await client.post(search, json={"query": "остатки"})).json()["items"]

    await sign_up(client, "user")
    cid = (await client.post(conversations)).json()["id"]
    mid = await ask(client, cid, "Остатки 10%_")
    await ask(client, cid, "Разрешения")
    body = {"query": "  ДОКУМЕНТАЦИИ ", "guest_ids": [guest, cid], "limit": 1}
    first = (await client.post(search, json=body)).json()
    second = (await client.post(search, json={**body, "offset": 1})).json()
    assert first["has_more"] and not second["has_more"]
    assert second["items"][0]["message_id"] == mid
    assert "документации" in second["items"][0]["excerpt"]
    match = (await client.post(search, json={"query": "%_"})).json()["items"]
    assert len(match) == 1 and match[0]["conversation_id"] == cid
    assert (await client.post(search, json={"query": "  "})).status_code == 422

    messages = f"{conversations}/{cid}/messages"
    url = f"{messages}/{mid}/feedback"
    down = {"helpful": False}
    assert (await client.put(f"{messages}/{match[0]['message_id']}/feedback", json=down)).status_code == 404
    assert (await client.put(f"{messages}/{gid}/feedback", json=down)).status_code == 404
    assert (await client.put(guest_vote, json=down)).status_code == 404
    assert (await client.put(url, json={"helpful": 1})).status_code == 422
    for value in [False, False, True, None]:
        saved = await client.put(url, json={"helpful": value})
        assert saved.status_code == 200
        assert (await client.get(messages)).json()[1]["helpful"] is value

    client.cookies.clear()
    assert (await client.put(url, json=down)).status_code == 404
    results = (await client.post(search, json=body)).json()
    assert results["items"][0]["message_id"] == gid and not results["has_more"]
    await sign_up(client, "admin")
    assert not (await client.post(search, json=body)).json()["items"]
    assert (await client.put(url, json=down)).status_code == 404


async def test_negative_feedback_period_permissions_and_excel(local_demo):
    client = local_demo
    app.dependency_overrides[get_rag_service] = AnsweredFakeRAGService
    await sign_up(client, "user")
    cid = (await client.post("/api/v1/conversations")).json()["id"]
    for question, vote in [("Архив", False), ("=1+1", False), ("Склад", True), ("Цены", False)]:
        mid = await ask(client, cid, question)
        url = f"/api/v1/conversations/{cid}/messages/{mid}/feedback"
        assert (await client.put(url, json={"helpful": vote})).status_code == 200
        if question == "Архив":
            async with session_maker() as session:
                await session.execute(update(MessageORM).where(MessageORM.id == mid).values(
                    rated_at=datetime.now(timezone.utc) - timedelta(days=4)
                ))
                await session.commit()
            assert (await client.put(url, json={"helpful": vote})).status_code == 200

    base = "/api/v1/admin/analytics/"
    for role in ["user", "it"]:
        if role == "it":
            await sign_up(client, role)
        for endpoint in ("feedback", "export"):
            assert (await client.get(base + endpoint)).status_code == 403

    await sign_up(client, "admin")
    page = (await client.get(base + "feedback?days=1&limit=1&offset=1")).json()
    assert page["total"] == 2 and page["positive"] == 1
    assert len(page["items"]) == 1 and page["items"][0]["question"] == "=1+1"
    assert (await client.get(base + "feedback?days=7")).json()["total"] == 3
    assert (await client.get(base + "export?days=0")).status_code == 422
    report = await client.get(base + "export?days=1")
    assert report.status_code == 200 and "xlsx" in report.headers["content-disposition"]
    book = load_workbook(BytesIO(report.content))
    negatives = book["Отрицательные оценки"]
    assert negatives.max_row == 3
    assert negatives["B3"].value == "=1+1" and negatives["B3"].data_type == "s"
    assert negatives["C3"].value == "Тестовый ответ из документации."
    assert book["Нагрузка"].max_row == 25
    assert dict(list(book["Сводка"].values)[1:])["Отрицательные оценки за период"] == 2


async def test_my_assignments_combine_with_status(local_demo):
    client = local_demo
    cid = (await client.post("/api/v1/conversations")).json()["id"]
    await ask(client, cid, "Первый вопрос")
    await ask(client, cid, "Второй вопрос")
    it = await sign_up(client, "it")
    url = "/api/v1/admin/escalations"
    items = (await client.get(url)).json()["items"]
    assert len(items) == 2
    mine = url + "?assigned_to_me=true"
    assert (await client.get(mine)).json()["total"] == 0
    result = await client.patch(url + "/" + items[0]["id"], json={
        "assigned_to": it["id"], "work_status": "in_progress",
    })
    assert result.status_code == 200
    assert (await client.get(mine + "&work_status=new")).json()["total"] == 0
    page = (await client.get(mine + "&work_status=in_progress")).json()
    assert page["total"] == 1 and page["items"][0]["id"] == items[0]["id"]
    await sign_up(client, "admin")
    assert (await client.get(mine)).json()["total"] == 0


async def test_document_title_search_before_pagination(local_demo):
    client = local_demo
    await sign_up(client, "admin")
    token = str(uuid4())
    docs = [
        DocumentORM(title=title, is_archived=archived, source_type="manual",
                    source_url=f"https://example.com/{token}/{n}", checksum=uuid4().hex, content=token)
        for n, (title, archived) in enumerate([
            (f"{token} Заказ %_1", False), (f"{token} Заказ %_2", False),
            (f"{token} Заказ 123", False), (f"{token} Заказ %_3", True), ("Другой", False),
        ])
    ]
    async with session_maker() as session:
        session.add_all(docs)
        await session.commit()
        try:
            params = {"q": f"  {token} заказ %_  ", "limit": 1, "offset": 1}
            url = "/api/v1/admin/documents"
            page = (await client.get(url, params=params)).json()
            assert page["total"] == 2 and len(page["items"]) == 1
            params.update(archived=True, offset=0)
            archived = (await client.get(url, params=params)).json()
            assert archived["total"] == 1 and archived["items"][0]["title"].endswith("%_3")
        finally:
            await session.execute(delete(DocumentORM).where(DocumentORM.id.in_([d.id for d in docs])))
            await session.commit()


async def test_history_sync_and_ticket_retention(local_demo):
    client = local_demo
    base = "/api/v1/conversations"
    assert (await client.get(base)).status_code == 401
    await sign_up(client, "user")
    owner = dict(client.cookies)
    cid = (await client.post(base)).json()["id"]
    url = f"{base}/{cid}"
    assert (await client.get(base)).json()[0]["last_message_id"] is None
    await ask(client, cid, "Как   настроить   склады?")
    mid = await ask(client, cid, "Дополнительный вопрос")
    items = (await client.get(base)).json()
    assert len(items) == 1 and items[0]["title"] == "Как настроить склады?"
    assert items[0]["last_message_id"] == mid and items[0]["preview"]
    tickets = (await client.get(base + "/my-escalations")).json()
    assert tickets
    admin = await sign_up(client, "admin")
    assert admin["role"] == "admin" and not (await client.get(base)).json()
    assert (await client.delete(url)).status_code == 404
    await sign_up(client, "it")
    staff = dict(client.cookies)
    assert (await client.get(base)).status_code == 403
    assert (await client.delete(url)).status_code == 403
    client.cookies.clear()
    assert (await client.delete(url)).status_code == 404
    client.cookies.update(owner)
    assert (await client.delete(url)).status_code == 204
    assert (await client.delete(url)).status_code == 404
    assert not (await client.get(base)).json()
    assert (await client.get(url + "/messages")).status_code == 404
    assert not (await client.post(base + "/search", json={"query": "склады"})).json()["items"]
    assert (await client.get(base + "/my-escalations")).json() == tickets
    client.cookies.clear()
    client.cookies.update(staff)
    history = await client.get(f"/api/v1/admin/escalations/{tickets[0]['id']}/messages")
    assert history.json()["total"] == 4


async def test_delete_guest_chat_with_sources(local_demo):
    client = local_demo
    app.dependency_overrides[get_rag_service] = AnsweredFakeRAGService
    base = "/api/v1/conversations"
    cid = (await client.post(base)).json()["id"]
    mid = await ask(client, cid, "Документы")
    doc = DocumentORM(title="Тест", source_type="manual", source_url=f"https://example.org/{uuid4()}",
                      content="Тест", checksum=uuid4().hex)
    async with session_maker() as session:
        session.add(doc)
        await session.flush()
        chunk = DocumentChunkORM(document_id=doc.id, chunk_index=0, content="Тест", embedding=[0.1] * 1024)
        session.add(chunk)
        await session.flush()
        source = MessageSourceORM(message_id=mid, chunk_id=chunk.id, relevance_score=0.9)
        session.add(source)
        await session.commit()
        try:
            assert (await client.delete(f"{base}/{cid}")).status_code == 204
            assert await session.get(ConversationORM, cid) is None
            assert await session.get(MessageORM, mid) is None
            assert await session.get(MessageSourceORM, source.id, populate_existing=True) is None
            assert await session.get(DocumentChunkORM, chunk.id, populate_existing=True)
        finally:
            await session.execute(delete(MessageSourceORM).where(MessageSourceORM.chunk_id == chunk.id))
            await session.delete(chunk)
            await session.flush()
            await session.delete(doc)
            await session.commit()


async def test_gap_spam_filter_and_dismissal(local_demo):
    client = local_demo
    cid = (await client.post("/api/v1/conversations")).json()["id"]
    for q in ("!!", "123456", "аб", "Как списать товар?", "НДС"):
        await ask(client, cid, q)
    base = "/api/v1/admin/analytics"
    dismiss = base + "/unanswered/dismiss"
    body = {"cluster_key": "как списать товар?"}
    await sign_up(client, "it")
    assert (await client.post(dismiss, json=body)).status_code == 403
    await sign_up(client, "admin")
    clusters = (await client.get(base + "/unanswered-clusters")).json()
    assert {r["question"] for r in clusters["items"]} == {"Как списать товар?", "НДС"}
    assert (await client.post(dismiss, json=body)).status_code == 204
    assert (await client.post(dismiss, json=body)).status_code == 409
    assert (await client.get(base + "/overview")).json()["open_clusters_count"] == 1
    assert (await client.get("/api/v1/admin/unanswered")).json()["total"] == 1
    assert (await client.get(base + "/dashboard")).json()["top_gaps"][0]["question"] == "НДС"
