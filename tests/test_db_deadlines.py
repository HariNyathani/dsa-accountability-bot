"""Real SQL cancellation, rollback and recovery in disposable PostgreSQL."""
import asyncio
from time import monotonic

import pytest

import config
from api.routes import admin
from db import database as db, deadlines
from tests.test_atomic_submissions import UID, REVIEW, done, setup_user, snapshot
from tests.test_submission_receipts import keyed, count  # noqa: F401

pytestmark = pytest.mark.usefixtures("separate_accounts")


@pytest.fixture(autouse=True)
def short_limits(monkeypatch):
    monkeypatch.setattr(deadlines, "STATEMENT_MS", 180)
    monkeypatch.setattr(deadlines, "LOCK_MS", 65)


def limits(manager=db.db_manager, sleep=False):
    with manager.get_connection() as conn, conn.cursor() as cur:
        cur.execute("""SELECT pg_backend_pid(), current_setting('statement_timeout'),
                       current_setting('lock_timeout')""")
        result = cur.fetchone()
        if sleep:
            cur.execute("SELECT pg_sleep(0.25)")
        return result


def test_cancellation_reuses_real_pool_without_leaking_limits(isolated_test_database_url):
    manager = db.DatabaseManager(isolated_test_database_url)
    manager.init_pool()
    try:
        baseline = limits(manager)
        with deadlines.interactive():
            assert limits(manager) == (baseline[0], "180ms", "65ms")
            start = monotonic()
            with pytest.raises(db.DatabaseDeadlineExceeded) as error:
                with manager.get_connection() as conn, conn.cursor() as cur:
                    cur.execute("SELECT pg_sleep(3)")
            elapsed = monotonic() - start
            assert error.value.__cause__.pgcode == "57014"
            assert elapsed < 2
            print(f"statement cancellation {elapsed:.3f}s")
        assert limits(manager, sleep=True) == baseline
        assert manager.pool._generation == 0
        with manager.get_connection() as conn, conn.cursor() as cur:
            cur.execute("SET statement_timeout = '120ms'")
            cur.execute("SET lock_timeout = '40ms'")
        with deadlines.interactive():
            assert limits(manager) == (baseline[0], "120ms", "40ms")
        assert limits(manager) == (baseline[0], "120ms", "40ms")
    finally:
        manager.pool.closeall()


@pytest.mark.asyncio
async def test_lock_timeout_preserves_session_and_key(keyed):
    before = snapshot()
    with db.db_manager.get_connection() as holder, holder.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (UID,))
        start = monotonic()
        response = await asyncio.wait_for(keyed.post("/progress", json=done()), timeout=2)
        elapsed = monotonic() - start
        print(f"contended API save {elapsed:.3f}s")
        assert response.status_code == 503 and "no-store" in response.headers["cache-control"]
        assert "set-cookie" not in response.headers
        assert (await keyed.get("/auth/me")).status_code == 200
        assert snapshot() == before and count() == 0
    assert (await keyed.post("/progress", json=done())).status_code == 200
    assert (await keyed.post("/progress", json=done())).status_code == 200
    assert len(snapshot()["progress_logs"]) == count() == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("path,body", [("", done()), ("/revision/review", REVIEW)])
async def test_slow_after_insert_rolls_back_without_replay(keyed, monkeypatch, path, body):
    original = db.save_progress_log
    before = snapshot()
    calls = 0

    async def delayed(*args, **kwargs):
        nonlocal calls
        calls += 1
        await original(*args, **kwargs)
        with db.db_manager.get_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT pg_sleep(3)")

    url = "/progress" + path
    with monkeypatch.context() as patch:
        patch.setattr(db, "save_progress_log", delayed)
        response = await keyed.post(url, json=body)
    assert response.status_code == 503 and "pg_sleep" not in response.text
    assert calls == 1 and snapshot() == before and count() == 0
    assert (await keyed.post(url, json=body)).status_code == 200
    assert count() == len(snapshot()["progress_logs"]) == 1


@pytest.mark.asyncio
async def test_read_deadline_and_batch_isolation(client, monkeypatch, tmp_path):
    from services import export_service

    await setup_user(client)
    baseline = limits()[1:]
    seen = []

    async def slow(*args, **kwargs):
        seen.append((await asyncio.to_thread(limits, db.db_manager, True))[1:])
        return []

    monkeypatch.setattr(db, "get_due_revision_items", slow)
    monkeypatch.setattr(config, "ADMIN_DISCORD_ID", str(UID))
    monkeypatch.setattr(admin, "generate_weekly_summary_all", slow)

    async def export(uid):
        await slow()
        path = tmp_path / "fixture.csv"
        path.write_text("fixture")
        return str(path)

    monkeypatch.setattr(export_service, "export_progress_csv", export)
    read, job, download = await asyncio.gather(
        client.get("/progress/revision/due"),
        client.post("/admin/force-summary", json={"broadcast_to_discord": False}),
        client.get(f"/users/{UID}/export"),
    )
    assert read.status_code == 503
    assert job.status_code == download.status_code == 200
    assert seen == [baseline, baseline]
    assert (await client.get("/auth/me")).status_code == 200
    assert limits()[1:] == baseline


@pytest.mark.parametrize("bad", ["0", "-1", "2147483648", "not-an-integer"])
def test_invalid_deadlines_fail_closed(monkeypatch, bad):
    monkeypatch.setenv("DB_INTERACTIVE_LOCK_MS", bad)
    with pytest.raises(ValueError):
        deadlines._milliseconds("DB_INTERACTIVE_LOCK_MS", 1000)


@pytest.mark.asyncio
async def test_submission_row_lock_uses_lock_deadline_without_http(client):
    await setup_user(client)
    before = snapshot()

    async def change():
        await db.mark_posted(UID, "2025-01-01")
        await db.update_user_email(UID, "fixture@example.invalid")

    with db.db_manager.get_connection() as holder, holder.cursor() as cur:
        cur.execute("SELECT user_id FROM users WHERE user_id=%s FOR NO KEY UPDATE", (UID,))
        with pytest.raises(db.DatabaseDeadlineExceeded) as error:
            await asyncio.wait_for(db.run_submission(UID, change), timeout=2)
        assert error.value.__cause__.pgcode == "55P03"
        assert snapshot() == before
    await db.run_submission(UID, change)
    assert await db.has_posted_today(UID, "2025-01-01")
