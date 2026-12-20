"""Routed public reads against isolated PostgreSQL, counting real adapter calls."""
from unittest.mock import AsyncMock

import pytest

from api.middleware import cache
from api.schemas.analytics import ActivityAnalytics, PlatformOverview, TopicAnalytics
from api.schemas.common import APIResponse, PaginatedResponse
from api.schemas.leaderboard import LeaderboardResponse
from api.schemas.users import UserBase
from db import database as db
from tests.test_account_boundaries import seed, sign_in

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("separate_accounts")]
BOARD = APIResponse[LeaderboardResponse]
CASES = [
    ("/users", "get_all_active_users", PaginatedResponse[UserBase],
     ["?per_page=1", "?per_page=1&page=2"]),
    ("/leaderboard", "get_leaderboard_data", BOARD, ["?limit=1", "?limit=1&sort_by=days"]),
    ("/leaderboard/streaks", "get_leaderboard_data", BOARD, ["?limit=1"]),
    ("/leaderboard/consistency", "get_leaderboard_data", BOARD, ["?limit=1"]),
    ("/analytics/overview", "get_leaderboard_data", APIResponse[PlatformOverview], []),
    ("/analytics/topics", "get_all_progress_topics", APIResponse[TopicAnalytics], ["?limit=1"]),
    ("/analytics/activity", "get_activity_trend_bulk", APIResponse[ActivityAnalytics],
     ["?period=7d", "?period=all"]),
]


@pytest.mark.parametrize("path,method,schema,queries", CASES)
async def test_public_reads(client, monkeypatch, path, method, schema, queries):
    a, b, _, _ = await seed(6)
    for uid in (a, b):
        await db.update_streak(uid, 1, 2, None)
    clock = 1000
    monkeypatch.setattr(cache, "monotonic", lambda: clock)
    calls = AsyncMock(wraps=getattr(db, method))
    monkeypatch.setattr(db, method, calls)

    async def read(query=""):
        response = await client.get(path + query)
        assert response.status_code == 200, response.text
        assert "owner@example.invalid" not in response.text
        assert "private fixture" not in response.text
        schema.model_validate(response.json())
        return response

    cold = await read()
    assert calls.await_count == 1
    clock += 59
    for _ in range(2):
        hit = await read()
        assert hit.json() == cold.json()
        assert hit.headers["age"] == "59"
        assert hit.headers["cache-control"] == "public, max-age=60"
        assert {"cookie", "authorization"} <= {
            v.strip().lower() for v in hit.headers["vary"].split(",")
        }
    assert calls.await_count == 1
    for n, query in enumerate(queries, 2):
        changed = await read(query)
        assert (await read(query)).json() == changed.json()
        assert calls.await_count == n
        data = changed.json()["data"]
        if path == "/users":
            assert len(data) == 1 and data[0]["email"] is None
            assert changed.json()["pagination"]["page"] == n - 1
        if path.startswith("/leaderboard"):
            assert len(data["entries"]) == 1
            assert data["sort_by"] == ("days" if n == 3 else
                                       "consistency" if path.endswith("consistency") else "streak")
        if path == "/analytics/activity":
            assert data["period"] == query.split("=")[1]

    for mode in ("cookie", "bearer"):
        sign_in(client, mode, b)
        before = calls.await_count
        for _ in range(2):
            private = await read()
            assert private.headers["cache-control"] == "private, no-store"
            assert "age" not in private.headers
        assert calls.await_count == before + 2
    sign_in(client, "cookie", None)
    assert (await read()).json() == cold.json()
    assert calls.await_count == before + 2
    clock += 1
    assert "age" not in (await read()).headers
    assert calls.await_count == before + 3


async def test_leaderboard_aliases_and_validation(client, monkeypatch):
    calls = AsyncMock(wraps=db.get_leaderboard_data)
    monkeypatch.setattr(db, "get_leaderboard_data", calls)
    first = await client.get("/leaderboard")
    alias = await client.get("/leaderboard/?limit=25&sort_by=streak")
    assert first.status_code == alias.status_code == 200
    assert BOARD.model_validate(first.json()) == BOARD.model_validate(alias.json())
    assert (await client.get("/leaderboard?limit=0")).status_code == 422
    assert calls.await_count == 1
    for name, sort in (("streaks", "streak"), ("consistency", "consistency")):
        response = await client.get("/leaderboard/" + name)
        assert response.json()["data"]["sort_by"] == sort
    assert calls.await_count == 3


async def test_owner_profile_and_private_activity_stay_uncached(client, monkeypatch):
    a, b, alias, _ = await seed(7)
    settings = AsyncMock(wraps=db.get_user_settings)
    monkeypatch.setattr(db, "get_user_settings", settings)
    sign_in(client, "cookie", b)
    for email in ("owner@example.invalid", "changed@example.invalid"):
        await db.update_user_email(b, email)
        profile = await client.get(f"/users/{alias}")
        assert profile.json()["data"]["email"] == email
        assert "no-store" in profile.headers["cache-control"]
    assert settings.await_count == 2
    assert "private fixture" in (await client.get(f"/users/{b}/activity")).text
    for viewer, status in ((a, 403), (None, 401)):
        sign_in(client, "cookie", viewer)
        assert (await client.get(f"/users/{alias}")).json()["data"]["email"] is None
        assert (await client.get(f"/users/{b}/activity")).status_code == status


async def test_failed_read_is_not_cached_and_auth_cannot_prime_cache(client, monkeypatch):
    a, _, _, _ = await seed(8)
    original = db.get_all_active_users
    calls = 0

    async def read():
        nonlocal calls
        calls += 1
        if calls == 2:
            raise db.DatabaseUnavailable("temporary fixture failure")
        return await original()

    monkeypatch.setattr(db, "get_all_active_users", read)
    sign_in(client, "cookie", a)
    assert (await client.get("/users")).status_code == 200
    sign_in(client, "cookie", None)
    assert (await client.get("/users")).status_code == 503
    for _ in range(2):
        assert (await client.get("/users")).status_code == 200
    assert calls == 3


async def test_concurrent_public_landing_reads(client, monkeypatch):
    import asyncio
    a, _, _, _ = await seed(9)
    await db.update_streak(a, 1, 2, None)
    original = db.get_leaderboard_data

    async def fetch():
        await asyncio.sleep(0.02)
        return await original()

    calls = AsyncMock(side_effect=fetch)
    monkeypatch.setattr(db, "get_leaderboard_data", calls)

    async def landing():
        overview, board = await asyncio.gather(client.get("/analytics/overview"),
                                               client.get("/leaderboard?sort_by=streak&limit=5"))
        assert overview.json()["data"]["active_users"] == 1
        assert board.json()["data"]["entries"][0]["user_id"] == str(a)
    await landing()
    await landing()
    assert calls.await_count == 1
    sign_in(client, "bearer", a)
    await landing()
    assert calls.await_count == 3
