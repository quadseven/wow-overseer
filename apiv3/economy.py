"""GET /api/v3/economy - every family guild's totals first: purse, bank, live auctions and trades.

The old economy screen opens the broad bags read or the whole crafting and
recipe payload before it can say a total. This read asks the realm only for
the totals, grouped by guild over the closed family guild set: saved
character money for current members, guild bank money, tabs and stacks,
the auction rows the core still holds, and saved profession holders and
best skill by trade. The searchable bank itself is /api/v3/guildbank.

What the aggregates do not measure stays null or absent, never a guess.
Completed auction sales are null because the core deletes an auction row
when it completes. Vendor value, bag room and recipe coverage are not in
this answer at all; they belong to the broad reads that judge them. A
grouped read that answered with no row for a guild measured zero there,
while a failed read nulls its whole section and names the source. A purse
whose member rows could not all be measured is null, not a smaller total
wearing a total's name.

Read-only, no parameters, and shared for a few seconds like the Now read,
so callers inside the window read identical bytes.
"""

from __future__ import annotations

import logging
import time
from decimal import Decimal

from armory import PROFESSION_NAMES
from apiv2 import _scope
from apiv2._context import shared_build
from classic import MAX_PROFESSION_SKILL

from . import _envelope

log = logging.getLogger(__name__)

TTL_SECONDS = 5.0
STALE_SECONDS = 30.0

BASIS = {
    "purse": "saved character money for current guild members",
    "auctions": "live rows only; completed sales are not recorded",
    "trades": "saved profession skills for current guild members",
}

# S608 on every statement below: {holes} and {ids} are runs of placeholders
# sized by a count. Every value is bound by the driver, and the guild names
# come from the closed family guild set, never from the request.
GUILDS_SQL = (
    "SELECT g.guildid, g.name, g.BankMoney AS bank_money, "  # noqa: S608
    "COUNT(gm.guid) AS members, COUNT(c.guid) AS measured_members, "
    "COALESCE(SUM(c.money), 0) AS purse_copper "
    "FROM guild g "
    "LEFT JOIN guild_member gm ON gm.guildid = g.guildid "
    "LEFT JOIN characters c ON c.guid = gm.guid "
    "WHERE g.name IN ({holes}) "
    "GROUP BY g.guildid, g.name, g.BankMoney"
)
BANK_TABS_SQL = (
    "SELECT guildid, COUNT(*) AS tabs FROM guild_bank_tab "  # noqa: S608
    "WHERE guildid IN ({holes}) GROUP BY guildid"
)
BANK_STACKS_SQL = (
    "SELECT guildid, COUNT(*) AS stacks FROM guild_bank_item "  # noqa: S608
    "WHERE guildid IN ({holes}) GROUP BY guildid"
)
AUCTION_LISTINGS_SQL = (
    "SELECT gm.guildid, COUNT(*) AS listings, "  # noqa: S608
    "SUM(CASE WHEN a.lastbid > 0 THEN 1 ELSE 0 END) AS with_bid "
    "FROM auctionhouse a "
    "JOIN guild_member gm ON gm.guid = a.itemowner "
    "WHERE gm.guildid IN ({holes}) GROUP BY gm.guildid"
)
# A bid on the guild's own listing is not a bid the guild is waiting on, the
# same split the wealth read makes between listings and bids.
AUCTION_BIDS_SQL = (
    "SELECT gm.guildid, COUNT(*) AS bids FROM auctionhouse a "  # noqa: S608
    "JOIN guild_member gm ON gm.guid = a.buyguid "
    "LEFT JOIN guild_member owner ON owner.guid = a.itemowner "
    "WHERE gm.guildid IN ({holes}) "
    "AND (owner.guildid IS NULL OR owner.guildid <> gm.guildid) "
    "GROUP BY gm.guildid"
)
PROFESSIONS_SQL = (
    "SELECT gm.guildid, k.skill, COUNT(DISTINCT c.guid) AS holders, "  # noqa: S608
    "MAX(k.value) AS best, "
    "SUM(CASE WHEN k.`max` > 0 AND k.value >= k.`max` THEN 1 ELSE 0 END) "
    "AS capped "
    "FROM guild_member gm "
    "JOIN characters c ON c.guid = gm.guid "
    "JOIN character_skills k ON k.guid = c.guid AND k.skill IN ({ids}) "
    "WHERE gm.guildid IN ({holes}) GROUP BY gm.guildid, k.skill"
)


def _int(value) -> int | None:
    """A database count or sum as an int, or None when it is not one.

    MySQL sums integers into a Decimal, so that shape is a number here;
    a bool, a string or a missing value is not measured.
    """
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
        return None
    return int(value)


def _required(value) -> int:
    held = _int(value)
    if held is None:
        raise ValueError("an aggregate row carried no number")
    return held


def _read(label: str, fetch):
    """(the section, True), or (None, False) with the failure only logged."""
    try:
        return fetch(), True
    except Exception:  # noqa: BLE001 - one source down is a null section
        log.exception("v3 economy: the %s read failed", label)
        return None, False


def _by_guild(rows: list) -> dict:
    return {_required(row.get("guildid")): row for row in rows}


def _counted(ctx, sql: str, ids: list, field: str) -> dict:
    rows = ctx.read.must(sql.format(holes=_scope.holes(len(ids))), tuple(ids))
    return {guild: _required(row.get(field)) for guild, row in _by_guild(rows).items()}


def _bank(ctx, ids: list) -> dict:
    tabs = _counted(ctx, BANK_TABS_SQL, ids, "tabs")
    stacks = _counted(ctx, BANK_STACKS_SQL, ids, "stacks")
    return {
        guild: {"tabs": tabs.get(guild, 0), "stacks": stacks.get(guild, 0)}
        for guild in ids
    }


def _auctions(ctx, ids: list) -> dict:
    rows = ctx.read.must(
        AUCTION_LISTINGS_SQL.format(holes=_scope.holes(len(ids))), tuple(ids)
    )
    listings = _by_guild(rows)
    bids = _counted(ctx, AUCTION_BIDS_SQL, ids, "bids")
    out = {}
    for guild in ids:
        row = listings.get(guild, {})
        out[guild] = {
            "live_listings": _required(row["listings"]) if row else 0,
            "listings_with_bid": _required(row["with_bid"]) if row else 0,
            "live_bids": bids.get(guild, 0),
            "completed_sales": None,
        }
    return out


def _professions(ctx, ids: list) -> dict:
    skills = sorted(PROFESSION_NAMES)
    rows = ctx.read.must(
        PROFESSIONS_SQL.format(
            holes=_scope.holes(len(ids)), ids=_scope.holes(len(skills))
        ),
        (*skills, *ids),
    )
    held: dict = {guild: [] for guild in ids}
    for row in rows:
        skill = _required(row.get("skill"))
        if skill not in PROFESSION_NAMES:
            raise ValueError("a profession row named no known trade")
        held.setdefault(_required(row.get("guildid")), []).append(
            {
                "skill": skill,
                "name": PROFESSION_NAMES[skill],
                "holders": _required(row.get("holders")),
                "best_skill": _required(row.get("best")),
                "capped_holders": _required(row.get("capped")),
            }
        )
    return {
        guild: {
            "trades_held": len(trades),
            "holdings": sum(trade["holders"] for trade in trades),
            "professions": sorted(trades, key=lambda trade: trade["name"]),
        }
        for guild, trades in held.items()
        if guild in ids
    }


def _guild(name: str, row: dict | None, sections: dict) -> dict:
    if row is None:
        return {
            "name": name,
            "members": None,
            "purse_copper": None,
            "bank_money_copper": None,
            "bank": None,
            "auctions": None,
            "trades": None,
        }
    guild = _required(row.get("guildid"))
    members = _int(row.get("members"))
    measured = members is not None and members == _int(row.get("measured_members"))
    return {
        "name": name,
        "members": members,
        "purse_copper": _int(row.get("purse_copper")) if measured else None,
        "bank_money_copper": _int(row.get("bank_money")),
        "bank": (sections["bank"] or {}).get(guild),
        "auctions": (sections["auctions"] or {}).get(guild),
        "trades": (sections["professions"] or {}).get(guild),
    }


def _unknowns(guilds: list, states: dict) -> list:
    named = []
    fields = (
        "members",
        "purse_copper",
        "bank_money_copper",
        "bank",
        "auctions",
        "trades",
    )
    for field in fields:
        if any(guild[field] is None for guild in guilds):
            named.append("guilds." + field)
    if states["auctions"] == _envelope.OK and guilds:
        named.append("guilds.auctions.completed_sales")
    return named


def _sources(states: dict, at: int) -> dict:
    return {label: _envelope.source(state, at) for label, state in states.items()}


def _data(guilds: list | None) -> dict:
    """The answer's body; skill_cap is what a best_skill is measured against."""
    return {"guilds": guilds, "skill_cap": MAX_PROFESSION_SKILL, "basis": BASIS}


def build_economy(ctx, at: int) -> dict:
    """The whole answer from its aggregate reads, at `at` Unix seconds."""
    names = [row["name"] for row in ctx.families.guilds()]
    labels = ("guilds", "bank", "auctions", "professions")
    if not names:
        states = {label: _envelope.NONE for label in labels}
        return _envelope.envelope(at, _sources(states, at), [], _data([]))
    rows, ok = _read(
        "guilds",
        lambda: ctx.read.must(
            GUILDS_SQL.format(holes=_scope.holes(len(names))), tuple(names)
        ),
    )
    if not ok:
        states = {label: _envelope.NONE for label in labels}
        states["guilds"] = _envelope.FAILED
        return _envelope.envelope(at, _sources(states, at), ["guilds"], _data(None))
    found = {row.get("name"): row for row in rows if isinstance(row, dict)}
    ids = [_required(found[name].get("guildid")) for name in names if name in found]
    sections, states = {}, {"guilds": _envelope.OK}
    if len(ids) != len(names):
        states["guilds"] = _envelope.PARTIAL
    reads = (
        ("bank", _bank),
        ("auctions", _auctions),
        ("professions", _professions),
    )
    for label, fetch in reads:
        if not ids:
            sections[label], states[label] = None, _envelope.NONE
            continue
        sections[label], read_ok = _read(label, lambda f=fetch: f(ctx, ids))
        states[label] = _envelope.OK if read_ok else _envelope.FAILED
    guilds = [_guild(name, found.get(name), sections) for name in names]
    return _envelope.envelope(
        at,
        _sources(states, at),
        _unknowns(guilds, states),
        _data(guilds),
    )


def page(_query: dict, ctx) -> tuple[int, dict]:
    """GET /api/v3/economy - every family guild's totals first: purse, bank, live auctions and trades."""
    return 200, shared_build(
        ctx,
        "/api/v3/economy",
        lambda shared_ctx: build_economy(shared_ctx, int(time.time())),
        ttl=TTL_SECONDS,
        stale=STALE_SECONDS,
    )


ROUTES = {"/api/v3/economy": page}
