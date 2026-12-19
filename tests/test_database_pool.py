"""DatabaseManager must not race while initializing its shared connection pool."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

from db import database


class _DummyConnection:
    closed = False

    def cursor(self):
        return self

    def execute(self, query):
        assert query == "SELECT 1"

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False


class _DummyPool:
    def getconn(self):
        return _DummyConnection()

    def putconn(self, connection, close=False):
        pass


def test_concurrent_first_checkout_creates_only_one_pool(monkeypatch):
    pool_creations = []
    creations_lock = threading.Lock()
    start = threading.Barrier(8)

    def make_pool(min_connections, max_connections, dsn, **kwargs):
        time.sleep(0.05)  # widen the unsynchronized first-use window
        pool = _DummyPool()
        with creations_lock:
            pool_creations.append(pool)
        return pool

    monkeypatch.setattr(database, "SimpleConnectionPool", make_pool, raising=False)
    monkeypatch.setattr(database, "ThreadedConnectionPool", make_pool, raising=False)
    manager = database.DatabaseManager("isolated-test-placeholder")

    def checkout_once(_):
        start.wait()
        with manager.get_connection():
            pass

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(checkout_once, range(8)))

    assert len(pool_creations) == 1


def test_stale_checkout_discarded_before_body():
    from unittest.mock import Mock
    import psycopg2
    manager = database.DatabaseManager("unused")
    manager.pool = Mock()
    stale, fresh = _DummyConnection(), _DummyConnection()
    stale.execute = Mock(side_effect=psycopg2.DatabaseError(
        "could not send data to server: Connection timed out"))
    manager.pool.getconn.side_effect = [stale, fresh]
    with manager.get_connection() as conn:
        assert conn is fresh
    manager.pool.putconn.assert_any_call(stale, close=True)
    manager.pool.putconn.assert_called_with(fresh, close=False)


def test_failed_transaction_is_never_replayed():
    from unittest.mock import Mock
    import pytest
    import psycopg2
    manager = database.DatabaseManager("unused")
    manager.pool = Mock()
    conn = _DummyConnection()
    manager.pool.getconn.return_value = conn
    with pytest.raises(database.DatabaseUnavailable):
        with manager.get_connection():
            raise psycopg2.OperationalError("connection lost")
    manager.pool.getconn.assert_called_once()
    manager.pool.putconn.assert_called_once_with(conn, close=True)


def test_real_closed_connection_replaced(isolated_test_database_url):
    manager = database.DatabaseManager(isolated_test_database_url)
    manager.init_pool()
    try:
        with manager.get_connection() as first:
            pass
        # Simulate an expired idle connection in this isolated pool only.
        first.close()
        with manager.get_connection() as replacement:
            assert replacement is not first
            with replacement.cursor() as cur:
                cur.execute("SELECT 42")
                assert cur.fetchone() == (42,)
    finally:
        manager.pool.closeall()
