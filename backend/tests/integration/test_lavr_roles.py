from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from src.api.dependencies import get_notification_provider, get_rag_service
from src.api.v1 import knowledge_assets
from src.ai.onec_assets import IMAGES
from src.config import settings
from src.main import app
from src.schemas.rag import AnswerIllustration, RAGResultSchema, RAGStatus
from tests.fakes.rag import NotFoundFakeRAGService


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


async def test_history_search_feedback_and_assignment(local_demo):
    from io import BytesIO
    from openpyxl import load_workbook

    client = local_demo
    await sign_up(client, "user")
    owner = dict(client.cookies)
    cid = (await client.post("/api/v1/conversations")).json()["id"]
    reply = await client.post("/api/v1/chat/messages", json={
        "conversation_id": cid, "message": "Проверка остатков товара 100%",
    })
    assert reply.status_code == 200, reply.text
    mid = reply.json()["message_id"]
    history_url = "/api/v1/conversations/search"
    search = {"query": "ОСТАТКОВ", "conversation_ids": [cid]}
    assert (await client.post(history_url, json=search)).json() == [cid]
    assert (await client.post(history_url, json={**search, "query": "100%"})).json() == [cid]
    assert (await client.post(history_url, json={**search, "query": "_"})).json() == []
    feedback = f"/api/v1/conversations/{cid}/messages/{mid}/feedback"
    assert (await client.put(feedback, json={"rating": "up"})).json() == {"rating": "up"}
    assert (await client.put(feedback, json={"rating": None})).json() == {"rating": None}
    assert (await client.put(feedback, json={"rating": "down"})).json() == {"rating": "down"}
    history = (await client.get(f"/api/v1/conversations/{cid}/messages")).json()
    assert history[-1]["response_meta"]["feedback"]["rating"] == "down"
    user_mid = history[0]["id"]
    assert (await client.put(f"/api/v1/conversations/{cid}/messages/{user_mid}/feedback",
                             json={"rating": "up"})).status_code == 404
    assert (await client.get("/api/v1/admin/analytics/export")).status_code == 403

    client.cookies.clear()
    assert (await client.post(history_url, json=search)).json() == []
    assert (await client.put(feedback, json={"rating": "up"})).status_code in (401, 403)
    staff = await sign_up(client, "it")
    assert (await client.put(feedback, json={"rating": "up"})).status_code == 404
    assigned = "/api/v1/admin/escalations?assigned_to_me=true"
    assert (await client.get(assigned)).json()["total"] == 0
    all_tickets = (await client.get("/api/v1/admin/escalations")).json()
    ticket_id = all_tickets["items"][0]["id"]
    updated = await client.patch(f"/api/v1/admin/escalations/{ticket_id}", json={
        "assigned_to": staff["id"], "work_status": "in_progress",
    })
    assert updated.status_code == 200, updated.text
    assert (await client.get(assigned)).json()["total"] == 1
    assert (await client.get(assigned + "&work_status=new")).json()["total"] == 0
    assert (await client.get("/api/v1/admin/analytics/export")).status_code == 403

    await sign_up(client, "admin")
    assert (await client.post(history_url, json=search)).json() == []
    assert (await client.put(feedback, json={"rating": "up"})).status_code == 404
    dashboard = await client.get("/api/v1/admin/analytics/dashboard?days=7")
    assert dashboard.status_code == 200, dashboard.text
    assert dashboard.json()["feedback"]["negative"] == 1
    assert dashboard.json()["feedback"]["positive"] == 0
    assert dashboard.json()["feedback"]["negative_answers"][0]["id"] == mid
    export = await client.get("/api/v1/admin/analytics/export?days=7")
    assert export.status_code == 200, export.text[:300]
    book = load_workbook(BytesIO(export.content))
    assert "Отрицательные оценки" in book.sheetnames
    rows = list(book["Отрицательные оценки"].values)
    assert rows[1][rows[0].index("question")] == "Проверка остатков товара 100%"


async def test_document_title_search_with_pagination_and_archive(local_demo):
    from sqlalchemy import delete
    from src.models.documents import DocumentORM
    from tests.conftest import test_session_maker

    client = local_demo
    await sign_up(client, "admin")
    marker = str(uuid4())
    ids = []
    try:
        async with test_session_maker() as session:
            for index, archived in enumerate([False, False, True]):
                doc = DocumentORM(
                    title=f"Остатки {marker} {index}", content="Текст",
                    source_type="manual", source_url=f"https://example.com/{marker}/{index}",
                    checksum=str(index) * 64, is_archived=archived,
                )
                session.add(doc)
                await session.flush()
                ids.append(doc.id)
            await session.commit()
        endpoint = "/api/v1/admin/documents"
        params = {"q": f"ОСТАТКИ {marker}", "limit": 1}
        first = (await client.get(endpoint, params=params)).json()
        second = (await client.get(endpoint, params={**params, "offset": 1})).json()
        archived = (await client.get(endpoint, params={**params, "archived": True})).json()
        assert first["total"] == second["total"] == 2
        assert first["items"][0]["id"] != second["items"][0]["id"]
        assert archived["total"] == 1
        assert archived["items"][0]["id"] == str(ids[2])
        assert (await client.get(endpoint, params={"q": marker + "%"})).json()["total"] == 0
    finally:
        async with test_session_maker() as session:
            await session.execute(delete(DocumentORM).where(DocumentORM.id.in_(ids)))
            await session.commit()
