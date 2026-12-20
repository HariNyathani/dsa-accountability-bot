from unittest.mock import AsyncMock

import pytest

from api.middleware.auth import create_session_token
from db import database

OWNER = "123456789012345678"


@pytest.mark.parametrize("mobile", [False, True])
async def test_session_without_profile_lookup(client, monkeypatch, mobile):
    lookup = AsyncMock(side_effect=database.DatabaseUnavailable)
    monkeypatch.setattr(database, "get_user", lookup)
    token = create_session_token({"id": OWNER, "username": "TestUser"})
    if mobile:
        client.headers["Authorization"] = "Bearer " + token
    else:
        client.cookies.set("dsa_session", token)
    for _ in range(5):
        response = await client.get("/auth/me")
        assert response.status_code == 200
        assert response.json()["user"]["id"] == OWNER
        assert "no-store" in response.headers["cache-control"]
    lookup.assert_not_called()


@pytest.mark.parametrize("path", [
    "/users/{}/heatmap", "/users/{}/stats", "/users/{}/topics",
    "/users/{}/streak", "/users/{}/activity", "/users/{}/difficulty",
    "/users/{}/dashboard-aggregate", "/summaries/{}", "/weekly-report/{}",
])
async def test_private_progress(seeded_client, path, monkeypatch):
    client = seeded_client
    assert (await client.get(path.format(OWNER))).status_code == 401
    monkeypatch.setattr(database, "get_user_by_username",
                        AsyncMock(return_value={"user_id": int(OWNER)}))
    client.cookies.set("dsa_session", create_session_token({"id": "999999999999999999"}))
    for identifier in (OWNER, "test_handle"):
        assert (await client.get(path.format(identifier))).status_code == 403
    client.cookies.set("dsa_session", create_session_token({"id": OWNER}))
    response = await client.get(path.format("test_handle"))
    assert response.status_code == 200
    assert "no-store" in response.headers["cache-control"]


async def test_heatmap_unavailable_recovers(seeded_client, monkeypatch):
    seeded_client.cookies.set("dsa_session", create_session_token({"id": OWNER}))
    with monkeypatch.context() as patch:
        patch.setattr(database, "get_user_heatmap", AsyncMock(side_effect=database.DatabaseUnavailable))
        response = await seeded_client.get(f"/users/{OWNER}/heatmap")
        assert response.status_code == 503
        assert response.json()["error"] == "Database temporarily unavailable"
    assert (await seeded_client.get(f"/users/{OWNER}/heatmap")).status_code == 200


async def test_invalid_session(client):
    client.cookies.set("dsa_session", "invalid")
    assert (await client.get("/auth/me")).status_code == 401


async def test_directory_redacts_email(seeded_client):
    await database.update_user_email(int(OWNER), "synthetic@example.invalid")
    directory = await seeded_client.get("/users")
    assert directory.status_code == 200
    assert all(not row.get("email") for row in directory.json()["data"])
    assert "synthetic@example.invalid" not in directory.text
