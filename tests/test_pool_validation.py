"""Fault injection restricted to the identity-checked disposable database."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Barrier
from time import perf_counter
from unittest.mock import Mock

import psycopg2
import pytest
from psycopg2.pool import PoolError

from db.database import DatabaseManager, DatabaseUnavailable


@pytest.fixture
def manager(isolated_test_database_url):
    manager = DatabaseManager(isolated_test_database_url)
    manager.init_pool()
    try:
        yield manager
    finally:
        manager.pool.closeall()
        assert not manager.pool._leases and not manager.pool._opening


def expire(pool, count):
    idle = [pool.getconn() for _ in range(count)]
    for conn in idle:
        pool.putconn(conn)
    for conn in idle:
        conn.close()
    return idle


def read(manager):
    start = perf_counter()
    with manager.get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT 42")
        assert cur.fetchone() == (42,)
    return round((perf_counter() - start) * 1000, 2)


@pytest.mark.parametrize("count", [1, 5])
def test_first_request_recovers(manager, count):
    expire(manager.pool, count)
    elapsed = read(manager)
    assert manager.pool._generation == 1
    print(f"stale={count} success=1 failed=0 ms={elapsed}")


def test_simultaneous_stale_leases(manager, monkeypatch):
    pool = manager.pool
    stale = set(expire(pool, 5))
    barrier = Barrier(5, timeout=10)
    checkout = pool.getconn

    def synchronize():
        conn = checkout()
        if conn in stale:
            barrier.wait()
        return conn

    monkeypatch.setattr(pool, "getconn", synchronize)
    with ThreadPoolExecutor(max_workers=5) as executor:
        times = list(executor.map(read, [manager] * 5))
    assert pool._generation == 1
    assert not pool._leases
    print(f"concurrent success=5 failed=0 ms={times}")


def test_invalidation_does_not_interrupt_leased_transaction(manager):
    with manager.get_connection() as active, active.cursor() as cur:
        cur.execute("SELECT txid_current()")
        tx = cur.fetchone()
        expire(manager.pool, 4)
        read(manager)
        cur.execute("SELECT txid_current()")
        assert tx == cur.fetchone()
    assert active.closed


def test_query_disconnect_rolls_back_and_is_not_replayed(manager):
    # Let PostgreSQL terminate only this test's own session, inside a query.
    with manager.get_connection() as conn, conn.cursor() as cur:
        cur.execute("CREATE TABLE pool_interrupt_test (id int)")
    entries = 0
    with pytest.raises(DatabaseUnavailable):
        with manager.get_connection() as conn, conn.cursor() as cur:
            entries += 1
            cur.execute("INSERT INTO pool_interrupt_test VALUES (1)")
            cur.execute("SELECT pg_terminate_backend(pg_backend_pid())")
    assert entries == 1 and conn.closed
    with manager.get_connection() as fresh, fresh.cursor() as cur:
        cur.execute("SELECT count(*) FROM pool_interrupt_test")
        assert cur.fetchone() == (0,)


def test_sql_error_rolls_back_without_rotating(manager):
    with pytest.raises(psycopg2.errors.DivisionByZero):
        with manager.get_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT 1/0")
    assert manager.pool._generation == 0
    with manager.get_connection() as next_conn:
        assert next_conn is conn


def test_outage_is_bounded_and_recovers(manager, monkeypatch):
    pool = manager.pool
    expire(pool, 5)
    offline = Mock(side_effect=psycopg2.OperationalError("offline"))
    start = perf_counter()
    with monkeypatch.context() as patch:
        patch.setattr(pool, "_connect", offline)
        for _ in range(3):
            with pytest.raises(DatabaseUnavailable):
                read(manager)
            assert not pool._opening and not pool._leases
    # First attempt hits a stale socket, then one dial. Next two get two dials.
    assert offline.call_count == 5
    down_ms = round((perf_counter() - start) * 1000, 2)
    print(f"offline success=0 failed=3 ms={down_ms} recovery success=1 failed=0 ms={read(manager)}")


def test_exhaustion_is_bounded_and_releases(manager):
    with ExitStack() as stack:
        for _ in range(25):
            stack.enter_context(manager.get_connection())
        with pytest.raises(DatabaseUnavailable) as failure:
            read(manager)
        assert isinstance(failure.value.__cause__, PoolError)
    assert len(manager.pool._idle) == 5
    print(f"capacity admitted=25 rejected=1 recovery success=1 ms={read(manager)}")


def test_probe_interruption_cannot_leak_lease(manager, monkeypatch):
    class Interrupted(BaseException):
        pass
    pool = manager.pool
    conn = Mock(closed=False)
    conn.cursor.side_effect = Interrupted
    pool._idle.pop().close()
    pool._idle.append(conn)
    with pytest.raises(Interrupted):
        read(manager)
    conn.close.assert_called_once()
    assert not pool._leases


async def test_concurrent_first_heatmap_requests(client, manager, monkeypatch):
    import asyncio
    from api.middleware.auth import create_session_token
    from db import database

    uid = 612345678901234567
    await database.register_user(uid, "pool-fixture")
    client.cookies.set("dsa_session", create_session_token({"id": str(uid)}))
    monkeypatch.setattr(database, "db_manager", manager)
    pool = manager.pool
    stale = set(expire(pool, 5))
    checkout = pool.getconn
    barrier = Barrier(5, timeout=10)

    def synchronized_checkout():
        conn = checkout()
        if conn in stale:
            barrier.wait()
        return conn

    monkeypatch.setattr(pool, "getconn", synchronized_checkout)

    async def fetch():
        start = perf_counter()
        response = await client.get(f"/users/{uid}/heatmap")
        assert response.status_code == 200
        assert response.json()["data"]["user_id"] == str(uid)
        return round(1000 * (perf_counter() - start), 2)

    times = await asyncio.gather(*(fetch() for _ in range(5)))
    assert pool._generation == 1
    assert not pool._leases
    print(f"heatmap HTTP success=5 failed=0 ms={times}")


def test_partial_startup_closes_already_open_connections(monkeypatch):
    first = Mock()
    connect = Mock(side_effect=[first, psycopg2.OperationalError("unreachable")])
    monkeypatch.setattr(psycopg2, "connect", connect)
    db = DatabaseManager("unused")
    with pytest.raises(psycopg2.OperationalError):
        db.init_pool()
    first.close.assert_called_once()
    assert db.pool is None


def test_commit_failure_does_not_repeat_application_code(manager, monkeypatch):
    class UncertainCommit(psycopg2.extensions.connection):
        def __exit__(self, *args):
            super().__exit__(*args)
            raise psycopg2.OperationalError("lost commit acknowledgment")

    expire(manager.pool, 5)
    original = psycopg2.connect
    entries = 0
    with monkeypatch.context() as patch:
        patch.setattr(manager.pool, "_connect",
                      lambda: original(manager.dsn, connection_factory=UncertainCommit))
        with pytest.raises(DatabaseUnavailable):
            with manager.get_connection() as conn, conn.cursor() as cur:
                entries += 1
                cur.execute("CREATE TABLE pool_commit_test(value int)")
                cur.execute("INSERT INTO pool_commit_test VALUES (1)")
    assert entries == 1 and conn.closed
    with manager.get_connection() as fresh, fresh.cursor() as cur:
        cur.execute("SELECT count(*) FROM pool_commit_test")
        assert cur.fetchone() == (1,)
