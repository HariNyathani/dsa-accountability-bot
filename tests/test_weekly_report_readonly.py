"""Weekly reports use real read-only PostgreSQL transactions, including auth lookup."""
from contextlib import contextmanager
from datetime import datetime

import pytest

import config
from db import database as db
from handlers.summary_handler import generate_weekly_summary
from tests.test_account_boundaries import sign_in
from tests.test_atomic_submissions import UID, snapshot
from utils import time_utils
from utils.streak_utils import recalculate_streak

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("separate_accounts")]


@pytest.fixture
def fixed_week(monkeypatch):
    # Wednesday in the report timezone, Tuesday evening for the owner.
    def now(zone=""):
        return datetime(2026, 1, 6, 20) if zone == "America/Los_Angeles" else datetime(2026, 1, 7, 9)

    monkeypatch.setattr(time_utils, "now", now)


@contextmanager
def read_only(monkeypatch):
    original = db.db_manager.get_connection

    @contextmanager
    def checkout():
        with original() as conn:
            with conn.cursor() as cur:
                cur.execute("SET TRANSACTION READ ONLY")
                cur.execute("SHOW transaction_read_only")
                assert cur.fetchone()[0] == "on"
            yield conn

    with monkeypatch.context() as patch:
        patch.setattr(db.db_manager, "get_connection", checkout)
        yield


async def seed_report():
    await db.register_user(UID, "fixture", timezone="America/Los_Angeles")
    await db.set_username(UID, "weekly_fixture")
    for day, topics in [("2025-12-29", "Arrays, Trees"), ("2025-12-30", "Arrays"),
                        ("2025-12-31", "Graphs"), ("2026-01-05", "Strings")]:
        await db.mark_posted(UID, day)
        await db.save_progress_log(UID, 0, "private", topics, day, day)


@pytest.mark.parametrize("missing", [True, False])
async def test_live_and_historical_report_without_streak_writes(client, fixed_week, monkeypatch, missing):
    await seed_report()
    if missing:
        with db.db_manager.get_connection() as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM streaks WHERE user_id=%s", (UID,))
    else:
        await db.update_streak(UID, 19, 35, "2025-10-01")
    before = snapshot()
    assert bool(before["streaks"]) != missing
    with read_only(monkeypatch):
        for mode, identifier in (("cookie", str(UID)), ("bearer", "weekly_fixture")):
            sign_in(client, mode, UID)
            for query in ("", "?week=last", "?week=current"):
                current = query == "?week=current"
                response = await client.get(f"/weekly-report/{identifier}{query}")
                assert response.status_code == 200
                assert response.headers["cache-control"] == "private, no-store"
                assert response.json()["data"] == {
                    "user_id": identifier,
                    "week_start": "2026-01-05" if current else "2025-12-29",
                    "week_end": "2026-01-11" if current else "2026-01-04",
                    "days_posted": 1 if current else 3,
                    "days_missed": 6 if current else 4,
                    "consistency_pct": 14.3 if current else 42.9,
                    "total_messages": 1 if current else 3,
                    "current_streak": 1, "longest_streak": 3,
                    "top_topics": [{"topic": "Strings", "count": 1}] if current else [
                        {"topic": "Arrays", "count": 2}, {"topic": "Trees", "count": 1},
                        {"topic": "Graphs", "count": 1}],
                }
    assert snapshot() == before


async def test_empty_report_and_authorization(client, fixed_week, monkeypatch):
    await db.register_user(UID, "fixture")
    await db.set_username(UID, "weekly_fixture")
    before = snapshot()
    with read_only(monkeypatch):
        for viewer, expected in [(None, 401), (UID + 1, 403), (UID, 200)]:
            sign_in(client, "bearer", viewer)
            for identifier in (UID, "weekly_fixture"):
                response = await client.get(f"/weekly-report/{identifier}")
                assert response.status_code == expected
                assert "no-store" in response.headers["cache-control"]
                if expected == 200:
                    data = response.json()["data"]
                    assert data["current_streak"] == data["longest_streak"] == 0
                    assert data["days_missed"] == 7 and data["top_topics"] == []
        sign_in(client, "cookie", UID + 1)
        assert (await client.get(f"/weekly-report/{UID + 1}")).status_code == 404
    assert snapshot() == before


async def test_scheduled_summary_and_explicit_recalculation_still_write(client, fixed_week, monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    await seed_report()
    result = await generate_weekly_summary(None, UID, send=False)
    assert result["current_streak"] == 1
    stored = await db.get_streak(UID)
    assert stored["longest_streak"] == 3 and stored["last_post_date"] == "2026-01-05"
    with db.db_manager.get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT days_posted FROM weekly_summaries WHERE user_id=%s", (UID,))
        assert cur.fetchall() == [(3,)]
    await db.mark_posted(UID, "2026-01-06")
    await recalculate_streak(UID)
    assert (await db.get_streak(UID))["current_streak"] == 2
