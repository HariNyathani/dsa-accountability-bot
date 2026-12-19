"""Only run via the identity-checked disposable PostgreSQL fixture in conftest."""
import uuid

import psycopg2
from psycopg2 import sql
from psycopg2.pool import ThreadedConnectionPool
import pytest

from utils.resolvers import invalidate_all_caches

from api.middleware.auth import create_session_token
from db import database

TABLES = ("users", "user_settings", "progress_logs", "daily_status", "streaks",
          "weekly_summaries", "revision_bank")


@pytest.fixture(autouse=True)
def separate_accounts(isolated_test_database_url, monkeypatch):
    # Keep the shared manager identity used by platform resolvers, but
    # isolate each case from earlier accounts and cached platform metadata.
    schema = "account_" + uuid.uuid4().hex
    conn = psycopg2.connect(isolated_test_database_url)
    try:
        with conn, conn.cursor() as cur:
            cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    finally:
        conn.close()
    pool = ThreadedConnectionPool(1, 5, isolated_test_database_url,
                                  options=f"-c search_path={schema}")
    monkeypatch.setattr(database.db_manager, "pool", pool)
    invalidate_all_caches()
    try:
        yield
    finally:
        invalidate_all_caches()
        pool.closeall()


def snapshot(uid):
    with database.db_manager.get_connection() as conn, conn.cursor() as cur:
        result = {}
        for table in TABLES:
            cur.execute(f"SELECT to_jsonb(t)::text FROM {table} t WHERE user_id=%s ORDER BY 1", (uid,))
            result[table] = cur.fetchall()
        return result


def sign_in(client, mode, user):
    client.cookies.clear()
    client.headers.pop("Authorization", None)
    if user is None:
        return
    token = "invalid" if user == "invalid" else create_session_token(
        {"id": str(user), "username": "Synthetic"})
    if mode == "cookie":
        client.cookies.set("dsa_session", token)
    else:
        client.headers["Authorization"] = f"Bearer {token}"


async def seed(index):
    a = 700000000000000000 + index * 10
    b, problem = a + 1, 7900 + index
    alias = f"private_{index}"
    for uid in (a, b):
        await database.register_user(uid, f"fixture_{uid}", srs_enrolled=True)
    await database.set_username(b, alias)
    await database.update_user_email(b, "owner@example.invalid")
    with database.db_manager.get_connection() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO leetcode_problems VALUES
            (%s, 'Fixture problem', %s, 'Easy', '["Arrays"]')""", (problem, alias))
        cur.execute("""INSERT INTO revision_bank(user_id,problem_id,next_review_at)
                       VALUES (%s,%s,now()-interval '1 day')""", (b, problem))
        cur.execute("""INSERT INTO progress_logs(user_id,channel_id,message_content,posted_at,log_date)
                       VALUES (%s,0,'private fixture',now(),current_date)""", (b,))
        cur.execute("INSERT INTO daily_status(user_id,date) VALUES (%s,current_date)", (b,))
        cur.execute("""INSERT INTO weekly_summaries(user_id,week_start,week_end)
                       VALUES (%s,current_date-7,current_date-1)""", (b,))
        cur.execute("UPDATE user_settings SET warn_hour=7 WHERE user_id=%s", (b,))
    return a, b, alias, problem


@pytest.mark.parametrize("mode", ["cookie", "bearer"])
async def test_account_boundaries(client, mode):
    a, b, alias, problem = await seed(int(mode == "cookie"))
    before = snapshot(b)
    assert all(before.values())
    paths = [f"/users/{key}/{suffix}" for key in (b, alias) for suffix in
             ("heatmap", "stats", "streak", "topics", "activity", "difficulty", "dashboard-aggregate")]
    paths += [f"/{kind}/{key}" for key in (b, alias) for kind in ("summaries", "weekly-report")]
    paths += [f"/users/{b}/export", f"/reminders/{b}"]
    writes = [
        ("PUT", f"/users/{b}/email", {"email": "other@example.invalid"}),
        ("PUT", f"/users/{b}/timezone", {"timezone": "UTC"}),
        ("PUT", "/users/settings/username", {"user_id": str(b), "username": "other_fixture"}),
        ("PATCH", f"/users/{b}/settings/srs", {"enrolled": False}),
        ("POST", "/reminders", {"user_id": str(b), "warn_time": "09:07"}),
        ("DELETE", f"/reminders/{b}", None),
    ]
    admin = [("GET", "/admin/users", None), ("GET", "/admin/missed-today", None),
             ("POST", "/admin/sudo-log", {"user_id": str(b), "topic": "Arrays"}),
             ("POST", "/admin/sudo-rest", {"user_id": str(b)}),
             ("POST", "/admin/undo", {"user_id": str(b)}),
             ("POST", "/admin/force-summary", {"broadcast_to_discord": False}),
             ("POST", f"/admin/users/{b}/srs-enroll", None),
             ("POST", f"/admin/users/{b}/srs-unenroll", None)]
    for subject in (None, "invalid", a):
        sign_in(client, mode, subject)
        expected = 403 if subject == a else 401
        for path in paths:
            response = await client.get(path)
            assert response.status_code == expected, (subject, path, response.status_code)
        for method, path, body in writes + admin:
            response = await client.request(method, path, json=body)
            assert response.status_code == (403 if path.startswith("/admin/") else expected), path
        for path in ("/users?per_page=100", f"/users/{b}", f"/users/{alias}",
                     "/leaderboard", "/leaderboard/streaks", "/leaderboard/consistency",
                     "/analytics/overview", "/analytics/topics", "/analytics/activity"):
            response = await client.get(path)
            assert response.status_code == 200, path
            assert "owner@example.invalid" not in response.text
            assert "private fixture" not in response.text
            if path.startswith("/users/"):
                assert response.json()["data"]["settings"] is None
            elif path.startswith("/users?"):
                assert any(row["user_id"] == str(b) for row in response.json()["data"])
        for endpoint in ("due", "all"):
            response = await client.get(f"/progress/revision/{endpoint}?user_id={b}")
            assert response.status_code == (200 if subject == a else 401)
            assert "Fixture problem" not in response.text
        assert snapshot(b) == before
    sign_in(client, mode, b)
    profile = await client.get(f"/users/{alias}")
    assert profile.json()["data"]["email"] == "owner@example.invalid"
    assert "no-store" in profile.headers["cache-control"]
    assert "private fixture" in (await client.get(f"/users/{b}/activity")).text
    assert "Fixture problem" in (await client.get("/progress/revision/all")).text
    sign_in(client, mode, a)
    assert "owner@example.invalid" not in (await client.get(f"/users/{alias}")).text


@pytest.mark.parametrize("mode", ["cookie", "bearer"])
@pytest.mark.parametrize("endpoint", ["", "/", "/rest", "/platform", "/revision/review"])
async def test_progress_is_bound_to_caller(client, mode, endpoint):
    index = 2 + ["", "/", "/rest", "/platform", "/revision/review"].index(endpoint) * 2
    a, b, _, problem = await seed(index + int(mode == "cookie"))
    body = {"/rest": {}, "/platform": {"platform": "leetcode", "problem_identifier": f"#{problem}"},
            "/revision/review": {"problem_id": problem, "confidence": 4}}.get(
                endpoint, {"intent_type": "done", "topics": [{"canonical_topic": "Arrays", "question_count": 1}]})
    body["user_id"] = str(b)
    before = snapshot(b)
    for subject in (None, "invalid", a):
        sign_in(client, mode, subject)
        response = await client.post(f"/progress{endpoint}?user_id={b}", json=body)
        assert response.status_code == (200 if subject == a else 401), response.text
        assert snapshot(b) == before
        assert len(snapshot(a)["progress_logs"]) == int(subject == a)
    if endpoint == "/revision/review":
        assert len(snapshot(a)["revision_bank"]) == 1
    assert (await client.delete(f"/progress?user_id={b}")).status_code == 405
    assert snapshot(b) == before
