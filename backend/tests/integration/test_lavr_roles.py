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
