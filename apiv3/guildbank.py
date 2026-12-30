"""GET /api/v3/guildbank?guild=cave&tab=0&q=cloth&limit=50&cursor=X - a family guild's bank as searchable text rows, one tab or all, capped and cursor paged.

The existing v2 bank read is the one source: its closed guild set, bound
queries, tab and item caps and truncated flag are composed here, never
re-read with a second set of rules. What v3 adds is the screen shape. The
tabs arrive as a small summary and the items as one flat page of text rows
(name, count, the quality word, tab, slot and category, with the icon kept
beside the words rather than instead of them), searchable by item name.

Honesty rules: a bank over the source cap is partial and names the items
beyond the cap as unknown, so a page can never draw the capped read as the
whole bank: the total is null then, and the in-read counts say they counted
the read. A quality the game does not define is null and named unknown,
never its raw number. A failed source is a partial envelope with null items
and no exception words; a measured empty bank is empty and not partial.
Nothing about who deposited or owns an item is read by the source or sent
here.

A tab narrows the rows to that tab, so one tab's slots fit one page; the
tab summaries and the bank's own totals stay the whole bank's.

Guild, tab, query, limit and cursor are validated and bounded before any
realm read, and a cursor is bound to its guild, tab and query, so a cursor made for
other filters is refused rather than paging the wrong list. Read-only.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import time

from armory import QUALITY_NAMES, UNKNOWN_QUALITY
from apiv2 import _scope
from apiv2 import guildbank as v2bank

from . import _envelope

log = logging.getLogger(__name__)

DEFAULT_LIMIT = 50
MAX_LIMIT = 100
QUERY_MAX = 64
GUILD_MAX = 64
CURSOR_MAX = 200
_LIMIT = re.compile(r"[0-9]{1,3}")
_TAB = re.compile(r"[0-9]")


def _one(query: dict, key: str) -> str:
    values = query.get(key) or [""]
    value = values[0] if isinstance(values, list) and values else ""
    return value if isinstance(value, str) else ""


def _fingerprint(guild: str, wanted: str, tab: int | None) -> str:
    raw = (guild.casefold() + "\0" + wanted.casefold() + "\0" + str(tab)).encode()
    return hashlib.sha256(raw).hexdigest()[:16]


def _cursor(row: dict, guild: str, wanted: str, tab: int | None) -> str:
    raw = json.dumps(
        {
            "k": [row["tab"], row["slot"], row["entry"]],
            "f": _fingerprint(guild, wanted, tab),
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _after(cursor: str, guild: str, wanted: str, tab: int | None):
    """The (tab, slot, entry) a cursor pages after, () for no cursor, or
    None when it is not one this read made for these filters. A position,
    not an offset, so an item banked or taken between pages cannot shift
    every later row into a repeat or a skip."""
    if not cursor:
        return ()
    if len(cursor) > CURSOR_MAX:
        return None
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        held = json.loads(raw.decode())
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(held, dict) or set(held) != {"k", "f"}:
        return None
    if held["f"] != _fingerprint(guild, wanted, tab):
        return None
    key = held["k"]
    if not isinstance(key, list) or len(key) != 3:
        return None
    if any(not isinstance(v, int) or isinstance(v, bool) for v in key):
        return None
    at_tab, slot, entry = key
    if not (0 <= at_tab < v2bank.MAX_TABS and 0 <= slot <= 999 and 0 <= entry <= 10**9):
        return None
    return tuple(key)


def _parameters(query: dict, ctx):
    """(guild, wanted, tab, limit, after), or (status, refusal) before any read."""
    if any(
        isinstance(query.get(k), list) and len(query[k]) > 1
        for k in ("guild", "tab", "q", "limit", "cursor")
    ):
        return 400, {"error": "one value per parameter"}
    asked = _one(query, "guild").strip()
    if not asked:
        return 400, {"error": "say guild="}
    if len(asked) > GUILD_MAX:
        return 400, {"error": "guild is too long"}
    wanted = _one(query, "q").strip()
    if len(wanted) > QUERY_MAX or any(ord(c) < 32 for c in wanted):
        return 400, {"error": "q is not a bounded item name"}
    raw_tab = _one(query, "tab").strip()
    if raw_tab and not (_TAB.fullmatch(raw_tab) and int(raw_tab) < v2bank.MAX_TABS):
        return 400, {"error": "tab is not a bank tab"}
    tab = int(raw_tab) if raw_tab else None
    raw_limit = _one(query, "limit").strip()
    if raw_limit and not _LIMIT.fullmatch(raw_limit):
        return 400, {"error": "limit is not a bounded count"}
    limit = int(raw_limit) if raw_limit else DEFAULT_LIMIT
    if not 1 <= limit <= MAX_LIMIT:
        return 400, {"error": "limit is not a bounded count"}
    guild = _scope.guild(ctx, asked)
    if guild is None:
        return 404, _scope.no_such_guild(ctx)
    after = _after(_one(query, "cursor").strip(), guild, wanted, tab)
    if after is None:
        return 400, {"error": "cursor is not for these filters"}
    return guild, wanted, tab, limit, after


def _row(tab: dict, cell: dict) -> dict:
    quality = cell.get("quality")
    known = quality if quality in QUALITY_NAMES else None
    return {
        "tab": tab["tab"],
        "tab_name": tab["name"],
        "slot": cell["slot"],
        "entry": cell["entry"],
        "name": cell["name"],
        "count": cell["count"],
        "quality": known,
        "quality_name": QUALITY_NAMES.get(known, UNKNOWN_QUALITY),
        "category": cell.get("category"),
        "icon": cell.get("icon"),
    }


def _failed(guild: str, at: int) -> dict:
    return _envelope.envelope(
        at,
        {"guildbank": _envelope.source(_envelope.FAILED, at)},
        [
            "items",
            "item_total",
            "items_in_read",
            "matched_in_read",
            "tabs",
            "truncated",
        ],
        {
            "guild": guild,
            "tabs": None,
            "items": None,
            "item_total": None,
            "items_in_read": None,
            "matched_in_read": None,
            "truncated": None,
            "next_cursor": None,
        },
    )


def _unknowns(bank: dict, rows: list) -> list:
    unknowns = []
    if bank["truncated"]:
        unknowns.append("item_total")
    if any(r["quality"] is None for r in rows):
        unknowns.append("items.quality")
    if any(r["category"] is None for r in rows):
        unknowns.append("items.category")
    if any(r["icon"] is None for r in rows):
        unknowns.append("items.icon")
    return unknowns


def _tab_summary(tabs: list) -> list:
    return [
        {
            "tab": t["tab"],
            "name": t["name"],
            "used_in_read": t["used"],
            "total": t["total"],
            **({"holds": t["holds"]} if "holds" in t else {}),
        }
        for t in tabs
    ]


def _answer(bank: dict, held: tuple, at: int):
    guild, wanted, only, limit, after = held
    rows = [_row(tab, cell) for tab in bank["tabs"] for cell in tab.get("items") or []]
    if only is not None:
        rows = [r for r in rows if r["tab"] == only]
    if wanted:
        needle = wanted.casefold()
        rows = [r for r in rows if needle in r["name"].casefold()]
    rows.sort(key=lambda r: (r["tab"], r["slot"], r["entry"]))
    matched = len(rows)
    if after:
        rows = [r for r in rows if (r["tab"], r["slot"], r["entry"]) > after]
    page = rows[:limit]
    more = limit < len(rows)
    state = _envelope.PARTIAL if bank["truncated"] else _envelope.OK
    return _envelope.envelope(
        at,
        {"guildbank": _envelope.source(state, at)},
        _unknowns(bank, page),
        {
            "guild": guild,
            "tabs": _tab_summary(bank["tabs"]),
            "items": page,
            "item_total": None if bank["truncated"] else bank["item_total"],
            "items_in_read": bank["item_total"],
            "matched_in_read": matched,
            "truncated": bank["truncated"],
            "next_cursor": _cursor(page[-1], guild, wanted, only)
            if more and page
            else None,
        },
    )


def page(query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/guildbank?guild=cave&tab=0&q=cloth&limit=50&cursor=X - a family guild's bank as searchable text rows, one tab or all, capped and cursor paged."""
    held = _parameters(query, ctx)
    if isinstance(held[0], int):
        return held
    guild = held[0]
    at = int(time.time())
    try:
        status, bank = v2bank.page({"guild": [guild]}, ctx)
    except Exception:  # noqa: BLE001 - one source down is a null section
        log.exception("v3 guildbank: the bank read failed")
        return 200, _failed(guild, at)
    if status != 200:
        return status, bank
    return 200, _answer(bank, held, at)


ROUTES = {"/api/v3/guildbank": page}
