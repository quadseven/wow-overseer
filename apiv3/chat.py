"""GET /api/v3/chat: one bounded raw scan of a closed chat scope.

The read itself is the existing chat module's public scoped scan
(apiv2/chat.py), so the closed channels, the family and guild membership
rules, the window and the addon rule are decided once and no channel is
widened here. Officer chat, whispers, yells and custom channels stay
unreadable.

THE LIMIT IS A RAW SCAN, AND THE PAGE SAYS SO. At most limit grouped
utterances are scanned, with one row past the cap fetched only to measure
whether older raw rows remain, so a page can hold fewer spoken lines than
the limit when addon traffic rode the channel. The page carries the raw
rows scanned, the addon rows dropped and that measured remainder, never a
truncation guessed from the spoken count. The cursor names the oldest raw
line id scanned, addon or spoken, with its channel, scope and window, so
paging an unchanged window repeats and skips no spoken line and a cursor
made for another scope is refused before any read.

Membership is judged as of now, as the existing read has always said, so
membership at the time of a line is a named unknown rather than a claim.
A failed source is a partial answer with null lines, never a quiet
window, and no exception words ride here.
"""

from __future__ import annotations

import base64
import json
import logging
import time

from apiv2 import chat as seam

from . import _envelope

log = logging.getLogger(__name__)


_PARAMETERS = ("channel", "family", "guild", "limit", "hours", "cursor")
# The row id width the site already accepts: ASCII digits, at most 18.
# str.isdigit alone admits superscripts and other Unicode digits that
# int() then refuses, and an unbounded spelling raises the integer
# string conversion limit, so a bad bound escaped as a failed read
# instead of the 400 it is (#4186).
_MAX_DIGITS = 18


def _one(query: dict, name: str) -> str | None:
    values = query.get(name)
    return None if not values else str(values[0])


def _bounded(query: dict, name: str, default: int, cap: int) -> int | None:
    raw = _one(query, name)
    if raw is None:
        return default
    if not raw.isascii() or not raw.isdigit() or len(raw) > _MAX_DIGITS:
        return None
    value = int(raw)
    return value if 1 <= value <= cap else None


def _cursor(scope, hours: int, line_id: int) -> str:
    held = {
        "v": 1,
        "channel": scope.channel,
        "kind": scope.kind,
        "name": scope.name,
        "hours": hours,
        "before": line_id,
    }
    raw = json.dumps(held, separators=(",", ":"), sort_keys=True)
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def _before(raw: str, scope, hours: int) -> int | None:
    """The recorded line id a cursor names for exactly this channel,
    scope and window, or None when it names anything else."""
    if not raw or not raw.isascii() or len(raw) > 512:
        return None
    try:
        padded = raw + "=" * (-len(raw) % 4)
        held = json.loads(base64.urlsafe_b64decode(padded.encode()))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(held, dict) or set(held) != {
        "v",
        "channel",
        "kind",
        "name",
        "hours",
        "before",
    }:
        return None
    if (
        isinstance(held["v"], bool)
        or held["v"] != 1
        or held["channel"] != scope.channel
        or held["kind"] != scope.kind
        or held["name"] != scope.name
        or isinstance(held["hours"], bool)
        or held["hours"] != hours
        or not isinstance(held["before"], int)
        or isinstance(held["before"], bool)
        or not 1 <= held["before"] < 10**_MAX_DIGITS
    ):
        return None
    return held["before"]


def _page(limit: int, hours: int, **over) -> dict:
    page = {
        "limit": limit,
        "hours": hours,
        "returned": None,
        "raw_scanned": None,
        "addon_dropped": None,
        "older_raw_rows": None,
        "next_cursor": None,
    }
    page.update(over)
    return page


def _data(scope, lines, page: dict) -> dict:
    return {
        "channel": scope.channel,
        scope.kind: scope.name,
        "order": "newest first",
        "markup": "stripped",
        "lines": lines,
        "page": page,
    }


def _failed(now_at: int, scope, limit: int, hours: int) -> dict:
    sources = {"chat": _envelope.source(_envelope.FAILED, now_at)}
    unknowns = [
        "lines",
        "lines.membership_at_line_time",
        "page.addon_dropped",
        "page.next_cursor",
        "page.older_raw_rows",
        "page.raw_scanned",
        "page.returned",
    ]
    return _envelope.envelope(
        now_at, sources, unknowns, _data(scope, None, _page(limit, hours))
    )


def chat(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/chat?channel=party&family=X&guild=X&limit=N&hours=N&cursor=X - one bounded raw scan of a closed chat scope, newest first, with scanned and dropped counts."""
    for name in _PARAMETERS:
        values = query.get(name)
        if isinstance(values, (list, tuple)) and len(values) > 1:
            return 400, {"error": f"repeated {name}"}
    channel = (_one(query, "channel") or "").strip().lower()
    if channel not in seam.CHANNELS:
        return 400, {"error": "bad channel", "channels": list(seam.CHANNELS)}
    limit = _bounded(query, "limit", seam.DEFAULT_LIMIT, seam.MAX_LIMIT)
    hours = _bounded(query, "hours", seam.DEFAULT_HOURS, seam.MAX_HOURS)
    if limit is None:
        return 400, {"error": f"limit must be 1 to {seam.MAX_LIMIT}"}
    if hours is None:
        return 400, {"error": f"hours must be 1 to {seam.MAX_HOURS}"}
    kind = "family" if channel in seam.FAMILY_CHANNELS else "guild"
    asked = (_one(query, kind) or "").strip()
    if not asked:
        return 400, {"error": f"say {kind}="}
    scope = seam.scope_for(ctx, channel, asked)
    if scope is None:
        return 404, {"error": f"no such {kind}"}
    raw = _one(query, "cursor")
    before = _before(raw, scope, hours) if raw is not None else None
    if raw is not None and before is None:
        return 400, {"error": "bad cursor"}
    now_at = int(time.time())
    try:
        held = seam.scan(ctx, scope, hours=hours, scan_limit=limit, before=before)
    except Exception:  # noqa: BLE001 - one source down is a partial answer
        log.exception("v3 chat: the scoped chat scan failed")
        return 200, _failed(now_at, scope, limit, hours)
    older = held["older_raw_rows"]
    page = _page(
        limit,
        hours,
        returned=len(held["lines"]),
        raw_scanned=held["raw_scanned"],
        addon_dropped=held["addon_dropped"],
        older_raw_rows=older,
        next_cursor=_cursor(scope, hours, held["oldest_line_id"]) if older else None,
    )
    sources = {"chat": _envelope.source(_envelope.OK, now_at)}
    return 200, _envelope.envelope(
        now_at,
        sources,
        ["lines.membership_at_line_time"],
        _data(scope, held["lines"], page),
    )


ROUTES = {"/api/v3/chat": chat}
