"""Undo through admin HTTP and Discord, using isolated PostgreSQL accounts."""
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import config
from db import database as db
from handlers.message_handler import handle_message
from tests.test_atomic_submissions import UID, REVIEW, done, fail_after, setup_user, snapshot
from utils.streak_utils import recalculate_streak
from utils.time_utils import today_str

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("separate_accounts")]


async def test_admin_undo_only_solve_leaves_review_history(client, monkeypatch):
    await setup_user(client)
    monkeypatch.setattr(config, "ADMIN_DISCORD_ID", str(UID))
    assert (await client.post("/progress/revision/review", json=REVIEW)).status_code == 200
    reviewed = snapshot()
    assert (await client.post("/progress", json=done())).status_code == 200
    today = today_str("Asia/Kolkata")
    assert await db.has_posted_today(UID, today)
    response = await client.post("/admin/undo", json={"user_id": str(UID)})
    assert response.status_code == 200
    after = snapshot()
    assert after["progress_logs"] == reviewed["progress_logs"]
    assert after["revision_bank"] == reviewed["revision_bank"]
    assert not await db.has_posted_today(UID, today)
    streak = await db.get_streak(UID)
    assert streak["current_streak"] == streak["longest_streak"] == 0
    assert streak["last_post_date"] is None


@pytest.mark.parametrize("remaining,kept", [
    (["review"], False), (["review", "plan"], False), (["plan"], False),
    (["review", "done"], True), (["progress"], True), (["rest", "review"], True),
])
async def test_discord_undo_backdated_solve(client, monkeypatch, remaining, kept):
    await setup_user(client)
    monkeypatch.setattr(config, "BOT_OWNER_ID", UID + 1)
    today = date.fromisoformat(today_str("Asia/Kolkata"))
    first, middle, last = [str(today - timedelta(days=n)) for n in (2, 1, 0)]
    # The latest submission fills yesterday's gap. Undo must use log_date.
    entries = [(first, "done"), (last, "done")]
    entries.extend((middle, kind) for kind in remaining + ["done"])
    for i, (day, kind) in enumerate(entries):
        await db.save_progress_log(UID, 77, kind, "Arrays", f"{today} 10:00:{i:02d}",
                                   day, "done" if kind == "review" else kind,
                                   is_review=kind == "review")
        if kind not in ("review", "plan"):
            await db.mark_posted(UID, day)
    await db.mark_reminder_sent(UID, middle, "warn")
    assert (await recalculate_streak(UID))["current_streak"] == 3
    message = SimpleNamespace(author=SimpleNamespace(id=UID + 1, bot=False),
                              channel=SimpleNamespace(id=77), content="!qundo @test",
                              mentions=[SimpleNamespace(id=UID, name="test", mention="@test")], reply=AsyncMock())
    await handle_message(message, None)
    message.reply.assert_awaited_once()
    assert await db.has_posted_today(UID, middle) == kept
    assert await db.was_reminder_sent(UID, middle, "warn")
    assert await db.has_posted_today(UID, first) and await db.has_posted_today(UID, last)
    streak = await db.get_streak(UID)
    assert streak["current_streak"] == streak["longest_streak"] == (3 if kept else 1)
    assert streak["last_post_date"] == last
    assert [r["message_content"] for r in await db.get_progress_logs(UID, middle, middle)] == remaining


async def test_undo_streak_failure_rolls_back_deletion_and_flag(client, monkeypatch):
    await setup_user(client)
    assert not await db.undo_last_entry(UID)
    assert (await client.post("/progress", json=done())).status_code == 200
    before = snapshot()
    fail_after(monkeypatch, "update_streak")
    with pytest.raises(RuntimeError, match="injected"):
        await db.undo_last_entry(UID)
    assert snapshot() == before


@pytest.mark.parametrize("latest", ["plan", "review"])
async def test_undo_non_post_keeps_original_solve(client, latest):
    await setup_user(client)
    assert (await client.post("/progress", json=done())).status_code == 200
    before = snapshot()
    day = today_str("Asia/Kolkata")
    await db.save_progress_log(UID, 77, latest, "Arrays", f"{day} 23:59:59.999999", day,
                               "plan" if latest == "plan" else "done", is_review=latest == "review")
    assert await db.undo_last_entry(UID)
    assert snapshot() == before
