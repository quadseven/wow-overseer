"""A short-lived, single-flight cache for expensive GET builds.

WHY. A cold page load asks for several reads at once, and some of them build
the same thing: /api/v2/roster and /api/v2/stuck are one roster build, and
every open page polls the same handful of reads. Without this, N callers
arriving together make N identical builds against the realm, and each one is
slower for the others' load.

WHAT IT DOES. `get(key, build)` returns what `build()` returned for `key` less
than `ttl` seconds ago, or calls `build()`. Callers that arrive while a build
for the same key is running wait for it and share its result (single flight).

WHAT IT NEVER DOES:
- keep a failure. A build that raises is not stored, and a caller that waited
  on it builds for itself instead, so an error is never handed to anyone who
  did not cause it;
- grow without bound. Expired entries are dropped on every store, and past
  `max_entries` the oldest entry goes;
- run more background refreshes than `refresh_workers` at once. Refreshes run
  on one bounded thread pool. A caller that finds the pool full is answered
  with the old value and starts nothing, and the next caller tries again.

STALE WINDOW. A cache built with `stale` seconds (or a `get` given its own
`ttl` and `stale`) also keeps an entry for that long past its lifetime. A
caller inside that window is answered at once with the old value, and one
background build refreshes it; callers that arrive meanwhile get the old value
too. A refresh that fails keeps the old value and is tried again by the next
caller. Beyond the window a caller waits for a build, as before. `stale` is 0
by default, so a cache without it behaves as it always did.

READERS. A build that reads from the database is run by `share(key, build)`,
which opens a reader from `open_reader` for each build (the foreground one and
every background refresh), passes it to `build(reader)` and closes it when the
build returns or raises. No refresh ever uses a reader that a request already
closed.

`peek(key)` returns the kept value without building anything, when there is
one inside its keep window (fresh or stale). The read-only listener uses it to
answer a route that must not run on that port.

The clock is injectable so the expiry is tested without sleeping.
"""

from __future__ import annotations

import concurrent.futures
import threading
import time
from typing import Any, Callable


class _Flight:
    """One build in progress: waiters block on `done`."""

    def __init__(self) -> None:
        self.done = threading.Event()
        self.ok = False
        self.value: Any = None


class ReadCache:
    def __init__(
        self,
        ttl: float,
        max_entries: int = 64,
        clock: Callable[[], float] = time.monotonic,
        stale: float = 0.0,
        refresh_workers: int = 4,
        open_reader: Callable[[], Any] | None = None,
        build_context: Callable[[], Any] | None = None,
    ) -> None:
        self.ttl = ttl
        self.stale = stale
        self.max_entries = max_entries
        self.refresh_workers = max(1, int(refresh_workers))
        self._clock = clock
        self._open_reader = open_reader
        self._build_context = build_context
        self._lock = threading.Lock()
        self._entries: dict = {}  # key -> (fresh_until, keep_until, value)
        self._flights: dict = {}  # key -> _Flight
        self._refreshing = 0  # background refreshes started and not yet done
        self._pool: concurrent.futures.ThreadPoolExecutor | None = None

    def get(
        self,
        key: str,
        build: Callable[[], Any],
        ttl: float | None = None,
        stale: float | None = None,
    ) -> Any:
        """build()'s value for `key`, from the last `ttl` seconds when there is one.

        `ttl` and `stale` default to the cache's own; a path may pass its own.
        """
        ttl = self.ttl if ttl is None else ttl
        stale = self.stale if stale is None else stale
        refresh = False
        with self._lock:
            now = self._clock()
            hit = self._entries.get(key)
            if hit is not None and now < hit[0]:
                return hit[2]
            flight = self._flights.get(key)
            if hit is not None and now < hit[1]:
                # Inside the stale window: answer now, refresh once if a
                # worker is free. Over the cap the old answer is still right;
                # the next caller starts the refresh instead.
                if flight is not None or self._refreshing >= self.refresh_workers:
                    return hit[2]
                flight = self._flights[key] = _Flight()
                self._refreshing += 1
                refresh = True
                leader = False
            else:
                leader = flight is None
                if leader:
                    flight = self._flights[key] = _Flight()
        if refresh:
            self._submit_refresh(key, build, ttl, stale, flight)
            return hit[2]
        if not leader:
            flight.done.wait()
            if flight.ok:
                return flight.value
            # The build this caller waited on failed: try once more on its
            # own, exactly as it would have without the cache.
            return self._run_build(build)
        try:
            value = self._run_build(build)
            flight.ok, flight.value = True, value
            self._store(key, value, ttl, stale, flight)
            return value
        finally:
            with self._lock:
                self._drop_flight(key, flight)
            flight.done.set()

    def _run_build(self, build: Callable[[], Any]) -> Any:
        if self._build_context is None:
            return build()
        with self._build_context():
            return build()

    def _drop_flight(self, key: str, flight: _Flight) -> None:
        """Forget `flight` for `key` if it is still the key's flight. Hold the lock.

        A discard may have dropped it already, and a newer flight may own the key.
        """
        if self._flights.get(key) is flight:
            self._flights.pop(key)

    def share(
        self,
        key: str,
        build: Callable[[Any], Any],
        ttl: float | None = None,
        stale: float | None = None,
    ) -> Any:
        """`get` for a build that reads: each build gets a reader it owns.

        `build(reader)` runs inside `open_reader()`, so a refresh in the
        background opens and closes its own reader, never a request's.
        """
        if self._open_reader is None:
            raise RuntimeError("share needs an open_reader")
        opener = self._open_reader

        def run() -> Any:
            with opener() as reader:
                return build(reader)

        return self.get(key, run, ttl=ttl, stale=stale)

    def peek(self, key: str) -> Any:
        """The kept value for `key` while its keep window runs, or None. Never builds."""
        with self._lock:
            hit = self._entries.get(key)
            if hit is None or self._clock() >= hit[1]:
                return None
            return hit[2]

    def _executor(self) -> concurrent.futures.ThreadPoolExecutor:
        with self._lock:
            if self._pool is None:
                self._pool = concurrent.futures.ThreadPoolExecutor(
                    max_workers=self.refresh_workers,
                    thread_name_prefix="readcache-refresh",
                )
            return self._pool

    def _submit_refresh(self, key, build, ttl, stale, flight) -> None:
        try:
            self._executor().submit(self._refresh, key, build, ttl, stale, flight)
        except RuntimeError:
            # The pool was closed under us: give the flight back, keep the old value.
            self._finish_refresh(key, flight)

    def _finish_refresh(self, key, flight) -> None:
        with self._lock:
            self._drop_flight(key, flight)
            self._refreshing -= 1
        flight.done.set()

    def _refresh(self, key, build, ttl, stale, flight) -> None:
        """One background build for a stale entry. A failure keeps the old one."""
        try:
            value = self._run_build(build)
            flight.ok, flight.value = True, value
            self._store(key, value, ttl, stale, flight)
        except Exception:
            pass
        finally:
            self._finish_refresh(key, flight)

    def _store(
        self,
        key: str,
        value: Any,
        ttl: float,
        stale: float = 0.0,
        flight: _Flight | None = None,
    ) -> None:
        with self._lock:
            # A discarded build must not restore an answer from before a write.
            if flight is not None and self._flights.get(key) is not flight:
                return
            now = self._clock()
            for k in [k for k, e in self._entries.items() if e[1] <= now]:
                del self._entries[k]
            self._entries.pop(key, None)
            while len(self._entries) >= self.max_entries:
                del self._entries[next(iter(self._entries))]
            if ttl > 0:
                self._entries[key] = (now + ttl, now + ttl + max(stale, 0.0), value)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def close(self, wait: bool = True) -> None:
        """Stop the refresh pool. A later stale read starts a new one."""
        with self._lock:
            pool, self._pool = self._pool, None
        if pool is not None:
            pool.shutdown(wait=wait)

    def discard(self, key: str) -> None:
        """Forget one key's kept value, leaving the other keys alone.

        A read that a write on the same path invalidates uses this so the
        next caller builds fresh instead of being served the answer from
        before the write, without dropping every other shared read.
        """
        with self._lock:
            self._entries.pop(key, None)
            self._flights.pop(key, None)
