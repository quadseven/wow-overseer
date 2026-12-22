"""The level 60 loot catalog for the pre-raid plan, built once per process (wow-overseer#3900).

WHY. preraid's catalog is the one read on the raid readiness path that is slow
on a cold map process: the drop, anchor, reward and item reads over every level
60 loot table. It used to run on the request's own cursor, so a timeout took
the whole readiness answer down with it (a 503), a failed build was never
kept, and concurrent cold requests each ran the same work.

WHAT IT DOES. A CatalogFlight runs one build at a time on a background thread
with its own read session, and every caller shares it (single flight):

- `start()` begins a build if none is running and the catalog is not known.
  It never blocks, so the readiness handler can start it before its base reads.
- `get(timeout)` waits at most `timeout` seconds and returns (catalog, state).
  State is READY (the catalog is kept for the process), BUILDING (still
  running when the wait ended) or UNAVAILABLE (the last build failed or came
  back empty; no build is started again until `backoff` seconds have passed).

WHAT IT NEVER DOES:
- keep a failure or an empty catalog: a caller is told UNAVAILABLE and never
  handed a `{}` that reads as a finished plan;
- start a second build while one is still running, so a slow realm cannot
  stack cold work;
- block a caller past its timeout, so the base readiness answer is never held
  for the catalog.

The clock is injectable so the backoff is tested without sleeping.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable

import readtimeout

log = logging.getLogger("wow-map")

READY = "ready"
BUILDING = "building"
UNAVAILABLE = "unavailable"


class _Flight:
    """One build in progress: waiters block on `done`."""

    def __init__(self) -> None:
        self.done = threading.Event()
        self.ok = False


class CatalogFlight:
    def __init__(
        self,
        build: Callable[[], dict],
        wait: float = 3.0,
        backoff: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._build = build
        self.wait = wait
        self.backoff = backoff
        self._clock = clock
        self._lock = threading.Lock()
        self._value: dict | None = None
        self._flight: _Flight | None = None
        self._failed_at: float | None = None
        self.reason = ""

    def start(self) -> None:
        """Begin a build unless one is running or the catalog is known. Never blocks."""
        with self._lock:
            self._launch_locked()

    def get(self, timeout: float | None = None) -> tuple[dict, str]:
        """The catalog and its state, waiting at most `timeout` (default `wait`)."""
        with self._lock:
            if self._value is not None:
                return self._value, READY
            if self._flight is None and not self._launch_locked():
                return {}, UNAVAILABLE
            flight = self._flight
        flight.done.wait(self.wait if timeout is None else timeout)
        if not flight.done.is_set():
            return {}, BUILDING
        with self._lock:
            if flight.ok and self._value is not None:
                return self._value, READY
        return {}, UNAVAILABLE

    def _launch_locked(self) -> bool:
        """Start a build if allowed. False while a failure is inside its backoff."""
        if self._value is not None or self._flight is not None:
            return True
        if (
            self._failed_at is not None
            and self._clock() - self._failed_at < self.backoff
        ):
            return False
        flight = _Flight()
        self._flight = flight
        threading.Thread(
            target=self._run, args=(flight,), name="preraid-catalog", daemon=True
        ).start()
        return True

    def _run(self, flight: _Flight) -> None:
        value: Any = None
        try:
            value = self._build()
        except Exception as exc:  # noqa: BLE001 - every failure is the same answer here
            self.reason = (
                "the read timed out"
                if readtimeout.is_read_timeout(exc)
                else "the read failed"
            )
            log.warning("preraid catalog unavailable: %s", self.reason, exc_info=True)
        else:
            if not value:
                self.reason = "the realm returned no loot"
                log.warning("preraid catalog unavailable: %s", self.reason)
        finally:
            # EVERY end of a build releases the waiters and clears the flight,
            # whatever it raised: a build that dies on anything at all is a
            # failure to retry after the backoff, never a flight that wedges
            # the catalog in `building` until the process restarts.
            with self._lock:
                if value:
                    self._value = value
                    self.reason = ""
                    flight.ok = True
                else:
                    self._failed_at = self._clock()
                self._flight = None
                flight.done.set()
