"""Real PostgreSQL, isolated conftest schema, signed requests via FastAPI ASGI."""
import asyncio
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from psycopg2.errors import CheckViolation
import pytest
import pytest_asyncio

from api.middleware.auth import create_session_token
from db import database as db
from tests.test_atomic_submissions import UID, REVIEW, PLATFORM, done, setup_user, snapshot, fail_after

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("separate_accounts")]


@pytest_asyncio.fixture
async def keyed(client):
    await setup_user(client)
    before = snapshot()
    migration = Path(__file__).parents[1] / "db/migrations/007_submission_receipts.sql"
    with db.db_manager.get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT current_database(),current_schema(),inet_server_addr()")
        name, schema, addr = cur.fetchone()
        assert name.startswith("dsa_test_") and schema.startswith("account_") and addr is None
        cur.execute(migration.read_text())
        cur.execute(migration.read_text())
    assert snapshot() == before
    client.headers["Idempotency-Key"] = str(uuid4())
    return client


def count():
    with db.db_manager.get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM submission_receipts")
        return cur.fetchone()[0]


@pytest.mark.parametrize("path,body", [
    ("", done()), ("", {**done(), "intent_type": "plan"}), ("/rest", {}),
    ("/platform", PLATFORM), ("/revision/review", REVIEW),
])
async def test_simultaneous_replay(keyed, path, body):
    url = "/progress" + path
    results = await asyncio.gather(*(keyed.post(url, json=body) for _ in range(4)))
    assert all(r.status_code == 200 for r in results), [r.text for r in results]
    assert all(r.json() == results[0].json() for r in results)
    saved = snapshot()
    assert len(saved["progress_logs"]) == count() == 1
    if path in ("/platform", "/revision/review"):
        assert saved["revision_bank"][0]["review_count"] == 1


@pytest.mark.parametrize("path,body", [("", done()), ("/revision/review", REVIEW)])
async def test_lost_response_and_distinct_action(keyed, monkeypatch, path, body):
    original = db.db_manager.get_connection
    committed = []

    @contextmanager
    def lose_response():
        outer = getattr(db.db_manager._submission, "connection", None) is None
        with original() as conn:
            yield conn
            if outer:
                with conn.cursor() as cur:
                    cur.execute("SELECT result FROM submission_receipts")
                    receipt = cur.fetchone()
                    if receipt:
                        committed.append(receipt[0])
        if outer and committed:
            raise db.DatabaseUnavailable("lost response after commit")

    url = "/progress" + path
    with monkeypatch.context() as scoped:
        scoped.setattr(db.db_manager, "get_connection", lose_response)
        assert (await keyed.post(url, json=body)).status_code == 503
    assert len(committed) == 1
    before = snapshot()
    assert (await keyed.post(url, json=body)).json() == committed[0]
    assert snapshot() == before and count() == 1
    keyed.headers["Idempotency-Key"] = str(uuid4())
    assert (await keyed.post(url, json=body)).status_code == 200
    assert len(snapshot()["progress_logs"]) == count() == 2
    if path:
        assert snapshot()["revision_bank"][0]["review_count"] == 2


@pytest.mark.parametrize("path,body,stage", [
    ("", done(), "update_streak"), ("/revision/review", REVIEW, "save_progress_log"),
])
async def test_failure_does_not_consume_key(keyed, monkeypatch, path, body, stage):
    before = snapshot()
    with monkeypatch.context() as scoped:
        fail_after(scoped, stage)
        assert (await keyed.post("/progress"+path, json=body)).status_code == 500
    assert snapshot() == before and count() == 0
    assert (await keyed.post("/progress"+path, json=body)).status_code == 200
    assert count() == 1


async def test_receipt_insert_failure_rolls_back_submission(keyed):
    before = snapshot()
    with db.db_manager.get_connection() as conn, conn.cursor() as cur:
        cur.execute("ALTER TABLE submission_receipts ADD CONSTRAINT reject_test CHECK (false)")
    with pytest.raises(CheckViolation, match="reject_test"):
        await keyed.post("/progress", json=done())
    assert snapshot() == before and count() == 0


async def test_key_scope_and_conflicts(keyed):
    first = await keyed.post("/progress", json=done())
    assert first.status_code == 200
    saved = snapshot()
    assert (await keyed.post("/progress/", json=done(2))).status_code == 409
    assert (await keyed.post("/progress/revision/review", json=REVIEW)).status_code == 409
    assert (await keyed.post("/progress/", json=done())).json() == first.json()
    assert snapshot() == saved
    del keyed.headers["Authorization"]
    assert (await keyed.post("/progress", json=done())).status_code == 401
    await db.register_user(UID + 1, "other")
    keyed.headers["Authorization"] = "Bearer " + create_session_token({"id": str(UID+1)})
    assert (await keyed.post("/progress", json={**done(2), "user_id": str(UID)})).status_code == 200
    assert count() == 2 and snapshot() == saved


async def test_receipt_excludes_private_note_and_invalid_keys_do_not_write(keyed):
    body = {**done(), "note": "private-note-12345"}
    key = keyed.headers["Idempotency-Key"]
    before = snapshot()
    keyed.headers["Idempotency-Key"] = "invalid"
    assert (await keyed.post("/progress", json=body)).status_code == 422
    assert count() == 0 and snapshot() == before
    keyed.headers["Idempotency-Key"] = key
    assert (await keyed.post("/progress", json=body)).status_code == 200
    with db.db_manager.get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT row_to_json(r)::text FROM submission_receipts r")
        assert body["note"] not in cur.fetchone()[0]
