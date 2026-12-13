"""GET /api/v3/loot: one capped page of loot stories, newest first.

The seam is the loot story read over the map server's public loot read:
synthetic loot payloads in, the envelope a page would draw out. No
recorder or cutter behavior is here.

THE CAP IS SAID OUT LOUD. At most MAX_LIMIT stories, newest first,
with a cursor naming the last story's place. A failed read answers
partial with null stories, never an empty shelf, and no exception
words ride here.
"""

from __future__ import annotations

import base64
import json
import logging
import time

from apiv2._context import shared_build

from . import _envelope

log = logging.getLogger(__name__)

DEFAULT_LIMIT = 30
MAX_LIMIT = 50
TTL_SECONDS = 5.0
STALE_SECONDS = 30.0


def _one(query: dict, name: str) -> str | None:
    values = query.get(name)
    return None if not values else str(values[0])


def _repeated(query: dict) -> bool:
    return any(len(query.get(name) or ()) > 1 for name in ("limit", "cursor"))


def _limit(query: dict) -> int | None:
    raw = _one(query, "limit")
    if raw is None:
        return DEFAULT_LIMIT
    if len(raw) > 2 or not raw.isascii() or not raw.isdigit():
        return None
    value = int(raw)
    return value if 1 <= value <= MAX_LIMIT else None


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _place(story: dict) -> tuple:
    """A story's place in the page's own order: its at timestamp, then a
    tiebreaker so two stories of one second each hold their own place."""
    return (story.get("at") or "", story.get("item", {}).get("entry") or 0)


def _cursor(story: dict) -> str:
    raw = json.dumps({"v": 1, "after": list(_place(story))}, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def _after(raw: str) -> tuple | None:
    if len(raw) > 512:
        return None
    try:
        padded = raw + "=" * (-len(raw) % 4)
        held = json.loads(base64.urlsafe_b64decode(padded.encode()))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(held, dict) or set(held) != {"v", "after"}:
        return None
    after = held["after"]
    if (
        held["v"] != 1
        or not isinstance(after, list)
        or len(after) != 2
        or not isinstance(after[0], str)
        or not _whole(after[1])
    ):
        return None
    return (after[0], after[1])


def _page(limit: int, **over) -> dict:
    page = {
        "limit": limit,
        "returned": None,
        "next_cursor": None,
        "more_in_window": None,
    }
    page.update(over)
    return page


def _failed(now_at: int, limit: int) -> dict:
    data = {"stories": None, "empty": None, "page": _page(limit)}
    sources = {"loot": _envelope.source(_envelope.FAILED, now_at)}
    return _envelope.envelope(now_at, sources, ["stories", "empty"], data)


def _answer(now_at, limit, after, payload) -> dict:
    stories = payload.get("stories") if isinstance(payload, dict) else None
    if not isinstance(stories, list):
        return _failed(now_at, limit)
    held = sorted((s for s in stories if isinstance(s, dict)), key=_place, reverse=True)
    if after is not None:
        held = [s for s in held if _place(s) < after]
    page_stories, more = held[:limit], len(held) > limit
    empty = payload.get("empty")
    unknowns = []
    if not isinstance(empty, str):
        unknowns.append("empty")
    if more:
        unknowns.append("stories.older_stories")
    data = {
        "stories": page_stories,
        "empty": empty if isinstance(empty, str) else None,
        "page": _page(
            limit,
            returned=len(page_stories),
            next_cursor=_cursor(page_stories[-1]) if more else None,
            more_in_window=more,
        ),
    }
    state = _envelope.PARTIAL if "empty" in unknowns else _envelope.OK
    sources = {"loot": _envelope.source(state, now_at)}
    return _envelope.envelope(now_at, sources, unknowns, data)


def loot(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/loot?limit=30&cursor=X - one bounded page of loot stories, newest first, with a stable cursor."""
    if _repeated(query):
        return 400, {"error": "a parameter may be given once"}
    limit = _limit(query)
    if limit is None:
        return 400, {"error": f"limit must be 1 to {MAX_LIMIT}"}
    raw = _one(query, "cursor")
    after = _after(raw) if raw is not None else None
    if raw is not None and after is None:
        return 400, {"error": "bad cursor"}
    try:
        now_at, payload = shared_build(
            ctx,
            "/api/v3/loot",
            lambda shared_ctx: (
                int(time.time()),
                shared_ctx.server.loot_read(shared_ctx),
            ),
            ttl=TTL_SECONDS,
            stale=STALE_SECONDS,
        )
    except (OSError, RuntimeError, ValueError, KeyError):  # noqa: BLE001 - one source down is a partial answer
        log.exception("v3 loot: the loot read failed")
        return 200, _failed(int(time.time()), limit)
    return 200, _answer(now_at, limit, after, payload)


ROUTES = {"/api/v3/loot": loot}
