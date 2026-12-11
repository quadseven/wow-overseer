"""GET /api/v3/search?q=&limit=: global search in the v3 envelope.

The source is the search that already exists (apiv2.search), in process: five
groups capped per group, the query text only ever a bound LIKE pattern with
its wildcards escaped, every statement limited and time-bounded, and answers
kept for a minute. There is no per-keystroke fanout to add and no index to
keep fresh, so this module adds only what v3 owes a caller:

  validation   q is required, normalised, printable and at most the source's
               own length (never silently truncated); limit is a whole
               number from 1 to the source's per-group cap; unknown or
               repeated parameters are a 400
  honesty      a query too short to search is a `none` source with empty
               groups, and a failed source is null groups named in the
               unknowns, never an empty answer a page could draw as no
               results, and never an exception's words
  bytes        a measured answer is kept here for the source's own minute,
               keyed by the normalised query and limit and bounded like the
               source's cache, generated_at stamped inside it, so a repeat
               reads identical bytes and the shared send's ETag can answer
               a 304. A failure is never kept.
"""

from __future__ import annotations

import logging
import threading
import time

from apiv2 import search as search_read

from . import _envelope

log = logging.getLogger(__name__)

GROUPS = search_read.GROUPS
TTL = search_read.TTL
CACHE_MAX = search_read.CACHE_MAX

_cache: dict[tuple[str, int], tuple[float, dict]] = {}
_lock = threading.Lock()


def _one(query: dict, key: str) -> str | None:
    """The one value `key` carries, or None when it is absent or repeated."""
    values = query.get(key)
    if not values or len(values) != 1:
        return None
    return values[0]


def _validated(query: dict) -> tuple[tuple[str, int] | None, dict | None]:
    """((the normalised query, the limit), None), or (None, the 400)."""
    if set(query) - {"q", "limit"}:
        return None, {"error": "only q and limit are accepted"}
    raw = _one(query, "q")
    if raw is None:
        return None, {"error": "say q= once"}
    q = " ".join(str(raw).split()).lower()
    if len(q) > search_read.MAX_CHARS or not q.isprintable():
        return None, {
            "error": "q is at most %d printable characters" % search_read.MAX_CHARS
        }
    if "limit" not in query:
        return (q, search_read.CAP), None
    asked = _one(query, "limit") or ""
    if len(asked) > 10 or not asked.isascii() or not asked.isdigit():
        return None, {"error": "limit is a whole number"}
    limit = int(asked)
    if not 1 <= limit <= search_read.CAP:
        return None, {"error": "limit is 1 to %d" % search_read.CAP}
    return (q, limit), None


def _answer(q: str, limit: int, state: str, groups: dict, now_at: int) -> dict:
    unknowns = [group for group in GROUPS if groups[group] is None]
    return _envelope.envelope(
        now_at,
        {"search": _envelope.source(state, now_at)},
        unknowns,
        {"q": q, "limit": limit, **groups},
    )


def _measured(q: str, limit: int, ctx, now_at: int) -> dict | None:
    """The envelope for a real search, or None when the source failed."""
    try:
        code, payload = search_read.search({"q": [q]}, ctx)
        if code != 200 or not isinstance(payload, dict):
            raise OSError("search answered %d" % code)
        groups = {}
        for group in GROUPS:
            rows = payload.get(group)
            if not isinstance(rows, list):
                raise OSError("search answered no %s list" % group)
            groups[group] = rows[:limit]
    except Exception:  # noqa: BLE001 - a failed source is null groups
        log.exception("v3 search: the search read failed")
        return None
    return _answer(q, limit, _envelope.OK, groups, now_at)


def _cached(key: tuple[str, int], now: float) -> dict | None:
    with _lock:
        hit = _cache.get(key)
        return hit[1] if hit and now - hit[0] < TTL else None


def _keep(key: tuple[str, int], now: float, payload: dict) -> None:
    with _lock:
        _cache.pop(key, None)
        _cache[key] = (now, payload)
        while len(_cache) > CACHE_MAX:
            _cache.pop(next(iter(_cache)))


def search(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/search?q=&limit= - the app's global search, bounded and enveloped."""
    asked, err = _validated(query)
    if err is not None:
        return 400, err
    q, limit = asked
    now_at = int(time.time())
    if len(q) < search_read.MIN_CHARS:
        empty = {group: [] for group in GROUPS}
        return 200, _answer(q, limit, _envelope.NONE, empty, now_at)
    started = time.monotonic()
    hit = _cached((q, limit), started)
    if hit is not None:
        return 200, hit
    got = _measured(q, limit, ctx, now_at)
    if got is None:
        missing = {group: None for group in GROUPS}
        return 200, _answer(q, limit, _envelope.FAILED, missing, now_at)
    _keep((q, limit), started, got)
    return 200, got


ROUTES = {"/api/v3/search": search}
