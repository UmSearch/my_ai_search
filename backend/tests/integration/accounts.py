from sqlalchemy import text

from tests.conftest import test_session_maker as session_maker


async def account(client, email="cashier@example.com", role="kassir"):
    password = "Example-password-123"
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "role": "kassir"},
    )
    assert response.status_code == 200, response.text
    response = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert response.status_code == 200, response.text
    user = (await client.get("/api/v1/auth/me")).json()
    if role != "kassir":
        async with session_maker() as session:
            await session.execute(
                text("UPDATE users SET role=CAST(:role AS userrole) WHERE id=:id"),
                {"id": user["id"], "role": role},
            )
            await session.commit()
        assert (await client.get("/api/v1/auth/me")).status_code == 401
        response = await client.post(
            "/api/v1/auth/login", json={"email": email, "password": password}
        )
        assert response.status_code == 200
        user = (await client.get("/api/v1/auth/me")).json()
        assert user["role"] == role
    return user
