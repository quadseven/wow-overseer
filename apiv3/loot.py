"""GET /api/v3/loot: one capped, cursor paged page of loot stories.

The stories are the map server's public loot read, the same read
/api/loot serves, so the event query and every sentence are decided
once. This read only pages that window for a phone: at most MAX_LIMIT
stories, newest first, with a cursor naming the last story's place.

Identity is what the record carries, never a hash of a sentence that
grows: the item guid where a step recorded one, and the anchor event
row where none did, each named by its kind. The source caps are said
out loud. A window at its event row cap names older stories unknown,
a council read at its cap names council reasons unknown, and a failed
source is a partial answer with null stories, never an empty
fortnight. The council board keeps its own read and is not folded in.
"""

from __future__ import annotations

import base64
import json
import logging
import time

from . import _envelope

log = logging.getLogger(__name__)

DEFAULT_LIMIT = 30
MAX_LIMIT = 50
ID_KINDS = ("item_guid", "anchor_event")


def _one(query: dict, name: str) -> str | None:
    values = query.get(name)
    return None if not values else str(values[0])


def _limit(query: dict) -> int | None:
    raw = _one(query, "limit")
    if raw is None:
        return DEFAULT_LIMIT
    if not raw.isdigit():
        return None
    value = int(raw)
    return value if 1 <= value <= MAX_LIMIT else None


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _story(row) -> dict | None:
    """One story in this read's shape, or None when the row is not a
    story this read can stand behind."""
    if not isinstance(row, dict):
        return None
    item = row.get("item")
    if (
        not isinstance(row.get("id"), str)
        or not row["id"]
        or row.get("id_kind") not in ID_KINDS
        or not isinstance(item, dict)
        or not _whole(item.get("entry"))
        or not isinstance(item.get("name"), str)
        or not isinstance(row.get("guild"), str)
        or not isinstance(row.get("line"), str)
        or not row["line"]
        or any(
            row.get(field) is not None and not isinstance(row.get(field), str)
            for field in ("at", "since")
        )
        or ("clip" in row and not isinstance(row["clip"], dict))
        or ("clip_note" in row and not isinstance(row["clip_note"], str))
    ):
        return None
    out = {
        field: row[field]
        for field in ("id", "id_kind", "item", "guild", "line", "at", "since")
    }
    out.update({f: row[f] for f in ("clip", "clip_note") if f in row})
    return out


def _place(row: dict) -> tuple:
    """A story's place in the window's own order: latest time, then
    recorded identity, both newest first."""
    return (row["at"] or "", row["id"])


def _cursor(row: dict) -> str:
    raw = json.dumps({"v": 1, "after": list(_place(row))}, separators=(",", ":"))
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
        or not all(isinstance(part, str) for part in after)
    ):
        return None
    return tuple(after)


def _page(limit: int, **over) -> dict:
    page = {
        "limit": limit,
        "returned": None,
        "next_cursor": None,
        "more_in_window": None,
        "source_rows": None,
        "source_row_limit": None,
        "source_at_limit": None,
        "council_at_limit": None,
    }
    page.update(over)
    return page


def _failed(now_at: int, limit: int) -> dict:
    data = {"stories": None, "empty": None, "basis": None, "page": _page(limit)}
    sources = {"loot": _envelope.source(_envelope.FAILED, now_at)}
    return _envelope.envelope(now_at, sources, ["basis", "empty", "stories"], data)


def _answer(now_at, limit, after, payload) -> dict:
    if not isinstance(payload, dict) or not isinstance(payload.get("stories"), list):
        return _failed(now_at, limit)
    caps = ("source_rows", "source_row_limit")
    flags = ("source_at_limit", "council_at_limit")
    if not all(_whole(payload.get(f)) for f in caps) or not all(
        isinstance(payload.get(f), bool) for f in flags
    ):
        return _failed(now_at, limit)
    stories = [_story(row) for row in payload["stories"]]
    unreadable = sum(1 for story in stories if story is None)
    held = sorted(
        (story for story in stories if story is not None),
        key=_place,
        reverse=True,
    )
    shown = held if after is None else [s for s in held if _place(s) < after]
    page_stories, more = shown[:limit], len(shown) > limit
    unknowns = []
    if payload["source_at_limit"]:
        unknowns.append("stories.older_stories")
    if payload["council_at_limit"]:
        unknowns.append("stories.council_reasons")
    if unreadable:
        unknowns.append("stories.unreadable_stories")
    data = {
        "stories": page_stories,
        "empty": payload.get("empty")
        if isinstance(payload.get("empty"), str)
        else None,
        "basis": payload.get("basis")
        if isinstance(payload.get("basis"), str)
        else None,
        "page": _page(
            limit,
            returned=len(page_stories),
            next_cursor=_cursor(page_stories[-1]) if more else None,
            more_in_window=more,
            **{field: payload[field] for field in (*caps, *flags)},
        ),
    }
    state = _envelope.PARTIAL if unreadable else _envelope.OK
    sources = {"loot": _envelope.source(state, now_at)}
    return _envelope.envelope(now_at, sources, unknowns, data)


def loot(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/loot?limit=30&cursor=X - one bounded page of notable item stories, newest first, with recorded identity."""
    limit = _limit(query)
    if limit is None:
        return 400, {"error": f"limit must be 1 to {MAX_LIMIT}"}
    raw = _one(query, "cursor")
    after = _after(raw) if raw is not None else None
    if raw is not None and after is None:
        return 400, {"error": "bad cursor"}
    now_at = int(time.time())
    try:
        payload = ctx.server.loot_read(limit=None)
    except Exception:  # noqa: BLE001 - one source down is a partial answer
        log.exception("v3 loot: the loot read failed")
        return 200, _failed(now_at, limit)
    return 200, _answer(now_at, limit, after, payload)


ROUTES = {"/api/v3/loot": loot}
