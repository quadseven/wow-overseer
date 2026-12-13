"""Thread-safe bounded MySQL connection pool on top of PyMySQL.

Reuses PyMySQL connections per (host, database) across background worker
threads while preserving compatibility with both ``with _connect() as conn:``
and explicit ``conn = _connect(); ...; conn.close()`` callers.
"""

from __future__ import annotations

import logging
import os
import queue
import threading
import time
from typing import Any, Callable

import pymysql

log = logging.getLogger("overseer.dbpool")

DEFAULT_MAX_SIZE = 16
DEFAULT_IDLE_SECONDS = 300.0
DEFAULT_WAIT_TIMEOUT = 10.0

_FALSY = frozenset({"0", "false", "no", "off"})

_REGISTRY_LOCK = threading.Lock()
_POOLS: dict[tuple[str, str], ConnectionPool] = {}


def pool_enabled() -> bool:
    """Return True unless MYSQL_POOL_ENABLED is explicitly disabled."""
    raw = os.environ.get("MYSQL_POOL_ENABLED", "1").strip().lower()
    return raw not in _FALSY


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(minimum, int(raw))
    except ValueError:
        log.warning("dbpool: invalid %s=%r; using default %d", name, raw, default)
        return default


def _env_float(name: str, default: float, minimum: float = 0.0) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(minimum, float(raw))
    except ValueError:
        log.warning("dbpool: invalid %s=%r; using default %s", name, raw, default)
        return default


def _is_closed(raw: Any) -> bool:
    return not bool(getattr(raw, "open", True))


def _safe_close(raw: Any) -> None:
    try:
        raw.close()
    except Exception:
        log.debug("dbpool: ignoring error while closing raw connection", exc_info=True)


class _PooledCursor:
    """Thin cursor wrapper that marks its parent connection broken on MySQLError."""

    def __init__(self, parent: PooledConnection, cursor: Any) -> None:
        self._parent = parent
        self._cursor = cursor

    def __enter__(self) -> _PooledCursor:
        self._cursor.__enter__()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> Any:
        if exc is not None and isinstance(exc, pymysql.err.MySQLError):
            self._parent._mark_broken()
        return self._cursor.__exit__(exc_type, exc, tb)

    def execute(self, query: str, args: Any = None) -> Any:
        try:
            return self._cursor.execute(query, args)
        except pymysql.err.MySQLError:
            self._parent._mark_broken()
            raise

    def executemany(self, query: str, args: Any) -> Any:
        try:
            return self._cursor.executemany(query, args)
        except pymysql.err.MySQLError:
            self._parent._mark_broken()
            raise

    def callproc(self, procname: str, args: Any = ()) -> Any:
        try:
            return self._cursor.callproc(procname, args)
        except pymysql.err.MySQLError:
            self._parent._mark_broken()
            raise

    def fetchone(self) -> Any:
        try:
            return self._cursor.fetchone()
        except pymysql.err.MySQLError:
            self._parent._mark_broken()
            raise

    def fetchmany(self, size: int | None = None) -> Any:
        try:
            if size is None:
                return self._cursor.fetchmany()
            return self._cursor.fetchmany(size)
        except pymysql.err.MySQLError:
            self._parent._mark_broken()
            raise

    def fetchall(self) -> Any:
        try:
            return self._cursor.fetchall()
        except pymysql.err.MySQLError:
            self._parent._mark_broken()
            raise

    def close(self) -> None:
        self._cursor.close()

    def __iter__(self):
        return iter(self._cursor)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._cursor, name)


class PooledConnection:
    """Connection wrapper returned by ConnectionPool.acquire().

    Supports both ``with conn:`` and explicit ``conn.close()``; releasing the
    same wrapper multiple times is idempotent.
    """

    def __init__(self, pool: ConnectionPool, raw: Any) -> None:
        self._pool = pool
        self._raw = raw
        self._lock = threading.Lock()
        self._returned = False
        self._broken = False

    def _mark_broken(self) -> None:
        self._broken = True

    def cursor(self, *args: Any, **kwargs: Any) -> _PooledCursor:
        raw = self._raw
        if raw is None or self._returned:
            raise pymysql.err.InterfaceError("Connection already returned to pool")
        return _PooledCursor(self, raw.cursor(*args, **kwargs))

    def close(self) -> None:
        with self._lock:
            if self._returned:
                return
            self._returned = True
            raw = self._raw
            self._raw = None
            broken = self._broken
        self._pool.release(raw, broken=broken)

    def __enter__(self) -> PooledConnection:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        if exc is not None and isinstance(exc, pymysql.err.MySQLError):
            self._broken = True
        self.close()
        return False

    def __getattr__(self, name: str) -> Any:
        raw = self._raw
        if raw is None:
            raise pymysql.err.InterfaceError("Connection already returned to pool")
        return getattr(raw, name)


class ConnectionPool:
    """Bounded LIFO pool of PyMySQL connections for a single database."""

    def __init__(
        self,
        factory: Callable[[], Any],
        *,
        database: str = "acore_characters",
        max_size: int = DEFAULT_MAX_SIZE,
        idle_seconds: float = DEFAULT_IDLE_SECONDS,
        wait_timeout: float = DEFAULT_WAIT_TIMEOUT,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_size < 1:
            raise ValueError("max_size must be at least 1")
        self.database = database
        self._factory = factory
        self._max_size = max_size
        self._idle_seconds = max(0.0, float(idle_seconds))
        self._wait_timeout = max(0.0, float(wait_timeout))
        self._clock = clock
        self._idle: queue.LifoQueue[tuple[Any, float]] = queue.LifoQueue(
            maxsize=max_size
        )
        self._slots = threading.BoundedSemaphore(max_size)
        self._lock = threading.Lock()
        self._closed = False

    def acquire(self) -> PooledConnection:
        if self._closed:
            raise pymysql.err.InterfaceError(f"MySQL pool '{self.database}' is closed")
        if not self._slots.acquire(timeout=self._wait_timeout):
            raise TimeoutError(
                f"MySQL pool '{self.database}' exhausted "
                f"(max_size={self._max_size}, wait_timeout={self._wait_timeout}s)"
            )
        try:
            raw = self._checkout_idle()
            if raw is None:
                raw = self._factory()
            return PooledConnection(self, raw)
        except BaseException:
            self._slots.release()
            raise

    def _checkout_idle(self) -> Any | None:
        now = self._clock()
        while True:
            try:
                raw, returned_at = self._idle.get_nowait()
            except queue.Empty:
                return None
            if self._idle_seconds > 0 and (now - returned_at) > self._idle_seconds:
                _safe_close(raw)
                continue
            if _is_closed(raw):
                _safe_close(raw)
                continue
            try:
                raw.ping(reconnect=True)
            except (pymysql.err.MySQLError, OSError):
                _safe_close(raw)
                continue
            return raw

    def release(self, raw: Any, *, broken: bool = False) -> None:
        try:
            with self._lock:
                closed = self._closed
            if raw is None:
                return
            if broken or closed or _is_closed(raw):
                _safe_close(raw)
                return
            try:
                self._idle.put_nowait((raw, self._clock()))
            except queue.Full:
                _safe_close(raw)
        finally:
            self._slots.release()

    def close_all(self) -> None:
        with self._lock:
            self._closed = True
        while True:
            try:
                raw, _ = self._idle.get_nowait()
            except queue.Empty:
                break
            _safe_close(raw)

    @property
    def idle_count(self) -> int:
        return self._idle.qsize()


def _open_raw(database: str) -> Any:
    return pymysql.connect(
        host=os.environ.get("MYSQL_HOST", "mysql"),
        user="root",
        password=os.environ["MYSQL_ROOT_PASSWORD"],
        database=database,
        autocommit=True,
        cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=5,
        read_timeout=10,
        write_timeout=10,
    )


def get_pool(database: str = "acore_characters") -> ConnectionPool:
    """Return the shared bounded pool for (MYSQL_HOST, database)."""
    host = os.environ.get("MYSQL_HOST", "mysql")
    key = (host, database)
    with _REGISTRY_LOCK:
        pool = _POOLS.get(key)
        if pool is None or pool._closed:
            pool = ConnectionPool(
                lambda db=database: _open_raw(db),
                database=database,
                max_size=_env_int("MYSQL_POOL_MAX_SIZE", DEFAULT_MAX_SIZE, minimum=1),
                idle_seconds=_env_float(
                    "MYSQL_POOL_IDLE_SECONDS", DEFAULT_IDLE_SECONDS, minimum=0.0
                ),
                wait_timeout=_env_float(
                    "MYSQL_POOL_WAIT_TIMEOUT", DEFAULT_WAIT_TIMEOUT, minimum=0.01
                ),
            )
            _POOLS[key] = pool
        return pool


def connect(database: str = "acore_characters") -> Any:
    """Checkout a pooled connection, or open an unpooled one when disabled."""
    if not pool_enabled():
        return _open_raw(database)
    return get_pool(database).acquire()


def reset_pools() -> None:
    """Close and discard all cached pools (used on shutdown and in tests)."""
    with _REGISTRY_LOCK:
        pools = list(_POOLS.values())
        _POOLS.clear()
    for pool in pools:
        pool.close_all()
