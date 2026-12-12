"""GET /api/v3/feed: one bounded, filtered page of the guild chronicle.

The Chronicle page reads a dozen sources and stacks long sections. This is
the story part of it as one feed a phone can page through, composing the
read that already exists in process: apiv2 chronicle, whose items are first
kills, levels, clears, other ended runs and dungeon deaths, with a clip
link where the clip ledger recorded one.

WHAT IS NOT HERE, AND WHY. Loot stories, the clip shelf, guild chat, the
council and per member command activity each have their own scope, window
and rules: chat is closed channels over hours, activity is one member's
commands, and loot has no public seam a v3 module can compose yet. Folding
them into this feed would blend windows and scopes into one list that could
not say what it left out, so they stay their own reads and no event is
invented to fill a page.

THE CAP IS SAID OUT LOUD. The chronicle hands back at most its LIMIT newest
items over its window, and the kind filter runs on that window. When the
window arrives at its cap, older items, filtered ones included, are named
unknown in the envelope rather than absent, and an empty filtered page at
the cap is never a claim that nothing happened.

The cursor is the last item's place in the feed's order, bound to the guild
and kinds it was made for, so a newer item landing at the head moves no
page already being read and a cursor for other filters is refused. A failed
source is a partial answer with null items, never an empty feed.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import time

from apiv2 import _scope
from apiv2 import chronicle as chronicle_read

from . import _envelope

log = logging.getLogger(__name__)

KINDS = ("first_kill", "level", "clear", "run", "death")
DEFAULT_LIMIT = 30
MAX_LIMIT = 50
# The fields the chronicle records beyond the five every item carries.
_EXTRA = ("place", "run", "clip", "clip_note", "clips")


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


def _kinds(query: dict) -> list | None:
    values = query.get("kind")
    if not values:
        return list(KINDS)
    asked = [part.strip() for part in ",".join(str(v) for v in values).split(",")]
    if not asked or any(kind not in KINDS for kind in asked):
        return None
    return [kind for kind in KINDS if kind in asked]


def _item(row) -> dict | None:
    """One chronicle item in the feed's shape, or None when the row is not
    an item this read can stand behind."""
    if not isinstance(row, dict):
        return None
    at, who, text = row.get("at"), row.get("who"), row.get("text")
    if (
        row.get("kind") not in KINDS
        or not isinstance(at, int)
        or isinstance(at, bool)
        or not isinstance(row.get("guild"), str)
        or not isinstance(who, list)
        or not all(isinstance(name, str) for name in who)
        or not isinstance(text, str)
        or not text
    ):
        return None
    out = {
        "kind": row["kind"],
        "at": at,
        "guild": row["guild"],
        "who": list(who),
        "text": text,
    }
    extra = {field: row[field] for field in _EXTRA if field in row}
    shapes = {"place": str, "clip_note": str, "clip": dict, "clips": list}
    if any(not isinstance(extra[f], t) for f, t in shapes.items() if f in extra):
        return None
    if "run" in extra and (
        not isinstance(extra["run"], int) or isinstance(extra["run"], bool)
    ):
        return None
    out.update(extra)
    canonical = json.dumps(
        out, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return {"id": hashlib.sha256(canonical.encode()).hexdigest()[:16], **out}


def _place(row: dict) -> tuple:
    """The item's place in the feed: newest first, then a fixed order, so
    items that share a time still page without repeating or skipping."""
    return (-row["at"], row["kind"], row["guild"], row["text"], row["id"])


def _cursor(guild: str, kinds: list, row: dict) -> str:
    raw = json.dumps(
        {"v": 1, "guild": guild, "kinds": kinds, "after": list(_place(row))},
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def _after(raw: str, guild: str, kinds: list) -> tuple | None:
    """The place a cursor names, or None when it is not a cursor this read
    made for these filters."""
    if len(raw) > 2048:
        return None
    try:
        padded = raw + "=" * (-len(raw) % 4)
        held = json.loads(base64.urlsafe_b64decode(padded.encode()))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(held, dict) or set(held) != {"v", "guild", "kinds", "after"}:
        return None
    after = held["after"]
    if (
        held["v"] != 1
        or held["guild"] != guild
        or held["kinds"] != kinds
        or not isinstance(after, list)
        or len(after) != 5
        or not isinstance(after[0], int)
        or isinstance(after[0], bool)
        or not all(isinstance(part, str) for part in after[1:])
    ):
        return None
    return tuple(after)


def _page(limit: int, **over) -> dict:
    page = {
        "limit": limit,
        "returned": None,
        "next_cursor": None,
        "has_more": None,
        "source_days": None,
        "source_limit": chronicle_read.LIMIT,
        "source_items": None,
        "source_at_limit": None,
    }
    page.update(over)
    return page


def _failed(now_at: int, guild: str, kinds: list, limit: int) -> dict:
    data = {
        "guild": guild or None,
        "guilds": None,
        "kinds": kinds,
        "items": None,
        "page": _page(limit),
    }
    sources = {"chronicle": _envelope.source(_envelope.FAILED, now_at)}
    return _envelope.envelope(now_at, sources, ["guilds", "items"], data)


def _answer(now_at, guild, kinds, limit, after, payload) -> dict:
    rows = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return _failed(now_at, guild, kinds, limit)
    items = [_item(row) for row in rows]
    unreadable = sum(1 for row in items if row is None)
    # Identical records are one event said twice; the id is the record.
    held = {row["id"]: row for row in items if row is not None}
    shown = sorted((row for row in held.values() if row["kind"] in kinds), key=_place)
    if after is not None:
        shown = [row for row in shown if _place(row) > after]
    page_items, more = shown[:limit], len(shown) > limit
    at_limit = len(rows) >= chronicle_read.LIMIT
    unknowns = []
    if at_limit:
        unknowns.append("feed.older_items")
    if unreadable:
        unknowns.append("feed.unreadable_items")
    data = {
        "guild": guild or None,
        "guilds": payload.get("guilds"),
        "kinds": kinds,
        "items": page_items,
        "page": _page(
            limit,
            returned=len(page_items),
            next_cursor=_cursor(guild, kinds, page_items[-1]) if more else None,
            has_more=more,
            source_days=payload.get("days"),
            source_items=len(rows),
            source_at_limit=at_limit,
        ),
    }
    state = _envelope.PARTIAL if unreadable else _envelope.OK
    sources = {"chronicle": _envelope.source(state, now_at)}
    return _envelope.envelope(now_at, sources, unknowns, data)


def feed(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/feed?guild=X&kind=level&limit=30&cursor=X - one bounded page of the chronicle, filtered, with a stable cursor."""
    asked = (_one(query, "guild") or "").strip()
    guild = _scope.guild(ctx, asked) if asked else ""
    if asked and guild is None:
        return 404, _scope.no_such_guild(ctx)
    kinds, limit = _kinds(query), _limit(query)
    if kinds is None:
        return 400, {"error": "kind must name chronicle kinds", "kinds": list(KINDS)}
    if limit is None:
        return 400, {"error": f"limit must be 1 to {MAX_LIMIT}"}
    raw = _one(query, "cursor")
    after = _after(raw, guild, kinds) if raw is not None else None
    if raw is not None and after is None:
        return 400, {"error": "bad cursor"}
    now_at = int(time.time())
    try:
        code, payload = chronicle_read.chronicle(
            {"guild": [guild]} if guild else {}, ctx
        )
    except Exception:  # noqa: BLE001 - one source down is a partial answer
        log.exception("v3 feed: the chronicle read failed")
        return 200, _failed(now_at, guild, kinds, limit)
    if code != 200:
        log.warning("v3 feed: the chronicle read answered %d", code)
        return 200, _failed(now_at, guild, kinds, limit)
    return 200, _answer(now_at, guild, kinds, limit, after, payload)


ROUTES = {"/api/v3/feed": feed}
