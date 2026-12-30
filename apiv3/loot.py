"""GET /api/v3/loot: one capped, cursor-paged page of notable loot stories.

The stories come from map_server's public loot_read seam, the same read
/api/loot serves, so the query, story grouping, sentences and recorded
identities are decided once. This route only pages those stories for a
phone: at most MAX_LIMIT stories, newest first, with a cursor naming the
last story's place so a newer story landing at the head moves no page
already being read.

THE CAP IS SAID OUT LOUD. The event read holds at most LOOT_EVENT_LIMIT
rows. When the source returns that many rows, older stories are named
unknown (`stories.older_stories`) while `sources.loot.state` stays `ok`
and `partial` stays `false`: hitting the rolling event cap is the normal
steady state on a busy realm, not a degraded source. A failed source is a
partial answer with null stories and named unknowns, never an empty list,
and no exception words ride here. The loot council board stays out of this
page.

CURSOR ORDERING DECISION. Stories sort newest-first by `(at, id_kind, id)`.
Because `at` is the latest step time of a story, an unseen older story that
gains a new step between page 1 and page 2 moves above page 1's cursor and
is skipped for that paging session (never duplicated).

NAMED ITEM AND CLIP FIELDS. This read stands behind `ITEM_REQUIRED_FIELDS`
(`entry`, `name`, `quality`, `quality_name`), `ITEM_OPTIONAL_FIELDS`
(`ilvl`, `icon`, `wowhead`, `slot`, `subclass`), `CLIP_REQUIRED_FIELDS`
(`url`, `kind`), `CLIP_OPTIONAL_FIELDS` (`view_note`), and optional string
`clip_note`. Unlisted keys (such as `tooltip`) are stripped; wrong types
turn that story into one unreadable story in a partial 200 answer.
"""

from __future__ import annotations

import base64
import json
import logging
import time

import lootstory
from apiv2._context import shared_build

from . import _envelope

log = logging.getLogger(__name__)

DEFAULT_LIMIT = 30
MAX_LIMIT = 50
DEFAULT_SOURCE_LIMIT = 2000
TTL_SECONDS = 5.0
STALE_SECONDS = 30.0
_ID_KINDS = (lootstory.ID_KIND_ITEM_GUID, lootstory.ID_KIND_EVENT)
ITEM_REQUIRED_FIELDS = ("entry", "name", "quality", "quality_name")
ITEM_OPTIONAL_FIELDS = ("ilvl", "icon", "wowhead", "slot", "subclass")
CLIP_REQUIRED_FIELDS = ("url", "kind")
CLIP_OPTIONAL_FIELDS = ("view_note",)
_ITEM_TEXT = ("name", "quality_name")
_ITEM_EXTRA_TEXT = ("icon", "slot", "subclass")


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


def _item(raw) -> dict | None:
    if not isinstance(raw, dict):
        return None
    if not _whole(raw.get("entry")) or raw["entry"] < 0:
        return None
    if not _whole(raw.get("quality")) or raw["quality"] < 0:
        return None
    if not all(isinstance(raw.get(field), str) for field in _ITEM_TEXT):
        return None
    out = {
        "entry": raw["entry"],
        "name": raw["name"],
        "quality": raw["quality"],
        "quality_name": raw["quality_name"],
    }
    if "ilvl" in raw and raw["ilvl"] is not None:
        if not _whole(raw["ilvl"]) or raw["ilvl"] < 0:
            return None
        out["ilvl"] = raw["ilvl"]
    if "wowhead" in raw and raw["wowhead"] is not None:
        if not isinstance(raw["wowhead"], str) or not raw["wowhead"].startswith(
            "https://"
        ):
            return None
        out["wowhead"] = raw["wowhead"]
    for field in _ITEM_EXTRA_TEXT:
        if field in raw and raw[field] is not None:
            if not isinstance(raw[field], str):
                return None
            out[field] = raw[field]
    return out


def _clip(raw) -> dict | None:
    if not isinstance(raw, dict):
        return None
    url = raw.get("url")
    kind = raw.get("kind")
    if (
        not isinstance(url, str)
        or not (url.startswith("/clips/") or url.startswith("https://"))
        or not isinstance(kind, str)
        or not kind
    ):
        return None
    out = {"url": url, "kind": kind}
    if "view_note" in raw and raw["view_note"] is not None:
        if not isinstance(raw["view_note"], str):
            return None
        out["view_note"] = raw["view_note"]
    return out


def _story(row) -> dict | None:
    """One story in this read's shape, or None when the row lacks a recorded
    identity or valid fields."""
    if not isinstance(row, dict):
        return None
    ident = row.get("id")
    id_kind = row.get("id_kind")
    if not _whole(ident) or ident < 1 or id_kind not in _ID_KINDS:
        return None
    if not isinstance(row.get("line"), str) or not row["line"]:
        return None
    if not isinstance(row.get("guild"), str):
        return None
    if not isinstance(row.get("at"), str) or not row["at"]:
        return None
    if not isinstance(row.get("since"), str) or not row["since"]:
        return None
    item = _item(row.get("item"))
    if item is None:
        return None
    out = {
        "id": ident,
        "id_kind": id_kind,
        "item": item,
        "guild": row["guild"],
        "line": row["line"],
        "at": row["at"],
        "since": row["since"],
    }
    if "clip" in row and row["clip"] is not None:
        clip = _clip(row["clip"])
        if clip is None:
            return None
        out["clip"] = clip
    if "clip_note" in row and row["clip_note"] is not None:
        if not isinstance(row["clip_note"], str):
            return None
        out["clip_note"] = row["clip_note"]
    return out


def _place(row: dict) -> tuple[str, str, int]:
    """A story's place in newest-first order: event time, id_kind, then id.

    Because `at` advances when a story gains a new step, an unseen story that
    moves above page 1's cursor between pages is skipped for that session.
    """
    return (row["at"], row["id_kind"], row["id"])


def _cursor(row: dict) -> str:
    raw = json.dumps({"v": 1, "after": list(_place(row))}, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def _after(raw: str) -> tuple[str, str, int] | None:
    if not raw or len(raw) > 512 or not raw.isascii():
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
        not _whole(held["v"])
        or held["v"] != 1
        or not isinstance(after, list)
        or len(after) != 3
        or not isinstance(after[0], str)
        or after[1] not in _ID_KINDS
        or not _whole(after[2])
        or after[2] < 1
    ):
        return None
    return (after[0], after[1], after[2])


def _page(limit: int, source_limit: int | None = DEFAULT_SOURCE_LIMIT, **over) -> dict:
    page = {
        "limit": limit,
        "returned": None,
        "next_cursor": None,
        "more_in_window": None,
        "source_limit": source_limit,
        "source_rows": None,
        "source_stories": None,
        "source_at_limit": None,
    }
    page.update(over)
    return page


def _failed(now_at: int, limit: int) -> dict:
    data = {
        "stories": None,
        "empty": None,
        "basis": None,
        "page": _page(limit),
    }
    sources = {"loot": _envelope.source(_envelope.FAILED, now_at)}
    return _envelope.envelope(now_at, sources, ["stories", "empty", "basis"], data)


def _source_cap(
    payload: dict, unknowns: list[str]
) -> tuple[int | None, int | None, bool | None]:
    if "source_limit" not in payload or payload["source_limit"] is None:
        source_limit: int | None = DEFAULT_SOURCE_LIMIT
    else:
        raw_limit = payload["source_limit"]
        if _whole(raw_limit) and raw_limit > 0:
            source_limit = raw_limit
        else:
            source_limit = None
            unknowns.append("page.source_limit")

    raw_rows = payload.get("source_rows")
    if _whole(raw_rows) and raw_rows >= 0:
        if source_limit is None:
            unknowns.append("page.source_at_limit")
            return None, raw_rows, None
        at_limit = raw_rows >= source_limit
        if at_limit:
            unknowns.append("stories.older_stories")
        return source_limit, raw_rows, at_limit
    unknowns.extend(["page.source_rows", "page.source_at_limit"])
    return source_limit, None, None


def _answer(now_at: int, limit: int, after, payload) -> dict:
    rows = payload.get("stories") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return _failed(now_at, limit)
    checked = [_story(row) for row in rows]
    unreadable = sum(1 for item in checked if item is None)
    held = [item for item in checked if item is not None]
    shown = sorted(held, key=_place, reverse=True)
    if after is not None:
        shown = [item for item in shown if _place(item) < after]
    page_stories, more = shown[:limit], len(shown) > limit

    unknowns: list[str] = []
    source_limit, source_rows, at_limit = _source_cap(payload, unknowns)
    if unreadable:
        unknowns.extend(["stories.unreadable_stories", "page.source_stories"])
    empty = payload.get("empty")
    if not isinstance(empty, str):
        unknowns.append("empty")
    basis = payload.get("basis")
    if not isinstance(basis, str):
        unknowns.append("basis")

    data = {
        "stories": page_stories,
        "empty": empty if isinstance(empty, str) else None,
        "basis": basis if isinstance(basis, str) else None,
        "page": _page(
            limit,
            source_limit=source_limit,
            returned=len(page_stories),
            next_cursor=_cursor(page_stories[-1]) if more else None,
            more_in_window=more,
            source_rows=source_rows,
            source_stories=None if unreadable else len(held),
            source_at_limit=at_limit,
        ),
    }
    has_partial = bool(unreadable) or any(
        key in unknowns
        for key in (
            "empty",
            "basis",
            "page.source_limit",
            "page.source_rows",
            "page.source_at_limit",
        )
    )
    state = _envelope.PARTIAL if has_partial else _envelope.OK
    sources = {"loot": _envelope.source(state, now_at)}
    return _envelope.envelope(now_at, sources, unknowns, data)


def loot(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/loot?limit=30&cursor=X - one bounded page of notable loot stories, newest first, with a stable cursor."""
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
            "/api/v3/loot:stories",
            lambda shared_ctx: (
                int(time.time()),
                shared_ctx.server.loot_read(shared_ctx, limit=None),
            ),
            ttl=TTL_SECONDS,
            stale=STALE_SECONDS,
        )
    except Exception:  # noqa: BLE001 - one source down is a partial answer
        log.exception("v3 loot: the loot read failed")
        return 200, _failed(int(time.time()), limit)
    return 200, _answer(now_at, limit, after, payload)


ROUTES = {"/api/v3/loot": loot}
