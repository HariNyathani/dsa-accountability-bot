from datetime import datetime
from unittest.mock import AsyncMock

import pytest

from db import database as db
from handlers import reminder_handler as reminders

pytestmark = pytest.mark.usefixtures("separate_accounts")
UID = 724000000000000001


@pytest.fixture
async def tick(client, monkeypatch):
    await db.register_user(UID, "ticker")
    await db.update_user_settings(UID, tracked_channel_id=12)
    sender = AsyncMock(return_value=True)
    monkeypatch.setattr(reminders, "send_dm", sender)
    monkeypatch.setattr(reminders, "_attempts", {})

    async def run(clock):
        instant = datetime.fromisoformat("2026-12-20T" + clock)
        monkeypatch.setattr(reminders, "get_now", lambda zone: instant)
        await reminders.check_all_reminders(None)
        return sender.await_count
    return run


async def test_late_ticks_and_restart(tick):
    assert await tick("21:59") == 0
    assert await tick("22:03") == 1
    reminders._attempts.clear()
    assert await tick("22:04") == 1
    assert await tick("22:35") == 2
    assert await tick("23:01") == 3
    assert await tick("23:02") == 3
    row = await db.get_daily_status(UID, "2026-12-20")
    assert row["warn_sent"] == row["final_sent"] == row["email_sent"] == 1


async def test_skip_old_cross_midnight_and_posted(tick):
    await db.update_user_settings(UID, email_hour=23, email_minute=59)
    assert await tick("00:01") == 0
    assert await tick("22:06") == 0
    await db.mark_posted(UID, "2026-12-20")
    assert await tick("22:30") == 0


async def test_overlap_and_failed_ack(tick, monkeypatch):
    import asyncio
    monkeypatch.setattr(db, "mark_reminder_sent", AsyncMock(side_effect=db.DatabaseUnavailable()))
    await asyncio.gather(tick("22:00"), tick("22:00"))
    assert await tick("22:01") == 1


async def test_idle_tick_cost_and_daily_tracking(client, monkeypatch):
    from contextlib import contextmanager
    from time import perf_counter

    with db.db_manager.get_connection() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO users (user_id) SELECT generate_series(1,100)")
        cur.execute("INSERT INTO user_settings (user_id, tracked_channel_id) SELECT user_id,42 FROM users")
    original = db.db_manager.get_connection
    calls = 0

    @contextmanager
    def counted():
        nonlocal calls
        calls += 1
        with original() as conn:
            yield conn

    monkeypatch.setattr(reminders, "get_now", lambda zone: datetime(2026, 12, 20, 8))
    monkeypatch.setattr(db.db_manager, "get_connection", counted)
    for _ in range(2):
        calls = 0
        start = perf_counter()
        await reminders.check_all_reminders(None)
        print("idle_tick", calls, round((perf_counter() - start) * 1000, 2))
        assert calls == 2
    with original() as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM daily_status WHERE date='2026-12-20'")
        assert cur.fetchone()[0] == 100


async def test_pre_dispatch_read_outage_then_recovery(tick, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(db, "get_streak", AsyncMock(side_effect=db.DatabaseUnavailable()))
        assert await tick("22:30") == 0
    assert await tick("22:31") == 1
    assert await tick("22:32") == 1


async def test_late_email_only_once(tick, monkeypatch):
    from unittest.mock import Mock
    mail = Mock(return_value=True)
    monkeypatch.setattr(reminders, "send_reminder_email_to", mail)
    await db.update_user_email(UID, "fixture@example.invalid")
    assert await tick("23:02") == 1
    assert await tick("23:03") == 1
    mail.assert_called_once_with("2026-12-20", "fixture@example.invalid")
