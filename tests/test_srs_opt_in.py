"""Opt-in behavior on isolated PostgreSQL schemas, with no Discord network."""
from pathlib import Path
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import config
from db import database as db
from handlers import reminder_handler
from tests.test_atomic_submissions import UID, setup_user, snapshot

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("separate_accounts")]


def execute(sql, params=()):
    with db.db_manager.get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)


@pytest.fixture
def legacy(separate_accounts):
    # Build a throwaway fixture from scratch, with a permissive legacy column.
    schema = (Path(__file__).parents[1] / "init_postgres.sql").read_text()
    execute(schema.replace("srs_enrolled      BOOLEAN NOT NULL DEFAULT FALSE",
                           "srs_enrolled      BOOLEAN DEFAULT TRUE"))


def due(uid):
    execute("""INSERT INTO revision_bank (user_id, problem_id, next_review_at, review_count)
               VALUES (%s, 101, CURRENT_DATE - 1, 7)""", (uid,))


async def test_fresh_default_and_registration(client):
    await db.register_user(UID, "fresh")
    assert not await db.is_srs_enrolled(UID)
    execute("INSERT INTO users (user_id) VALUES (%s)", (UID + 1,))
    execute("INSERT INTO user_settings (user_id) VALUES (%s)", (UID + 1,))
    assert (await db.get_user_settings(UID + 1))["srs_enrolled"] is False


async def test_legacy_provisioning_and_preferences(legacy, client):
    await db.ensure_user(UID)
    assert not await db.is_srs_enrolled(UID)
    for repair in (db.register_user, db.ensure_user, db.reset_user_settings):
        execute("DELETE FROM user_settings WHERE user_id=%s", (UID,))
        await repair(UID)
        assert (await db.get_user_settings(UID))["srs_enrolled"] is False
    for choice in (True, False):
        await db.set_srs_enrolled(UID, choice)
        await db.update_user_settings(UID, warn_hour=12)
        await db.register_user(UID)
        await db.ensure_user(UID)
        await db.reset_user_settings(UID)
        assert await db.is_srs_enrolled(UID) is choice
        assert (await db.get_user_settings(UID))["warn_hour"] == 22


@pytest.mark.parametrize("state", ["missing", "null", "off"])
async def test_no_consent_blocks_srs_keeps_history(legacy, client, state, monkeypatch):
    from bot import _run_srs_digest

    await setup_user(client)
    due(UID)
    history = snapshot()["revision_bank"]
    if state == "missing":
        execute("DELETE FROM user_settings WHERE user_id=%s", (UID,))
    else:
        execute("UPDATE user_settings SET srs_enrolled=%s WHERE user_id=%s",
                (None if state == "null" else False, UID))
    assert not await db.is_srs_enrolled(UID)
    assert await db.get_all_due_revision_items() == []
    bot = AsyncMock()
    await _run_srs_digest(bot)
    bot.fetch_user.assert_not_awaited()
    assert (await client.get("/progress/revision/due")).status_code == 403
    profile = (await client.get(f"/users/{UID}")).json()["data"]
    assert not (profile["settings"] or {}).get("srs_enrolled")
    monkeypatch.setattr(config, "ADMIN_DISCORD_ID", str(UID))
    admin = (await client.get("/admin/users")).json()["data"]["users"]
    assert admin[0]["srs_enrolled"] is False
    assert (await client.post(f"/admin/users/{UID}/srs-enroll")).status_code == 200
    assert (await client.get("/progress/revision/due")).status_code == 200
    path = f"/users/{UID}/settings/srs"
    for choice in (False, True):
        assert (await client.patch(path, json={"enrolled": choice})).status_code == 200
        assert await db.is_srs_enrolled(UID) is choice
    assert (await client.post(f"/admin/users/{UID}/srs-unenroll")).status_code == 200
    assert not await db.is_srs_enrolled(UID)
    assert snapshot()["revision_bank"] == history


async def test_queued_digest_rechecks_before_dispatch(client, monkeypatch):
    from bot import _run_srs_digest

    await setup_user(client)
    for i in range(5):
        if i:
            await db.register_user(UID + i, "fixture", srs_enrolled=True)
        due(UID + i)
    await db.unregister_user(UID + 4)
    fetched, sent = [], []
    original = db.is_srs_enrolled

    async def check(uid, **kwargs):
        if uid == UID + 2:
            raise db.DatabaseUnavailable("fixture")
        return await original(uid, **kwargs)

    async def fetch(uid):
        fetched.append(uid)
        if uid == UID:
            await db.set_srs_enrolled(uid, False)
        elif uid == UID + 1:
            await db.unregister_user(uid)

        async def send(*, embed):
            sent.append(uid)
        return SimpleNamespace(send=send)

    monkeypatch.setattr(db, "is_srs_enrolled", check)
    await _run_srs_digest(SimpleNamespace(fetch_user=fetch))
    assert fetched == [UID + i for i in range(4)]
    assert sent == [UID + 3]
    assert snapshot()["revision_bank"][0]["review_count"] == 7


async def test_accountability_reminder_independent_of_srs(client, monkeypatch):
    await db.register_user(UID, "fixture")
    await db.update_user_settings(UID, tracked_channel_id=42)
    sender = AsyncMock(return_value=True)
    monkeypatch.setattr(reminder_handler, "send_dm", sender)
    monkeypatch.setattr(reminder_handler, "get_now", lambda tz: datetime(2026, 12, 20, 22))
    await reminder_handler.check_all_reminders(None)
    await reminder_handler.check_all_reminders(None)
    sender.assert_awaited_once()
    assert sender.await_args.args[1] == UID


async def test_opt_out_between_confidence_prompts(client, monkeypatch):
    from handlers.message_handler import handle_message
    from services import progress_service

    await setup_user(client)
    await db.update_user_settings(UID, tracked_channel_id=77)
    monkeypatch.setattr(progress_service, "process_progress_submission", AsyncMock(return_value={
        "msg_type": "done", "topics": [], "parsed_fields": {"log": []}, "streak": 1,
        "leetcode_matches": [{"question_id": 101}, {"question_id": 102}],
    }))
    prompts = []

    async def reply(text, **kwargs):
        if "view" in kwargs:
            prompts.append(kwargs["view"])
            await db.set_srs_enrolled(UID, False)
        return AsyncMock()

    message = SimpleNamespace(author=SimpleNamespace(id=UID, bot=False),
                              channel=SimpleNamespace(id=77), content="!qdone 101, 102",
                              reply=reply, add_reaction=AsyncMock())
    await handle_message(message, None)
    assert len(prompts) == 1
    await prompts[0].on_timeout()
    assert snapshot()["revision_bank"] == []
