"""GET /api/v3/clips: one capped, cursor paged page of the clip shelf.

The shelf itself is the map server's public clip shelf read, the same
read /api/clips serves, so the ledger rules, loot facts, folded cards
and clip paths are decided once. This read only pages that shelf for a
phone: at most MAX_LIMIT cards, newest first, with a cursor naming the
last card's place, so a newer clip landing at the head moves no page
already being read.

THE CAP IS SAID OUT LOUD. The shelf holds at most clipledger's
SHELF_LIMIT ready clips. A folded card counts every clip it folded, so
a shelf at that cap names older clips unknown in the envelope rather
than absent, and the last page in the window is never a claim that
nothing older was saved. A failed shelf is a partial answer with null
clips, never an empty shelf, and no exception words ride here.

Nothing else is here: no stream is invented, and the missed moments,
map, chat, council and loot stories keep their own scopes and reads.
"""

from __future__ import annotations

import base64
import json
import logging
import time

import clipledger
from apiv2._context import shared_build

from . import _envelope

log = logging.getLogger(__name__)

DEFAULT_LIMIT = 30
MAX_LIMIT = 50
TTL_SECONDS = 5.0
STALE_SECONDS = 30.0
_TEXT = ("kind", "character", "view_owner", "subject", "url")
_EXTRA_TEXT = ("icon", "context")
_EXTRA_INT = ("entry", "quality", "nth", "of", "count")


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


def _earlier(value) -> bool:
    return isinstance(value, list) and all(
        isinstance(row, dict)
        and isinstance(row.get("url"), str)
        and row["url"].startswith(clipledger.CLIPS_PATH)
        and (row.get("at") is None or isinstance(row.get("at"), str))
        for row in value
    )


def _extras(row: dict) -> dict | None:
    out = {}
    for field in _EXTRA_TEXT:
        if field in row:
            if not isinstance(row[field], str):
                return None
            out[field] = row[field]
    for field in _EXTRA_INT:
        if field in row:
            if not _whole(row[field]) or row[field] < 0:
                return None
            out[field] = row[field]
    if "poster" in row:
        if not isinstance(row["poster"], str) or not row["poster"].startswith(
            clipledger.CLIPS_PATH
        ):
            return None
        out["poster"] = row["poster"]
    if "earlier" in row:
        if not _earlier(row["earlier"]):
            return None
        out["earlier"] = [
            {"url": old["url"], "at": old.get("at")} for old in row["earlier"]
        ]
    return out


def _clip(row) -> dict | None:
    """One shelf card in this read's shape, or None when the row is not
    a card this read can stand behind."""
    if not isinstance(row, dict) or not _whole(row.get("id")) or row["id"] < 1:
        return None
    if not all(isinstance(row.get(field), str) for field in _TEXT):
        return None
    if not row["url"].startswith(clipledger.CLIPS_PATH):
        return None
    if row.get("at") is not None and not isinstance(row.get("at"), str):
        return None
    extras = _extras(row)
    if extras is None:
        return None
    if "count" in extras and extras["count"] != 1 + len(extras.get("earlier", [])):
        return None
    out = {"id": row["id"], "at": row.get("at")}
    out.update({field: row[field] for field in _TEXT})
    out.update(extras)
    return out


def _place(row: dict) -> tuple:
    """A card's place in the shelf's own order: event time, then id,
    both newest first, exactly as the shelf sorted them."""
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
        or not isinstance(after[0], str)
        or not _whole(after[1])
    ):
        return None
    return tuple(after)


def _page(limit: int, **over) -> dict:
    page = {
        "limit": limit,
        "returned": None,
        "next_cursor": None,
        "more_in_window": None,
        "source_limit": clipledger.SHELF_LIMIT,
        "source_clips": None,
        "source_at_limit": None,
    }
    page.update(over)
    return page


def _failed(now_at: int, limit: int) -> dict:
    data = {"clips": None, "empty": None, "page": _page(limit)}
    sources = {"clips": _envelope.source(_envelope.FAILED, now_at)}
    return _envelope.envelope(now_at, sources, ["clips", "empty"], data)


def _answer(now_at, limit, after, payload) -> dict:
    rows = payload.get("clips") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return _failed(now_at, limit)
    cards = [_clip(row) for row in rows]
    unreadable = sum(1 for card in cards if card is None)
    held = [card for card in cards if card is not None]
    # A folded card is every clip it folded, so the cap is judged on
    # clips, not cards.
    counted = sum(card.get("count") or 1 for card in held)
    # An unreadable row may have folded any number of clips, so neither
    # the exact source count nor the at-cap claim was measured.
    source_clips = None if unreadable else counted
    at_limit = None if unreadable else counted >= clipledger.SHELF_LIMIT
    shown = sorted(held, key=_place, reverse=True)
    if after is not None:
        shown = [card for card in shown if _place(card) < after]
    page_cards, more = shown[:limit], len(shown) > limit
    unknowns = []
    if at_limit:
        unknowns.append("clips.older_clips")
    if unreadable:
        unknowns += [
            "clips.unreadable_clips",
            "page.source_at_limit",
            "page.source_clips",
        ]
    empty = payload.get("empty")
    if not isinstance(empty, str):
        unknowns.append("empty")
    data = {
        "clips": page_cards,
        "empty": empty if isinstance(empty, str) else None,
        "page": _page(
            limit,
            returned=len(page_cards),
            next_cursor=_cursor(page_cards[-1]) if more else None,
            more_in_window=more,
            source_clips=source_clips,
            source_at_limit=at_limit,
        ),
    }
    state = _envelope.PARTIAL if unreadable or "empty" in unknowns else _envelope.OK
    sources = {"clips": _envelope.source(state, now_at)}
    return _envelope.envelope(now_at, sources, unknowns, data)


def clips(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/clips?limit=30&cursor=X - one bounded page of the saved clip shelf, newest first, with a stable cursor."""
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
        # The shelf and its clock are shared; paging happens outside, so
        # every limit and cursor in the window reads one shelf and a
        # repeat request returns identical bytes for the validator.
        now_at, payload = shared_build(
            ctx,
            "/api/v3/clips:shelf",
            lambda shared_ctx: (
                int(time.time()),
                shared_ctx.server.clip_shelf(shared_ctx),
            ),
            ttl=TTL_SECONDS,
            stale=STALE_SECONDS,
        )
    except Exception:  # noqa: BLE001 - one source down is a partial answer
        log.exception("v3 clips: the clip shelf read failed")
        return 200, _failed(int(time.time()), limit)
    return 200, _answer(now_at, limit, after, payload)


ROUTES = {"/api/v3/clips": clips}
