"""The reads behind the item plan shadow's inputs (#1973).

`itemplan_data` holds the SQL and the pure readers; `itemplan_shadow` builds the
plan. This module is the thin step between them: it runs each read, hands the
rows to the reader and returns an `itemplan_shadow.Extras`. It writes nothing.

EACH INPUT IS READ ON ITS OWN. A failed read never raises and never takes
another input down: that field stays None and `Extras.unread` records the
exception's class name, so the tick line says `ran without: <input> [read
failed: <Class>]` and the plan fails closed on it. An input that read fine but
came back empty is a real answer and is not reported as missing, except auction
prices, where nothing listed means the plan has no price at all.

WHERE EACH INPUT COMES FROM.

  quest log            `itemplan_data.QUEST_LOG_SQL` and `QUEST_TEMPLATE_SQL`.
  worn gear verdicts   `EQUIPPED_SQL` with `ITEM_TEMPLATE_SQL` for equipped
                       slot, item stats, and the carried gear's template facts.
  binding              `ITEM_TEMPLATE_SQL`, `item_template.bonding` by entry,
                       for every carried row (the carried query holds none).
  auction prices       `LISTINGS_SQL` in the family's house and the neutral
                       house, then `bankforecast.HISTORY_SQL`.
  bank contents        the bank pass's own read (`bank.members_from_rows` over
                       the rows it reads), so the free count is the one that
                       logs "<name>'s bank has N free slot(s)".
  guild bank room      the bank pass's guild setup read and `bank._guild_tabs`:
                       free slots per purchased tab. When no family member's
                       rank may deposit, every tab reads as full.
  guild roster         the guild pass's roster read: guildmates outside the
                       family, the trades they work, and online presence. The
                       family members with the Fishing skill come from it too
                       (`Extras.fishers`; `family_skills` leaves fishing out).
  worn bag sizes       `itemplan_data.WORN_BAGS_SQL`: the bags each member
                       wears, which the carried rows do not hold (#2274).
"""

from __future__ import annotations

import logging

import auction
import bank
import bankforecast
import classreagents
import guildbank
import guildledger
import itemplan
import itemplan_data
import itemplan_shadow as shadow
import raidteams


def _marks(values) -> str:
    return ",".join(["%s"] * len(values))


def _int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


class _Reads:
    """Collects what each read found and why one did not."""

    def __init__(self) -> None:
        self.unread: dict = {}

    def attempt(self, name: str, fn):
        """`fn()`'s answer, or None with the failure recorded under `name`."""
        try:
            return fn()
        except Exception as exc:  # a read must never reach the economy pass
            self.unread[name] = "read failed: %s" % type(exc).__name__
            return None


def _fetch(cur, sql: str, params) -> list:
    cur.execute(sql, params)
    return [dict(r) for r in cur.fetchall()]


def _quest_log(cur, names) -> dict:
    log_rows = _fetch(cur, itemplan_data.QUEST_LOG_SQL % _marks(names), list(names))
    quests = sorted({_int(r.get("quest")) for r in log_rows} - {0})
    templates = (
        _fetch(cur, itemplan_data.QUEST_TEMPLATE_SQL % _marks(quests), quests)
        if quests
        else []
    )
    return itemplan_data.open_quest_items(log_rows, templates)


def _templates(cur, entries) -> dict:
    if not entries:
        return {}
    rows = _fetch(cur, itemplan_data.ITEM_TEMPLATE_SQL % _marks(entries), list(entries))
    return itemplan_data.item_templates(rows)


def _worn(cur, names) -> dict:
    rows = _fetch(cur, itemplan_data.EQUIPPED_SQL % _marks(names), list(names))
    return itemplan_data.equipped(rows)


def _worn_bags(cur, names) -> dict:
    rows = _fetch(cur, itemplan_data.WORN_BAGS_SQL % _marks(names), list(names))
    return itemplan_data.worn_bags(rows, names)


def _instance_soulbound(cur, rows) -> dict:
    """Read the soulbound bit from item instances belonging to carried rows."""
    raw_guids = [_int(row.get("item_guid"), 0) for row in rows]
    if any(guid <= 0 for guid in raw_guids):
        raise ValueError("a carried item has no readable instance GUID")
    guids = sorted(set(raw_guids))
    if not guids:
        return {}
    sql = itemplan_data.ITEM_INSTANCE_SQL % _marks(guids)
    found = _fetch(cur, sql, guids)
    flags = {}
    for row in found:
        guid = _int(row.get("item_guid"), 0)
        instance_flags = _int(row.get("instance_flags"), None)
        if guid <= 0 or instance_flags is None:
            raise ValueError("an item-instance row has unreadable flags")
        flags[guid] = bool(instance_flags & 0x1)
    if set(flags) != set(guids):
        raise ValueError("item-instance flags are missing for carried items")
    return flags


def _failed_listings(cur, rows) -> dict:
    """(holder, entry) -> applied listings of a stack still carried (#2605)."""
    history = _fetch(cur, itemplan_data.LISTING_HISTORY_SQL, ())
    return itemplan_data.failed_listings(history, rows)


class _PriceRead(tuple):
    """(prices, absent), plus whether the history read itself failed.

    Two-value unpacking is unchanged. A non-strict history failure keeps the
    live listings and sets `history_unread`. Strict still raises, so a shared
    plan can retry entries without caching an incomplete price map.
    """

    history_unread = False

    def __new__(cls, prices, absent, history_unread=False):
        self = super().__new__(cls, (prices, absent))
        self.history_unread = bool(history_unread)
        return self


def _prices(cur, names, entries, *, strict=False) -> tuple:
    """(prices, why empty): live buyouts first, then history, no price invented.

    Strict reads propagate history failures so a shared plan can retry entries
    individually without caching an incomplete price map. A non-strict history
    failure keeps the live listings and marks the pair history_unread.
    """
    races = _fetch(
        cur,
        "SELECT race FROM characters WHERE name IN (%s) ORDER BY name LIMIT 1"  # noqa: S608 - placeholders from a COUNT, values still bound
        % _marks(names),
        list(names),
    )
    team = auction.team_of(_int(races[0].get("race"), 0)) if races else ""
    house = auction.TEAM_HOUSE.get(team, 0)
    wanted = set(entries)
    listings: list = []
    for h in sorted({house, auction.HOUSE_NEUTRAL} - {0}):
        listings += [
            r
            for r in _fetch(cur, itemplan_data.LISTINGS_SQL, (h,))
            if _int(r.get("entry")) in wanted
        ]
    history: list = []
    history_unread = False
    if entries:
        try:
            history = _fetch(
                cur,
                bankforecast.HISTORY_SQL % _marks(entries),
                list(entries),
            )
        except Exception:
            if strict:
                raise
            history = []  # no history table is not a failed live read
            history_unread = True
    prices = itemplan_data.auction_prices(listings, history, house)
    return _PriceRead(
        prices, itemplan_data.absent_reason(listings, history), history_unread
    )


def _bank_free(names, bank_rows) -> dict:
    members = bank.members_from_rows(bank_rows(list(names)), list(names))
    return {m.name: m.bank_free for m in members}


log = logging.getLogger("wow-overseer.itemplan")
_TAB_SAID: dict = {}


def _say_tabs(family, guild, names) -> None:
    """Log the guild bank's tab numbers when they change, never when they do not."""
    lines = guildbank.tab_report(guild, names)
    if lines and _TAB_SAID.get(family) != lines:
        _TAB_SAID[family] = lines
        for line in lines:
            log.info("itemplan: %s: %s", family, line)


def _guild_free(names, family, guild_setup):
    """(family, tab) -> free slots, or None when there is no guild bank setup."""
    guild = guild_setup(list(names))
    if not guild:
        return None
    _say_tabs(family, guild, names)
    depositors, tabs = bank._guild_tabs(guild)
    may = bool(depositors & set(names))
    return {(family, tab): (free if may else 0) for tab, free in tabs.items()}


def _banker_room(names, family, bank_rows, roster):
    """family -> stacks its guild's bankers can take, or None with no banker.

    A banker counts only once it is in the guild roster: a name with no rows
    reads as an empty character with a full backpack, which would be phantom
    room for a character that does not exist yet.
    """
    guild = raidteams.guild_of(names)
    wanted = raidteams.banker_names(guild) if guild else set()
    present = sorted(wanted & {m.name for m in roster(list(names))})
    if not present:
        return None
    bankers = bank.members_from_rows(bank_rows(present), present)
    ledger = guildledger.build((), bankers=bankers)
    return {family: ledger.banker_room()}


def _guild_reserve_totals(cur, names, templates) -> tuple[dict, dict]:
    """(member_guilds, guild_entry_totals) for carried gems and classic essences (#3731).

    Runs zero queries when no carried entry falls under the guild-reserve rule.
    """
    reserve_entries = sorted(
        entry
        for entry, tmpl in (templates or {}).items()
        if itemplan.guild_reserve_for_entry(_int(tmpl.get("item_class"), -1), entry) > 0
    )
    if not names or not reserve_entries:
        return {}, {}
    mg_rows = _fetch(cur, itemplan_data.MEMBER_GUILDS_SQL % _marks(names), list(names))
    mg = itemplan_data.member_guilds(mg_rows)
    guild_ids = sorted(set(mg.values()))
    if not guild_ids:
        return mg, {}
    sql = itemplan_data.GUILD_ENTRY_TOTALS_SQL % (
        _marks(guild_ids),
        _marks(reserve_entries),
        _marks(guild_ids),
        _marks(reserve_entries),
    )
    params = guild_ids + reserve_entries + guild_ids + reserve_entries
    totals = itemplan_data.guild_entry_totals(_fetch(cur, sql, params))
    return mg, totals


def _known_spells(cur, names, spell_ids):
    if not names or not spell_ids:
        return {}
    sql = itemplan_data.KNOWN_SPELLS_SQL % (
        _marks(spell_ids),
        _marks(names),
        _marks(names),
    )
    rows = _fetch(cur, sql, list(spell_ids) + list(names) + list(names))
    return itemplan_data.known_spells_by_member(rows)


def _class_reagents(cur, names, spell_reagents) -> dict:
    """name -> {entry: units} each member's class spells need (#2622)."""
    table = spell_reagents(cur)
    spells = sorted(classreagents.relevant_spells(table))
    if not names or not spells:
        return {name: {} for name in names}
    sql = itemplan_data.MEMBER_SPELLS_SQL % (_marks(names), _marks(spells))
    known = itemplan_data.known_spells_by_member(_fetch(cur, sql, [*names, *spells]))
    return {name: classreagents.targets(known.get(name), table) for name in names}


def _roster_and_crafters(names, roster) -> tuple | None:
    """Return outside roster skills, usable crafters, family skills, guild
    classes, and the family members who fish."""
    members = list(roster(list(names)))
    if not members:
        return None
    all_skills = []
    available = []
    family_skills: dict = {}
    guild_classes = []
    fishers = set()
    for m in members:
        if m.family or m.name in names:
            if m.rank_in(itemplan.FISHING) > 0:
                fishers.add(m.name)
            mine = tuple(
                sorted(
                    (line, value, value)
                    for line in itemplan.TRADE_OF_SKILL
                    if line != itemplan.FISHING
                    for value in (m.rank_in(line),)
                    if value > 0
                )
            )
            family_skills[m.name] = mine
            continue
        cls_id = _int(getattr(m, "class_id", 0), 0)
        lvl = _int(getattr(m, "level", 0), 0)
        if cls_id > 0 and lvl > 0:
            guild_classes.append((m.name, cls_id, lvl, bool(m.online)))
        for line, trade in itemplan.TRADE_OF_SKILL.items():
            value = m.rank_in(line)
            if value > 0 and line != itemplan.FISHING:
                all_skills.append((m.name, trade, value, bool(m.online)))
                if m.online:
                    available.append((m.name, trade, value))
    return (
        tuple(sorted(all_skills)),
        tuple(sorted(available)),
        family_skills,
        tuple(sorted(guild_classes)),
        frozenset(fishers),
    )


def _read_cursor_inputs(connect, names, entries, rows, spell_reagents=None):
    reads = _Reads()
    got: dict = {}
    cursor_inputs = (
        shadow.QUEST_LOG,
        shadow.BINDING,
        shadow.FIRE_RESISTANCE,
        shadow.BAG_SLOTS,
        shadow.RECIPE_RANK,
        shadow.ITEM_STATS,
        shadow.INSTANCE_SOULBOUND,
        shadow.WORN_GEAR,
        shadow.AUCTION_PRICES,
        shadow.WORN_BAGS,
    )
    try:
        with connect() as conn, conn.cursor() as cur:
            got[shadow.QUEST_LOG] = reads.attempt(
                shadow.QUEST_LOG, lambda: _quest_log(cur, names)
            )
            got[shadow.BINDING] = reads.attempt(
                shadow.BINDING, lambda: _templates(cur, entries)
            )
            got[shadow.INSTANCE_SOULBOUND] = reads.attempt(
                shadow.INSTANCE_SOULBOUND,
                lambda: _instance_soulbound(cur, rows),
            )
            got[shadow.WORN_GEAR] = reads.attempt(
                shadow.WORN_GEAR, lambda: _worn(cur, names)
            )
            got[shadow.AUCTION_PRICES] = reads.attempt(
                shadow.AUCTION_PRICES, lambda: _prices(cur, names, entries)
            )
            got[shadow.WORN_BAGS] = reads.attempt(
                shadow.WORN_BAGS, lambda: _worn_bags(cur, names)
            )
            if spell_reagents is not None:
                got["class_reagents"] = reads.attempt(
                    "class reagents",
                    lambda: _class_reagents(cur, names, spell_reagents),
                )
            # Not a named input: without it no stack has failed to sell, which
            # is the safe answer (nothing is vendored on a guess).
            got["listings"] = reads.attempt(
                "listing history", lambda: _failed_listings(cur, rows)
            )
            spell_ids = sorted(
                {
                    _int(item.get("spell_id"), 0)
                    for item in (got[shadow.BINDING] or {}).values()
                    if item.get("item_class") == itemplan.C_RECIPE
                    and _int(item.get("spell_id"), 0) > 0
                }
            )
            got["known_spells"] = (
                reads.attempt(
                    "known spells", lambda: _known_spells(cur, names, spell_ids)
                )
                if got[shadow.BINDING] is not None
                else None
            )
            got["guild_reserve_totals"] = (
                reads.attempt(
                    "guild reserve totals",
                    lambda: _guild_reserve_totals(cur, names, got[shadow.BINDING]),
                )
                if got[shadow.BINDING] is not None
                else None
            )
    except Exception as exc:
        for name in cursor_inputs:
            got[name] = None
            reads.unread.setdefault(name, "read failed: %s" % type(exc).__name__)
    return got, reads


def _template_fire_gear(entries, templates, reads):
    if templates is None:
        return None
    missing_entries = set(entries) - set(templates)
    if missing_entries:
        missing = ",".join(str(entry) for entry in sorted(missing_entries))
        reads.unread[shadow.BINDING] = (
            "item-template rows missing for carried entries: " + missing
        )
        for input_name in (
            shadow.FIRE_RESISTANCE,
            shadow.BAG_SLOTS,
            shadow.RECIPE_RANK,
            shadow.ITEM_STATS,
        ):
            reads.unread[input_name] = (
                "item-template rows missing for carried entries: " + missing
            )
    fields = (
        ("fire_res", shadow.FIRE_RESISTANCE),
        ("container_slots", shadow.BAG_SLOTS),
        ("required_skill_rank", shadow.RECIPE_RANK),
        ("stats", shadow.ITEM_STATS),
    )
    for field, input_name in fields:
        if any(field not in item for item in templates.values()):
            reads.unread[input_name] = "one or more item template rows lack this field"
    if shadow.FIRE_RESISTANCE in reads.unread:
        return None
    return frozenset(
        entry for entry, item in templates.items() if _int(item.get("fire_res"), 0) > 0
    )


def _market_input(priced, reads):
    if priced is None:
        return None
    prices, absent = priced
    if absent:
        reads.unread[shadow.AUCTION_PRICES] = absent
    return prices


def _side_inputs(names, family, bank_rows, guild_setup, roster, reads):
    bank_free = reads.attempt(
        shadow.BANK_CONTENTS, lambda: _bank_free(names, bank_rows)
    )
    guild_free = reads.attempt(
        shadow.GUILD_ROOM, lambda: _guild_free(names, family, guild_setup)
    )
    if guild_free is None:
        reads.unread.setdefault(shadow.GUILD_ROOM, "no guild bank setup was read")
    roster_data = reads.attempt(
        shadow.GUILD_ROSTER, lambda: _roster_and_crafters(names, roster)
    )
    if roster_data is None:
        reads.unread.setdefault(shadow.GUILD_ROSTER, "no guild roster rows were read")
        guild_roster = guild_crafters = family_skills = guild_classes = None
        fishers = None
    else:
        (
            guild_roster,
            guild_crafters,
            family_skills,
            guild_classes,
            fishers,
        ) = roster_data
    return (
        bank_free,
        guild_free,
        guild_roster,
        guild_crafters,
        family_skills,
        guild_classes,
        fishers,
    )


def read(
    names,
    family,
    rows,
    gear_rows,
    worn_rows,
    *,
    connect,
    bank_rows,
    guild_setup,
    roster,
    spell_reagents=None,
):
    """Every input the plan can use, read now. Never raises.

    `connect` returns a DB-API connection whose cursor yields dict rows;
    `bank_rows(names)`, `guild_setup(names)` and `roster(names)` are the bank
    pass's and the guild pass's own reads. `spell_reagents(cur)` is the class
    reagent buyer's read, spell -> ((entry, count), ...).
    """
    names = sorted(str(n) for n in names)
    entries = sorted({_int(r.get("entry")) for r in rows} - {0})
    got, reads = _read_cursor_inputs(connect, names, entries, rows, spell_reagents)
    quest, templates = got.get(shadow.QUEST_LOG), got.get(shadow.BINDING)
    worn, priced = got.get(shadow.WORN_GEAR), got.get(shadow.AUCTION_PRICES)
    market = _market_input(priced, reads)
    # A failed history keeps the live prices. The whole price read failing is
    # the same fact: an entry with no quote is not destroyed either.
    history_unread = priced is None or bool(getattr(priced, "history_unread", False))
    if templates is None and worn is not None:
        reads.unread.setdefault(
            shadow.WORN_GEAR, "needs the binding read, which failed"
        )
    fire_gear = _template_fire_gear(entries, templates, reads)
    (
        bank_free,
        guild_free,
        guild_roster,
        guild_crafters,
        family_skills,
        guild_classes,
        fishers,
    ) = _side_inputs(names, family, bank_rows, guild_setup, roster, reads)
    # No banker in the roster is not a failed read: no route is offered.
    banker_free = reads.attempt(
        "banker room", lambda: _banker_room(names, family, bank_rows, roster)
    )
    reserve_pair = got.get("guild_reserve_totals")
    member_guilds, guild_entry_totals = (
        reserve_pair if reserve_pair is not None else (None, None)
    )
    return shadow.Extras(
        open_quest_items=quest,
        worn=worn,
        market=market,
        history_unread=history_unread,
        guild_free=guild_free,
        guild_crafters=guild_crafters,
        guild_roster=guild_roster,
        family_skills=family_skills,
        guild_class_members=guild_classes,
        templates=templates,
        bank_free=bank_free,
        banker_free=banker_free,
        instance_soulbound=got.get(shadow.INSTANCE_SOULBOUND),
        fire_gear=fire_gear,
        failed_listings=got.get("listings"),
        known_spells=got.get("known_spells"),
        class_reagents=got.get("class_reagents"),
        worn_bags=got.get(shadow.WORN_BAGS),
        fishers=fishers,
        member_guilds=member_guilds,
        guild_entry_totals=guild_entry_totals,
        unread=dict(reads.unread),
    )
