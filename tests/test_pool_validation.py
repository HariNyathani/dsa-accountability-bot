"""Local fault simulation against the verified empty test database only."""
from contextlib import ExitStack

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


def test_all_five_idle_connections_dead(manager):
    # Observe the recovery budget, not a promise of first-request success.
    idle = [manager.pool.getconn() for _ in range(5)]
    for conn in idle:
        manager.pool.putconn(conn)
    for conn in idle:
        conn.close()
    for _ in range(2):
        with pytest.raises(DatabaseUnavailable):
            with manager.get_connection():
                pytest.fail("body entered with stale connection")
    with manager.get_connection() as healthy:
        assert healthy not in idle
        with healthy.cursor() as cursor:
            cursor.execute("SELECT 1")
            assert cursor.fetchone() == (1,)


def test_exhaustion_is_bounded_and_releases(manager):
    with ExitStack() as stack:
        for _ in range(25):
            stack.enter_context(manager.get_connection())
        with pytest.raises(DatabaseUnavailable) as failure:
            with manager.get_connection():
                pytest.fail("26th checkout was admitted")
        assert isinstance(failure.value.__cause__, PoolError)
    with manager.get_connection() as conn:
        assert not conn.closed
