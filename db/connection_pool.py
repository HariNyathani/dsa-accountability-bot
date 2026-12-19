"""A bounded psycopg2 pool shared by the API and Discord worker threads."""
import threading

import psycopg2
from psycopg2.extensions import TRANSACTION_STATUS_IDLE
from psycopg2.pool import PoolError


class ConnectionPool:
    """Invalidate idle siblings on a transport failure, never an active lease.

    The lock protects ownership and reservations only. Connecting, validation
    and transaction work must not hold it. A generation can be retired once,
    even if many clients discover a broken socket at the same time.
    """

    def __init__(self, idle_limit, maxconn, dsn, **options):
        if not 0 < idle_limit <= maxconn:
            raise ValueError("invalid pool limits")
        self._lock = threading.Lock()
        self._dial_slots = threading.BoundedSemaphore(idle_limit)
        self._idle_limit = idle_limit
        self._maxconn = maxconn
        self._dsn = dsn
        self._options = options
        self._generation = 0
        self._opening = 0
        self._idle = []
        self._leases = {}
        self._closed = False
        try:
            for _ in range(idle_limit):
                self._idle.append(self._connect())
        except BaseException:
            self.closeall()
            raise

    def _connect(self):
        return psycopg2.connect(self._dsn, **self._options)

    def getconn(self):
        with self._lock:
            if self._closed:
                raise PoolError("pool closed")
            if self._idle:
                conn = self._idle.pop()
                self._leases[conn] = self._generation
                return conn
            if len(self._leases) + self._opening >= self._maxconn:
                raise PoolError("pool exhausted")
            self._opening += 1
        try:
            if not self._dial_slots.acquire(timeout=5):
                raise PoolError("connection creation busy")
            try:
                conn = self._connect()
            finally:
                self._dial_slots.release()
        except BaseException:
            with self._lock:
                self._opening -= 1
            raise
        with self._lock:
            self._opening -= 1
            if not self._closed:
                self._leases[conn] = self._generation
                return conn
        conn.close()
        raise PoolError("pool closed during connect")

    def putconn(self, conn, *, close=False, invalidate=False):
        # Never hand the next caller an interrupted or uncommitted transaction.
        idle = not close and not conn.closed and conn.info.transaction_status == TRANSACTION_STATUS_IDLE
        retired = []
        with self._lock:
            generation = self._leases.pop(conn, None)
            if generation is None:
                raise PoolError("unknown or returned lease")
            if invalidate and generation == self._generation:
                self._generation += 1
                retired, self._idle = self._idle, []
            if (idle and generation == self._generation and not self._closed
                    and len(self._idle) < self._idle_limit):
                self._idle.append(conn)
            else:
                retired.append(conn)
        for item in retired:
            item.close()

    def closeall(self):
        """Drain the pool. Owners close any outstanding leases on return."""
        with self._lock:
            self._closed = True
            retired, self._idle = self._idle, []
        for conn in retired:
            conn.close()
