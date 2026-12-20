"""ASGI and Discord entry points, using only conftest's disposable PostgreSQL."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from api.middleware.auth import create_session_token
from db import database as db
from handlers.message_handler import handle_message
from utils.time_utils import today_str

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("separate_accounts")]
UID = 721000000000000001
REVIEW = {"problem_id": 101, "confidence": 4}
PLATFORM = {"platform": "leetcode", "problem_identifier": "#101", "confidence": 4}


def done(count=1):
    return {"intent_type": "done", "topics": [{"canonical_topic": "Arrays", "question_count": count}]}


async def setup_user(client):
    await db.register_user(UID, "test", srs_enrolled=True)
    client.headers["Authorization"] = "Bearer " + create_session_token({"id": str(UID)})
    with db.db_manager.get_connection() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO leetcode_problems VALUES
            (101,'Fixture','fixture','Easy','["Arrays"]')""")
        cur.execute("""INSERT INTO codeforces_problems VALUES
            (4,'A','Watermelon',800,'["math"]')""")


def snapshot():
    with db.db_manager.get_connection() as conn, conn.cursor() as cur:
        result = {}
        for table in ("users", "user_settings", "progress_logs", "daily_status", "streaks", "revision_bank"):
            cur.execute(f"SELECT to_jsonb(t) FROM {table} t WHERE user_id=%s ORDER BY 1", (UID,))
            result[table] = [r[0] for r in cur.fetchall()]
        return result


def fail_after(monkeypatch, name):
    original = getattr(db, name)

    async def fail(*args, **kwargs):
        await original(*args, **kwargs)
        raise RuntimeError("injected after " + name)

    monkeypatch.setattr(db, name, fail)


@pytest.mark.parametrize("path, body, stage", [
    ("", done(), "save_progress_log"),
    ("", done(), "mark_posted"),
    ("", done(), "update_streak"),
    ("", {**done(), "intent_type": "plan"}, "save_progress_log"),
    ("/rest", {}, "mark_posted"),
    ("/platform", PLATFORM, "upsert_revision_bank"),
    ("/revision/review", REVIEW, "upsert_revision_bank"),
    ("/revision/review", REVIEW, "save_progress_log"),
])
async def test_rollback_then_retry(client, monkeypatch, path, body, stage):
    await setup_user(client)
    if path == "/revision/review":
        assert (await client.post("/progress" + path, json=REVIEW)).status_code == 200
    before = snapshot()
    with monkeypatch.context() as scoped:
        fail_after(scoped, stage)
        assert (await client.post("/progress" + path, json=body)).status_code == 500
    assert snapshot() == before
    assert (await client.post("/progress" + path, json=body)).status_code == 200
    after = snapshot()
    assert len(after["progress_logs"]) == len(before["progress_logs"]) + 1
    if path == "/revision/review":
        assert after["revision_bank"][0]["review_count"] == 2
        assert after["daily_status"] == before["daily_status"] == []
        assert after["streaks"] == before["streaks"]
        assert all(log["is_review"] for log in after["progress_logs"])


async def test_concurrent_last_slot(client):
    await setup_user(client)
    assert (await client.post("/progress", json=done(24))).status_code == 200
    requests = [("", done()), ("/platform", PLATFORM),
                ("/platform", {"platform": "codeforces", "problem_identifier": "4A"})]
    results = await asyncio.gather(*(client.post("/progress"+path, json=body) for path, body in requests))
    assert sorted(r.status_code for r in results) == [200, 400, 400]
    assert all("Daily limit" in r.text for r in results if r.status_code == 400)
    assert await db.get_daily_question_count(UID, today_str("Asia/Kolkata")) == 25
    assert len(snapshot()["progress_logs"]) == 2


async def test_repeated_rest_and_independent_identical_solves(client):
    await setup_user(client)
    responses = await asyncio.gather(*(client.post("/progress/rest") for _ in range(2)))
    assert sorted(r.status_code for r in responses) == [200, 400]
    for _ in range(2):
        assert (await client.post("/progress", json=done())).status_code == 200
    assert len(snapshot()["progress_logs"]) == 3
    assert (await db.get_streak(UID))["current_streak"] == 1


async def test_discord_rollback_then_retry(client, monkeypatch):
    await setup_user(client)
    await db.update_user_settings(UID, tracked_channel_id=77)
    message = SimpleNamespace(author=SimpleNamespace(id=UID, bot=False),
                              channel=SimpleNamespace(id=77), content="!qdone Arrays 1",
                              reply=AsyncMock(), add_reaction=AsyncMock())
    before = snapshot()
    with monkeypatch.context() as scoped:
        fail_after(scoped, "update_streak")
        with pytest.raises(RuntimeError, match="injected"):
            await handle_message(message, None)
    assert snapshot() == before
    message.add_reaction.assert_not_called()
    await handle_message(message, None)
    assert len(snapshot()["progress_logs"]) == 1


@pytest.mark.parametrize("path,body", [("", done()), ("/revision/review", REVIEW)])
async def test_lost_commit_response_does_not_automatically_replay(client, monkeypatch, path, body):
    from contextlib import contextmanager
    await setup_user(client)
    original = db.db_manager.get_connection
    committed = False

    @contextmanager
    def lose_response():
        nonlocal committed
        outer = getattr(db.db_manager._submission, "connection", None) is None
        with original() as conn:
            yield conn
            if outer:
                with conn.cursor() as cur:
                    cur.execute("SELECT EXISTS(SELECT 1 FROM progress_logs WHERE user_id=%s)", (UID,))
                    committed = cur.fetchone()[0]
        if outer and committed:
            raise db.DatabaseUnavailable("lost acknowledgment after commit")

    with monkeypatch.context() as scoped:
        scoped.setattr(db.db_manager, "get_connection", lose_response)
        response = await client.post("/progress" + path, json=body)
        assert response.status_code == 500
    assert committed
    saved = snapshot()
    assert len(saved["progress_logs"]) == 1
    if path:
        assert saved["revision_bank"][0]["review_count"] == 1
    # A *new* unkeyed POST is indistinguishable from a deliberate second log.
    assert (await client.post("/progress" + path, json=body)).status_code == 200
    assert len(snapshot()["progress_logs"]) == 2


async def test_first_submission_provisioning_rolls_back(client, monkeypatch):
    client.headers["Authorization"] = "Bearer " + create_session_token({"id": str(UID)})
    before = snapshot()
    fail_after(monkeypatch, "mark_posted")
    assert (await client.post("/progress", json=done())).status_code == 500
    assert snapshot() == before


async def test_invalid_quantity_cannot_reduce_daily_count(client):
    await setup_user(client)
    assert (await client.post("/progress", json=done(-1))).status_code == 422
    assert not snapshot()["progress_logs"]


async def test_platform_review_does_not_advance_streak(client):
    await setup_user(client)
    before = snapshot()
    response = await client.post("/progress/platform", json={
        "platform": "codeforces", "problem_identifier": "4A", "is_review": True,
    })
    assert response.status_code == 200
    saved = snapshot()
    assert saved["progress_logs"][0]["is_review"]
    assert saved["streaks"] == before["streaks"]
    assert saved["daily_status"] == []
    assert saved["revision_bank"] == []


async def test_postgres_error_after_backdated_streak_update(client, monkeypatch):
    from datetime import timedelta
    from utils.time_utils import parse_date

    await setup_user(client)
    today = parse_date(today_str("Asia/Kolkata"))
    body = {**done(), "target_date": (today - timedelta(days=1)).isoformat()}
    before = snapshot()
    original = db.update_streak

    async def database_fault(*args, **kwargs):
        await original(*args, **kwargs)
        with db.db_manager.get_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT 1 / 0")

    with monkeypatch.context() as scoped:
        scoped.setattr(db, "update_streak", database_fault)
        assert (await client.post("/progress", json=body)).status_code == 500
    assert snapshot() == before
    assert (await client.post("/progress", json=body)).status_code == 200
    assert (await client.post("/progress", json=done())).status_code == 200
    assert (await db.get_streak(UID))["current_streak"] == 2


async def test_concurrent_reviews_match_history_without_streak(client):
    await setup_user(client)
    results = await asyncio.gather(*(
        client.post("/progress/revision/review", json={**REVIEW, "confidence": value})
        for value in (2, 4)
    ))
    assert all(response.status_code == 200 for response in results)
    saved = snapshot()
    assert saved["revision_bank"][0]["review_count"] == len(saved["progress_logs"]) == 2
    assert not saved["daily_status"]
    assert saved["streaks"][0]["current_streak"] == 0
