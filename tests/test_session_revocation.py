"""Synthetic signed sessions only, isolated PostgreSQL revocation storage."""
import time
from unittest.mock import AsyncMock

from jose import jwt
import pytest

import config
from api.middleware.auth import ALGORITHM, create_session_token
from db import database as db

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("separate_accounts")]
UID = "798000000000000001"


def legacy(offset=0, ttl=600):
    now = int(time.time())
    return jwt.encode({"sub": UID, "username": "fixture", "iat": now + offset,
                       "exp": now + ttl}, config.SESSION_SECRET, algorithm=ALGORITHM)


def present(client, token, mode):
    client.cookies.clear()
    client.headers.pop("Authorization", None)
    if mode == "cookie":
        client.cookies.set("dsa_session", token)
    else:
        client.headers["Authorization"] = "Bearer " + token


def keys():
    with db.db_manager.get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT jti FROM revoked_tokens")
        return [row[0] for row in cur.fetchall()]


@pytest.mark.parametrize("mode", ["cookie", "bearer"])
@pytest.mark.parametrize("old", [False, True])
async def test_one_session_only_and_repeated_logout(client, mode, old, monkeypatch):
    await db.register_user(int(UID), "fixture", srs_enrolled=True)
    monkeypatch.setattr(config, "ADMIN_DISCORD_ID", UID)
    first = legacy() if old else create_session_token({"id": UID})
    other = legacy(-10) if old else create_session_token({"id": UID})
    assert first != other
    present(client, first, mode)
    assert (await client.get("/auth/me")).status_code == 200
    for _ in range(2):
        present(client, first, mode)
        response = await client.post("/auth/logout")
        assert response.status_code == 200 and response.json()["success"]
        assert "no-store" in response.headers["cache-control"]
        assert "Max-Age=0" in response.headers["set-cookie"]
    stored = keys()
    assert len(stored) == 1 and first not in stored and UID not in stored[0]
    assert stored[0].startswith("legacy:") == old
    for via in ("cookie", "bearer"):
        present(client, first, via)
        for path in ("/auth/me", f"/users/{UID}/heatmap", "/progress/revision/due"):
            assert (await client.get(path)).status_code == 401
        assert (await client.post("/progress/rest")).status_code == 401
        assert (await client.get("/admin/users")).status_code == 403
        present(client, other, via)
        assert (await client.get("/auth/me")).status_code == 200
        assert (await client.get(f"/users/{UID}/heatmap")).status_code == 200


async def test_expired_invalid_and_absent_logout(client):
    for token in (legacy(ttl=-60), "invalid", ""):
        present(client, token, "cookie")
        assert (await client.get("/auth/me")).status_code == 401
        assert (await client.post("/auth/logout")).status_code == 200
    assert not keys()


async def test_cookie_precedence(client):
    cookie, bearer = (create_session_token({"id": UID}) for _ in range(2))
    present(client, bearer, "bearer")
    client.cookies.set("dsa_session", cookie)
    assert (await client.post("/auth/logout")).status_code == 200
    present(client, bearer, "bearer")
    assert (await client.get("/auth/me")).status_code == 200
    present(client, cookie, "cookie")
    assert (await client.get("/auth/me")).status_code == 401


async def test_outage_neither_grants_access_nor_clears_credentials(client, monkeypatch):
    token = create_session_token({"id": UID})
    present(client, token, "cookie")
    with monkeypatch.context() as patch:
        for name in ("is_session_revoked", "revoke_session"):
            patch.setattr(db, name, AsyncMock(side_effect=db.DatabaseUnavailable()))
        for method, path in (("GET", "/auth/me"), ("GET", f"/users/{UID}/heatmap"),
                             ("POST", "/auth/logout")):
            response = await client.request(method, path)
            assert response.status_code == 503
            assert "set-cookie" not in response.headers
            assert "no-store" in response.headers["cache-control"]
    assert keys() == []
    assert (await client.get("/auth/me")).status_code == 200
    original = db.revoke_session

    async def lost_response(key):
        await original(key)
        raise db.DatabaseUnavailable()

    with monkeypatch.context() as patch:
        patch.setattr(db, "revoke_session", lost_response)
        assert (await client.post("/auth/logout")).status_code == 503
    assert (await client.get("/auth/me")).status_code == 401
    assert (await client.post("/auth/logout")).status_code == 200
    assert len(keys()) == 1
