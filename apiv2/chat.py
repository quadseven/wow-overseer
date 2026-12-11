"""GET /api/v2/chat (#2159): recent in-game chat lines, bounded and read only.

    /api/v2/chat?channel=party&family=<key>
    /api/v2/chat?channel=guild&guild=<name>

WHY. The realm's chat reactions could only be checked by reading a stream
screenshot. This answers "did the party react" and "is guild chat alive" from
data.

SCOPE. overseer_chat records the speaker's name and guid, the listener and
the channel, but no guild or family id, and guild_member has no join date. So
party, raid and say lines are scoped by the names of one family (the roster,
never the request), and guild lines by the speaker's guid AND the listener
both being CURRENT members of one family guild. A family or guild outside the
families answers 404. Officer chat is never readable.

KNOWN LIMITATION. Membership is judged as of now, not as of the line. A line
from a member who has since left, or heard only by a listener who has since
left, is not returned; a line spoken before a member joined may still be.
The realm records nothing that tells those apart.

BOUNDS. At most MAX_LIMIT lines (default DEFAULT_LIMIT) from the last
MAX_HOURS hours (default DEFAULT_HOURS): the newest N lines in the window,
returned oldest first so the newest is last. Both bounds and the
caps are in the payload. A bad number is a 400, never a silent default.

PRIVACY. Whispers, yells and custom channels are not readable: CHANNELS is the
closed list. Each line carries the speaker's name, the channel, the text and
the time, nothing else. Text is returned with game markup stripped, as the
Discord relay does ("markup": "stripped"); addon traffic is dropped.

overseer_chat holds one row per listener, so identical lines are grouped into
one utterance in SQL. READ ONLY: one parameterized SELECT.

THE PUBLIC SCAN (#4156). The SQL limit lands on grouped utterances before
addon traffic is dropped in Python, so a short page alone cannot say
whether the window was quiet, addon traffic filled the cap, or older
speech sits past it. scope_for resolves the closed channel and membership
scope once, and scan fetches one raw row past a bounded scan cap, so the
raw rows scanned, the addon rows dropped and whether older raw rows
remain are each measured, never guessed from the spoken count. A scan
before a recorded line id bounds the GROUPED id (HAVING MAX(id)), never a
listener row: bounding listener rows would let an utterance already shown
return under a lower id. This route and the v3 chat page share that one
read, so no channel or membership rule is copied into a second query.
"""

from __future__ import annotations

from dataclasses import dataclass

import relay

from . import _scope
from ._scope import holes

CHANNELS = ("party", "raid", "say", "guild")
FAMILY_CHANNELS = ("party", "raid", "say")
DEFAULT_LIMIT = 50
MAX_LIMIT = 200
DEFAULT_HOURS = 24
MAX_HOURS = 72

_HEAD = (
    "SELECT MAX(id) AS line_id, sender_name, channel, text, created_at "
    "FROM overseer_chat WHERE channel = %s AND "
)
_TAIL = (
    " AND created_at > NOW() - INTERVAL %s HOUR "
    "GROUP BY sender_name, channel, text, created_at "
    "HAVING (%s IS NULL OR MAX(id) < %s) "
    "ORDER BY line_id DESC LIMIT %s"
)
# {scope} is either a run of placeholders (a family) or a guild subquery.
# The HAVING bound is the grouped line id, bound twice and null for a first
# scan, so the constant is one statement that always parses as MySQL.
CHAT_SQL = _HEAD + "{scope}" + _TAIL
_GUILD_SCOPE = (
    "sender_guid IN (SELECT gm.guid FROM guild_member gm "
    "JOIN guild g ON g.guildid = gm.guildid WHERE g.name = %s) "
    "AND heard_by IN (SELECT c.name FROM characters c "
    "JOIN guild_member gm ON gm.guid = c.guid "
    "JOIN guild g ON g.guildid = gm.guildid WHERE g.name = %s)"
)


def _bounded(query: dict, key: str, default: int, cap: int):
    raw = (query.get(key) or [""])[0].strip()
    if not raw:
        return default, None
    if not raw.isdigit() or int(raw) < 1:
        return None, {"error": f"bad {key}"}
    return min(int(raw), cap), None


def _at(value) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


@dataclass(frozen=True)
class Scope:
    """One closed channel and the membership a scan may answer for.

    kind is "family" or "guild", name is the roster's own spelling, and
    values are the bound scope parameters: a family's names, or a guild's
    name twice, for the speaker guid and the listener.
    """

    channel: str
    kind: str
    name: str
    values: tuple


def scope_for(ctx, channel: str, asked: str) -> Scope | None:
    """The scope a closed channel and an asked family or guild name name,
    or None when the channel or the name is outside the closed sets."""
    asked = (asked or "").strip()
    if channel in FAMILY_CHANNELS:
        families = ctx.families.families()
        key = next((k for k in families if k.lower() == asked.lower()), None)
        if key is None:
            return None
        return Scope(channel, "family", key, tuple(families[key]))
    if channel == "guild":
        name = _scope.guild(ctx, asked)
        if name is not None:
            return Scope(channel, "guild", name, (name, name))
    return None


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _readable(row, scope: Scope) -> bool:
    return (
        isinstance(row, dict)
        and _whole(row.get("line_id"))
        and row["line_id"] >= 1
        and isinstance(row.get("sender_name"), str)
        and row.get("channel") == scope.channel
        and (row.get("text") is None or isinstance(row["text"], str))
        and row.get("created_at") is not None
    )


def _checked(rows, scope: Scope, scan_limit: int, before) -> list:
    """The grouped rows a scan can stand behind, newest first.

    A row this read cannot read, a channel the scope never asked for, an
    order a cursor could repeat or skip, or more rows than the cap plus
    one raises, so a caller names the source failed rather than drawing
    part of it as the window.
    """
    if not isinstance(rows, list) or len(rows) > scan_limit + 1:
        raise ValueError("chat scan answered past its cap")
    if not all(_readable(row, scope) for row in rows):
        raise ValueError("chat scan answered an unreadable row")
    ids = [row["line_id"] for row in rows]
    if ids != sorted(set(ids), reverse=True) or (
        before is not None and ids and ids[0] >= before
    ):
        raise ValueError("chat scan answered rows out of order")
    return rows


def _in_bounds(hours: int, scan_limit: int, before) -> None:
    if not _whole(hours) or not 1 <= hours <= MAX_HOURS:
        raise ValueError("chat scan hours out of bounds")
    if not _whole(scan_limit) or not 1 <= scan_limit <= MAX_LIMIT:
        raise ValueError("chat scan limit out of bounds")
    if before is not None and (not _whole(before) or before < 1):
        raise ValueError("chat scan line id out of bounds")


def _rows(ctx, scope: Scope, hours: int, scan_limit: int, before) -> list:
    held = (
        "sender_name IN (" + holes(len(scope.values)) + ")"
        if scope.kind == "family"
        else _GUILD_SCOPE
    )
    return ctx.read.rows(
        CHAT_SQL.format(scope=held),  # noqa: S608
        (scope.channel, *scope.values, hours, before, before, scan_limit + 1),
        what="overseer_chat",
    )


def scan(ctx, scope: Scope, hours: int, scan_limit: int, before=None) -> dict:
    """One bounded raw scan of a scope, newest recorded line id first.

    At most scan_limit grouped utterances from the last hours hours,
    below the recorded line id before when one is given, with one row
    past the cap fetched only to measure whether older raw rows remain.
    The answer carries the spoken lines, the raw rows scanned, the addon
    rows dropped, that measured remainder, and the oldest raw line id
    scanned, addon or spoken, which is where a next scan starts.
    """
    _in_bounds(hours, scan_limit, before)
    rows = _rows(ctx, scope, hours, scan_limit, before) if scope.values else []
    rows = _checked(rows, scope, scan_limit, before)
    scanned = rows[:scan_limit]
    spoken, dropped = relay.partition_addon(
        [{**r, "id": r["line_id"]} for r in scanned]
    )
    return {
        "lines": [
            {
                "id": int(r["line_id"]),
                "speaker": r["sender_name"],
                "channel": r["channel"],
                "text": relay.sanitize(str(r["text"] or "")),
                "at": _at(r["created_at"]),
            }
            for r in spoken
        ],
        "raw_scanned": len(scanned),
        "addon_dropped": len(dropped),
        "older_raw_rows": len(rows) > scan_limit,
        "oldest_line_id": scanned[-1]["line_id"] if scanned else None,
    }


def chat(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v2/chat?channel=party&family=X&guild=X&limit=N&hours=N - recent party, raid, say or guild lines, bounded and read only."""
    channel = (query.get("channel") or [""])[0].strip().lower()
    if channel not in CHANNELS:
        return 400, {"error": "bad channel", "channels": list(CHANNELS)}
    limit, err = _bounded(query, "limit", DEFAULT_LIMIT, MAX_LIMIT)
    if err:
        return 400, err
    hours, err = _bounded(query, "hours", DEFAULT_HOURS, MAX_HOURS)
    if err:
        return 400, err

    out = {"channel": channel}
    kind = "family" if channel in FAMILY_CHANNELS else "guild"
    asked = (query.get(kind) or [""])[0].strip()
    if not asked:
        return 400, {"error": f"say {kind}="}
    scope = scope_for(ctx, channel, asked)
    if scope is None:
        if kind == "guild":
            return 404, _scope.no_such_guild(ctx)
        families = ctx.families.families()
        return 404, {"error": "no such family", "families": sorted(families)}
    out[kind] = scope.name

    held = scan(ctx, scope, hours=hours, scan_limit=limit)
    out.update(
        {
            "limit": limit,
            "hours": hours,
            "max_limit": MAX_LIMIT,
            "max_hours": MAX_HOURS,
            "order": "newest last",
            "markup": "stripped",
            "lines": list(reversed(held["lines"])),
        }
    )
    return 200, out


ROUTES = {"/api/v2/chat": chat}
