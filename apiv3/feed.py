"""One filtered page of the v2 chronicle, with the scope applied before the cap.

The chronicle owns the seven-day guild window and any clip links. A kind
filter narrows that window, so a full source can leave older matches unknown
even when the measured page is empty. more_in_window only refers to rows we
can actually page to. The cursor names a position, not a list offset.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from collections import Counter

from apiv2 import _scope
from apiv2 import chronicle as chronicle_read

from . import _envelope

log = logging.getLogger(__name__)

KINDS = ("first_kill", "level", "clear", "run", "death")
DEFAULT_LIMIT = 30
MAX_LIMIT = 50


def _limit(raw: str) -> int | None:
    if not re.fullmatch(r"[0-9]{1,2}", raw):
        return None
    value = int(raw)
    return value if 1 <= value <= MAX_LIMIT else None


def _kinds(values: list[str] | tuple[str, ...]) -> list[str] | None:
    asked = {part.strip() for value in values for part in value.split(",")}
    if not asked or not asked.issubset(KINDS):
        return None
    return [kind for kind in KINDS if kind in asked]


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _readable(row) -> bool:
    if not isinstance(row, dict) or row.get("kind") not in KINDS:
        return False
    if not _whole(row.get("at")) or not 0 <= row["at"] < 10**20:
        return False
    if not isinstance(row.get("who"), list) or not all(
        isinstance(name, str) for name in row["who"]
    ):
        return False
    if not all(isinstance(row.get(k), str) and row[k] for k in ("guild", "text")):
        return False
    optional = {"place": str, "clip_note": str, "clip": dict, "clips": list}
    return all(isinstance(row[k], t) for k, t in optional.items() if k in row) and (
        "run" not in row or _whole(row["run"])
    )


def _digest(parts: tuple) -> str:
    return hashlib.sha256(
        json.dumps(parts, separators=(",", ":")).encode()
    ).hexdigest()[:32]


def _identity(row: dict) -> tuple:
    # The ledger may finish a clip between reads. That changes the story's
    # fields, never which event it belongs to. Runs already have a primary key.
    if "run" in row:
        return ("run", row["run"])
    return (
        row["kind"],
        row["guild"],
        row["at"],
        row.get("place"),
        tuple(row["who"]),
        row["text"],
    )


def _place(item: dict) -> tuple:
    return (-item["at"], item["id"])


def _cursor(guild: str, kinds: list, at: int, ident: str) -> str:
    # Keep the token independent of the length of a story or its clip links.
    scope = _digest((guild, kinds, at, ident))
    return f"{at}.{ident}.{scope}"


def _after(raw: str, guild: str, kinds: list) -> tuple | None:
    match = re.fullmatch(r"([0-9]{1,20})\.([0-9a-f]{32})\.[0-9a-f]{32}", raw)
    if not match:
        return None
    at, ident = int(match[1]), match[2]
    if raw != _cursor(guild, kinds, at, ident):
        return None
    return (-at, ident)


def _page(limit: int, **over) -> dict:
    return {
        "limit": limit,
        "returned": None,
        "next_cursor": None,
        "more_in_window": None,
        "source_days": None,
        "source_limit": chronicle_read.LIMIT,
        "source_items": None,
        "source_at_limit": None,
        **over,
    }


def _failed(now_at: int, guild: str, kinds: list, limit: int) -> dict:
    data = {
        "guild": guild or None,
        "guilds": None,
        "kinds": kinds,
        "items": None,
        "page": _page(limit),
    }
    sources = {"chronicle": _envelope.source(_envelope.FAILED, now_at)}
    unknowns = [
        "guilds",
        "items",
        "page.returned",
        "page.more_in_window",
        "page.source_days",
        "page.source_items",
        "page.source_at_limit",
    ]
    return _envelope.envelope(now_at, sources, unknowns, data)


def _answer(now_at, guild, kinds, limit, after, payload) -> dict:
    rows = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return _failed(now_at, guild, kinds, limit)

    # v2 has no event key for some stories. Number indistinguishable
    # occurrences within their own group so even identical rows survive.
    counts = Counter()
    shown = []
    unreadable = False
    for row in rows:
        if not _readable(row):
            unreadable = True
            continue
        if row["kind"] not in kinds or (guild and row["guild"] != guild):
            continue
        key = _identity(row)
        item = {**row, "id": _digest((key, counts[key]))}
        counts[key] += 1
        if after is None or _place(item) > after:
            shown.append(item)
    shown.sort(key=_place)
    items, more = shown[:limit], len(shown) > limit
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
        "items": items,
        "page": _page(
            limit,
            returned=len(items),
            next_cursor=_cursor(guild, kinds, items[-1]["at"], items[-1]["id"])
            if more
            else None,
            more_in_window=more,
            source_days=payload.get("days"),
            source_items=len(rows),
            source_at_limit=at_limit,
        ),
    }
    state = _envelope.PARTIAL if unreadable else _envelope.OK
    sources = {"chronicle": _envelope.source(state, now_at)}
    return _envelope.envelope(now_at, sources, unknowns, data)


def feed(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/feed?guild=cave&kind=level&limit=30&cursor=X - one filtered page of the guild chronicle, newest first."""
    if any(
        len(query[key]) != 1 for key in ("guild", "limit", "cursor") if key in query
    ):
        return 400, {"error": "give guild, limit and cursor once each"}
    guild = _scope.guild(ctx, query["guild"][0]) if "guild" in query else ""
    if guild is None:
        return 404, _scope.no_such_guild(ctx)
    kinds = _kinds(query.get("kind", KINDS))
    if kinds is None:
        return 400, {"error": "unknown chronicle kind", "kinds": list(KINDS)}
    limit = _limit(query["limit"][0]) if "limit" in query else DEFAULT_LIMIT
    if limit is None:
        return 400, {"error": f"limit must be 1 to {MAX_LIMIT}"}
    after = None
    if "cursor" in query:
        after = _after(query["cursor"][0], guild, kinds)
        if after is None:
            return 400, {"error": "bad cursor"}

    now_at = int(time.time())
    try:
        code, payload = chronicle_read.chronicle(
            {"guild": [guild]} if guild else {}, ctx
        )
    except Exception:  # noqa: BLE001 - a single read failure leaves the page unmeasured
        log.exception("v3 feed: the chronicle read failed")
        return 200, _failed(now_at, guild, kinds, limit)
    if code != 200:
        log.warning("v3 feed: the chronicle answered %s", code)
        return 200, _failed(now_at, guild, kinds, limit)
    return 200, _answer(now_at, guild, kinds, limit, after, payload)


ROUTES = {"/api/v3/feed": feed}
