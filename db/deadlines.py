"""Interactive PostgreSQL limits scoped to a task and its to_thread workers."""
from contextlib import contextmanager
from contextvars import ContextVar
import os


def _milliseconds(name, default):
    value = int(os.getenv(name, str(default)))
    if not 1 <= value <= 2147483647:
        raise ValueError(f"{name} must be a positive PostgreSQL timeout in milliseconds")
    return value


STATEMENT_MS = _milliseconds("DB_INTERACTIVE_STATEMENT_MS", 5000)
LOCK_MS = _milliseconds("DB_INTERACTIVE_LOCK_MS", 1000)
interactive_scope = ContextVar("interactive_database", default=False)


@contextmanager
def interactive():
    token = interactive_scope.set(True)
    try:
        yield
    finally:
        interactive_scope.reset(token)


def probe(cursor):
    if not interactive_scope.get():
        cursor.execute("SELECT 1")
        return

    # One round trip in place of SELECT 1. PostgreSQL displays settings in
    # varying units. Cap nonzero role/provider limits without ever raising them.
    # is_local=true resets both settings on commit or rollback, including on a
    # transaction pooler. This probe itself runs under the inherited limits.
    cursor.execute("""
        SELECT set_config(name, LEAST(cap_ms, NULLIF(
            EXTRACT(EPOCH FROM current_setting(name)::interval) * 1000, 0
        ))::bigint::text, true)
        FROM (VALUES ('statement_timeout', %s), ('lock_timeout', %s)) AS limits(name, cap_ms)
    """, (STATEMENT_MS, LOCK_MS))
