"""The data the item plan lacked (#1973): rows in, itemplan-ready values out.

PURE. No MySQL, no HTTP, no clock. Each reader takes rows shaped like the
real tables (a list of dicts) and returns what `itemplan.Context` takes. A
malformed row is skipped and never raises: a row this module cannot read adds
nothing, and the plan then fails closed on whatever that row would have
described. `itemplan_reads` runs the SQL and `itemplan_shadow` feeds the results to the plan.

WHAT EACH READER REUSES, and what it adds.

  quest_needs / open_quest_items. The filter is `bag_pressure.QUEST_NEEDED_SQL`
  and `bankpolicy`'s copy of it: a `character_queststatus` row whose status is
  not 0, joined to `quest_template`, names an item through RequiredItemId1-6,
  ItemDrop1-4 or StartItem. Those two queries answer "is this one stack
  needed" row by row inside a bag query. The plan needs the whole set, so
  QUEST_LOG_SQL and QUEST_TEMPLATE_SQL read the same two tables without the
  bag join, and add RequiredItemCount1-6 (as `classquest._ITEMS` does) so the
  need has a count. ItemDrop and StartItem carry no count in the template and
  count as 1.

  equipped. The paper doll is `armory.EQUIPPED_SLOTS` (slot index to name) and
  the worn bound is `ci.bag = 0 AND ci.slot < 19`, the same bound
  `bankpolicy.WORN_SQL` and `panel._build_inventory` use. EQUIPPED_SQL adds
  the item columns the plan needs and nothing else.

  auction_prices. Two sources, live first. The live source is
  `auctionhouse` joined to `item_instance` for the entry and count (the join
  `bridge._AUCTION_LISTINGS_SQL` documents; LISTINGS_SQL is that query for
  every entry), priced by `auction.Listing.per_unit`. The history source is
  `bankforecast.HISTORY_SQL` priced by `bankforecast.fair_price`. When
  neither has a row for an entry the entry is absent, and `absent_reason`
  says which source was empty. No price is ever made up: `auction.price_candidates`
  falls back to a stack's own vendor-derived fair price, and this module does not.
"""

from __future__ import annotations

import armory
import auction
import bankforecast
import gearscore
import itemplan
import questworld

# --- item template: binding and gear facts -----------------------------------

ITEM_TEMPLATE_SQL = (
    "SELECT it.entry AS entry, it.class AS item_class, it.subclass AS subclass, "
    "it.bonding AS bonding, it.InventoryType AS inventory_type, "
    "it.ItemLevel AS item_level, it.RequiredLevel AS req_level, "
    "it.RequiredSkill AS required_skill, "
    "it.RequiredSkillRank AS required_skill_rank, "
    "it.AllowableClass AS allowable_class, "
    "it.spellid_2 AS spell_id, "
    "it.startquest AS start_quest, "
    "it.lockid AS lock_id, "
    "it.spellcategory_1 AS spell_category, "
    "it.ContainerSlots AS container_slots, "
    "it.DisenchantID AS disenchant_id, "
    "it.RequiredDisenchantSkill AS disenchant_skill, "
    "it.armor AS armor, it.block AS block, it.dmg_min1 AS dmg_min1, "
    "it.dmg_max1 AS dmg_max1, it.delay AS delay, "
    "it.holy_res AS holy_res, it.fire_res AS fire_res, "
    "it.nature_res AS nature_res, it.frost_res AS frost_res, "
    "it.shadow_res AS shadow_res, it.arcane_res AS arcane_res, "
    "it.RandomProperty AS RandomProperty, it.RandomSuffix AS RandomSuffix, "
    "it.Flags AS item_flags, it.duration AS duration, "
    "("
    + " OR ".join("it.spellid_%d > 0" % n for n in range(1, 6))
    + ") AS has_effect, "
    + ", ".join(
        "it.stat_type%d AS stat_type%d, it.stat_value%d AS stat_value%d" % (n, n, n, n)
        for n in range(1, 11)
    )
    + " "
    "FROM acore_world.item_template it WHERE it.entry IN (%s)"
)

_DISENCHANT_FIELDS = ("disenchant_id", "disenchant_skill")

_TEMPLATE_FIELDS = (
    "item_class",
    "subclass",
    "bonding",
    "inventory_type",
    "item_level",
    "req_level",
    "required_skill_rank",
    "container_slots",
    "fire_res",
)

_OPTIONAL_TEMPLATE_FIELDS = (
    "required_skill",
    "allowable_class",
    "spell_id",
    "start_quest",
    "lock_id",
    "spell_category",
)

MEMBER_GUILDS_SQL = (
    "SELECT c.name AS member, gm.guildid AS guild_id "
    "FROM characters c JOIN guild_member gm ON gm.guid = c.guid "
    "WHERE c.name IN (%s)"
)

GUILD_ENTRY_TOTALS_SQL = (
    "SELECT guild_id, entry, SUM(units) AS units FROM ("
    "SELECT gm.guildid AS guild_id, ii.itemEntry AS entry, ii.count AS units "
    "FROM guild_member gm "
    "JOIN character_inventory ci ON ci.guid = gm.guid "
    "JOIN item_instance ii ON ii.guid = ci.item "
    "WHERE gm.guildid IN (%s) AND ii.itemEntry IN (%s) "
    "UNION ALL "
    "SELECT gbi.guildid AS guild_id, ii.itemEntry AS entry, ii.count AS units "
    "FROM guild_bank_item gbi "
    "JOIN item_instance ii ON ii.guid = gbi.item_guid "
    "WHERE gbi.guildid IN (%s) AND ii.itemEntry IN (%s)"
    ") totals GROUP BY guild_id, entry"
)

GUILD_RESERVE_ALL_TOTALS_SQL = (
    "SELECT guild_id, entry, SUM(units) AS units FROM ("
    "SELECT gm.guildid AS guild_id, ii.itemEntry AS entry, ii.count AS units "
    "FROM guild_member gm "
    "JOIN character_inventory ci ON ci.guid = gm.guid "
    "JOIN item_instance ii ON ii.guid = ci.item "
    "JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
    "WHERE gm.guildid = %%s AND (it.class = 3 OR ii.itemEntry IN (%s)) "
    "UNION ALL "
    "SELECT gbi.guildid AS guild_id, ii.itemEntry AS entry, ii.count AS units "
    "FROM guild_bank_item gbi "
    "JOIN item_instance ii ON ii.guid = gbi.item_guid "
    "JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
    "WHERE gbi.guildid = %%s AND (it.class = 3 OR ii.itemEntry IN (%s))"
    ") totals GROUP BY guild_id, entry"
)

ITEM_INSTANCE_SQL = (
    "SELECT ii.guid AS item_guid, ii.flags AS instance_flags "
    "FROM item_instance ii WHERE ii.guid IN (%s)"
)


# --- quest log -------------------------------------------------------------

QUEST_LOG_SQL = (
    "SELECT c.name AS member, qs.quest AS quest, qs.status AS status "
    "FROM character_queststatus qs "
    "JOIN characters c ON c.guid = qs.guid "
    "WHERE qs.status <> 0 AND c.name IN (%s)"
)

QUEST_TEMPLATE_SQL = (
    "SELECT qt.ID AS quest, "
    + "".join(
        "qt.RequiredItemId%d AS item%d, qt.RequiredItemCount%d AS item_count%d, "
        % (i, i, i, i)
        for i in range(1, 7)
    )
    + "".join("qt.ItemDrop%d AS drop%d, " % (i, i) for i in range(1, 5))
    + "qt.StartItem AS start_item "
    "FROM acore_world.quest_template qt WHERE qt.ID IN (%s)"
)

QUEST_STATUS_NONE = 0


def _int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _row_resistance_only(row: dict, stats: dict | None = None) -> bool:
    return bool(
        row.get("resistance_only")
        or gearscore.is_resistance_only(
            row,
            stats,
            unread_spell=bool(_int(row.get("has_effect"), 0))
            or any(_int(row.get(f"spellid_{n}"), 0) > 0 for n in range(1, 6)),
            unresolved_random=bool(
                _int(row.get("random_property_id"), 0)
                or _int(row.get("RandomProperty"), 0)
                or _int(row.get("RandomSuffix"), 0)
            ),
        )
    )


def _parse_item_template(row) -> tuple[int, dict] | None:
    """Parse one `ITEM_TEMPLATE_SQL` row into `(entry, template_dict)`."""
    try:
        entry = _int(row["entry"])
        item = {k: _int(row[k]) for k in _TEMPLATE_FIELDS}
    except (KeyError, TypeError, AttributeError):
        return None
    if entry is None or entry <= 0 or any(v is None for v in item.values()):
        return None
    for k in _OPTIONAL_TEMPLATE_FIELDS:
        if k in row:
            v = _int(row[k])
            if v is None:
                return None
            item[k] = v
    item["stats"] = gearscore.stats_from_row(row)
    if _row_resistance_only(row, item["stats"]):
        item["resistance_only"] = True
    # The core's own breakdown facts (#1978). Optional: a row without them
    # is still read, and the plan falls back to its convention.
    for field in _DISENCHANT_FIELDS + ("item_flags", "duration"):
        value = _int(row.get(field)) if hasattr(row, "get") else None
        if value is not None:
            item[field] = value
    return entry, item


def member_guilds(rows) -> dict:
    """{member: guild_id} from `MEMBER_GUILDS_SQL` rows; skips malformed rows."""
    out: dict = {}
    for row in rows or ():
        try:
            name = str(row["member"])
            guild_id = _int(row["guild_id"])
        except (KeyError, TypeError, AttributeError):
            continue
        if name and guild_id is not None and guild_id > 0:
            out[name] = guild_id
    return out


def guild_entry_totals(rows) -> dict:
    """{(guild_id, entry): units} from `GUILD_ENTRY_TOTALS_SQL` rows."""
    out: dict = {}
    for row in rows or ():
        try:
            guild_id = _int(row["guild_id"])
            entry = _int(row["entry"])
            units = _int(row["units"])
        except (KeyError, TypeError, AttributeError):
            continue
        if (
            guild_id is not None
            and guild_id > 0
            and entry is not None
            and entry > 0
            and units is not None
            and units >= 0
        ):
            out[(guild_id, entry)] = units
    return out


def item_templates(rows) -> dict:
    """{entry: {field: int}} from `ITEM_TEMPLATE_SQL` rows.

    Gives the binding of every carried row (the carried query holds none), and
    the inventory type, item level and required level the worn-gear verdict
    needs. A row with a missing or non-numeric field is skipped whole, so an
    entry is either fully known or absent.
    """
    out: dict = {}
    for row in rows or ():
        parsed = _parse_item_template(row)
        if parsed is not None:
            entry, item = parsed
            out[entry] = item
    return out


def verdict_rows(stacks, templates, characters) -> list:
    """The `bag_rows` `upgrade_verdicts` takes, for every carried gear stack.

    `stacks` are `itemplan.Stack`s, `templates` is `item_templates`' answer and
    `characters` is name -> (class id, level). A stack with no template or no
    known holder level is left out: no verdict, so the plan's other rules decide.
    """
    out = []
    for s in stacks:
        t = templates.get(s.entry)
        if not s.carried or not s.gear or t is None or s.holder not in characters:
            continue
        out.append(
            {
                "member": s.holder,
                "entry": s.entry,
                "inventory_type": t["inventory_type"],
                "item_level": t["item_level"],
                "req_level": t["req_level"],
                "level": characters[s.holder][1],
                "class_id": characters[s.holder][0],
                "item_class": t["item_class"],
                "subclass": t["subclass"],
                "allowable_class": t.get("allowable_class", -1),
                "resistance_only": bool(t.get("resistance_only")),
                "guid": s.guid,
                "key": s.key,
            }
        )
    return out


def _template_items(row) -> dict:
    """{item entry: count} one quest template names, or {} when unreadable."""
    out: dict = {}
    for i in range(1, 7):
        entry = _int(row.get("item%d" % i), 0)
        if entry > 0:
            out[entry] = out.get(entry, 0) + max(
                1, _int(row.get("item_count%d" % i), 1)
            )
    extra = [row.get("drop%d" % i) for i in range(1, 5)] + [row.get("start_item")]
    for raw in extra:
        entry = _int(raw, 0)
        if entry > 0:
            out[entry] = max(out.get(entry, 0), 1)
    return out


def quest_needs(quest_rows, template_rows) -> dict:
    """{item entry: count needed} for ONE member's open quests.

    `quest_rows` are that member's `character_queststatus` rows (quest,
    status); `template_rows` are `QUEST_TEMPLATE_SQL` rows. A status of 0 is
    not open. Two open quests that name one item add. A quest with no
    template row, a row with a non-numeric id, or a row that is not a mapping
    is skipped.
    """
    templates: dict = {}
    for row in template_rows or ():
        try:
            quest = _int(row.get("quest"))
            if quest is None:
                continue
            templates[quest] = _template_items(row)
        except AttributeError:
            continue
    needs: dict = {}
    seen: set = set()
    for row in quest_rows or ():
        try:
            quest = _int(row.get("quest"))
            status = _int(row.get("status"))
        except AttributeError:
            continue
        if quest is None or status is None or status == QUEST_STATUS_NONE:
            continue
        if quest in seen:
            continue
        seen.add(quest)
        for entry, count in templates.get(quest, {}).items():
            needs[entry] = needs.get(entry, 0) + count
        for entry in questworld.UNNAMED_ITEMS.get(quest, ()):
            needs.setdefault(entry, 1)
    return needs


def open_quest_items(quest_rows, template_rows) -> dict:
    """`itemplan.Context.open_quest_items`: {member: frozenset of entries}.

    `quest_rows` are `QUEST_LOG_SQL` rows for every member. A member with
    rows but no named item maps to an empty set (the log was read and nothing
    in it needs an item), which is what frees the leftovers. A member with no
    row at all is absent, and the plan reads an absent member of a non-None
    mapping as an empty log. The caller passes the mapping only when the
    query ran; None keeps every quest-class stack.
    """
    by_member: dict = {}
    for row in quest_rows or ():
        try:
            name = str(row["member"])
        except (KeyError, TypeError):
            continue
        by_member.setdefault(name, []).append(row)
    return {
        name: frozenset(quest_needs(rows, template_rows))
        for name, rows in by_member.items()
    }


# --- equipped gear ---------------------------------------------------------

EQUIPPED_SQL = (  # noqa: S608 - the bound is an int from armory, names stay placeholders
    "SELECT c.name AS member, ci.slot AS slot, ii.itemEntry AS entry, "
    "ii.flags AS instance_flags, "
    "it.name AS name, it.class AS item_class, it.subclass AS subclass, "
    "it.Quality AS quality, it.ItemLevel AS item_level, "
    "it.InventoryType AS inventory_type, it.RequiredLevel AS req_level, "
    "it.RequiredSkill AS required_skill, "
    "it.RequiredSkillRank AS required_skill_rank, "
    "it.AllowableClass AS allowable_class, "
    "it.ContainerSlots AS container_slots, it.fire_res AS fire_res, "
    "it.armor AS armor, it.block AS block, it.dmg_min1 AS dmg_min1, "
    "it.dmg_max1 AS dmg_max1, it.delay AS delay, "
    "it.holy_res AS holy_res, it.nature_res AS nature_res, "
    "it.frost_res AS frost_res, it.shadow_res AS shadow_res, "
    "it.arcane_res AS arcane_res, "
    "it.RandomProperty AS RandomProperty, it.RandomSuffix AS RandomSuffix, "
    "("
    + " OR ".join("it.spellid_%d > 0" % n for n in range(1, 6))
    + ") AS has_effect, "
    + ", ".join(
        "it.stat_type%d AS stat_type%d, it.stat_value%d AS stat_value%d" % (n, n, n, n)
        for n in range(1, 11)
    )
    + " "
    "FROM character_inventory ci "
    "JOIN characters c ON c.guid = ci.guid "
    "JOIN item_instance ii ON ii.guid = ci.item "
    "JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
    "WHERE c.name IN (%s) AND ci.bag = 0 AND ci.slot < "
    + str(len(armory.EQUIPPED_SLOTS))
)

# The bags a member wears: the four bag positions of the paper doll, slots 19
# to 22 of bag 0 (the bound `bag_pressure` and the gear routing reads use).
# The carried query holds only what is inside the bags, so without this the
# plan's "no bigger than a worn bag" was true of every carried bag (#2274).
WORN_BAGS_SQL = (
    "SELECT c.name AS member, ci.slot AS slot, "
    "it.ContainerSlots AS container_slots "
    "FROM character_inventory ci "
    "JOIN characters c ON c.guid = ci.guid "
    "JOIN item_instance ii ON ii.guid = ci.item "
    "JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
    "WHERE c.name IN (%s) AND ci.bag = 0 AND ci.slot BETWEEN 19 AND 22"
)


def worn_bags(rows, names) -> dict:
    """{member: (slot count of each worn bag, largest first)} from
    `WORN_BAGS_SQL` rows, for every one of `names`.

    A member with no row wears no bag: the read ran, so its answer is `()`,
    not unknown. A row for another member, or one whose size does not read as
    a positive number, is skipped.
    """
    out: dict = {str(n): [] for n in names or ()}
    for row in rows or ():
        try:
            member = str(row["member"])
            size = _int(row["container_slots"])
        except (KeyError, TypeError, AttributeError):
            continue
        if member in out and size is not None and size > 0:
            out[member].append(size)
    return {m: tuple(sorted(sizes, reverse=True)) for m, sizes in out.items()}


_WORN_FIELDS = (
    "entry",
    "item_class",
    "subclass",
    "quality",
    "item_level",
    "inventory_type",
    "req_level",
)


def equipped(rows) -> dict:
    """{member: {slot name: worn item dict}} from `EQUIPPED_SQL` rows.

    A slot outside the paper doll, a missing member or a non-numeric field is
    skipped. A second row for one slot keeps the first (a slot holds one item).
    """
    out: dict = {}
    for row in rows or ():
        try:
            member = str(row["member"])
            slot = _int(row["slot"])
            if not member or slot is None or not 0 <= slot < len(armory.EQUIPPED_SLOTS):
                continue
            item = {k: _int(row[k]) for k in _WORN_FIELDS}
            if any(v is None for v in item.values()) or item["entry"] <= 0:
                continue
            item["name"] = str(row.get("name") or "")
            item["fire_res"] = _int(row.get("fire_res"), 0)
            item["instance_flags"] = _int(row.get("instance_flags"), 0)
            item["stats"] = gearscore.stats_from_row(row)
            if _row_resistance_only(row, item["stats"]):
                item["resistance_only"] = True
        except (KeyError, TypeError, AttributeError):
            continue
        out.setdefault(member, {}).setdefault(armory.EQUIPPED_SLOTS[slot], item)
    return out


def worn_entries(worn: dict) -> dict:
    """{member: frozenset of worn entries}: what must never be sold, given or destroyed."""
    return {
        m: frozenset(i["entry"] for i in slots.values()) for m, slots in worn.items()
    }


# InventoryType -> the worn slots it can fill (3.3.5: 13 one-hand, 17 two-hand).
_SLOTS_FOR = {
    1: ("head",),
    2: ("neck",),
    3: ("shoulders",),
    5: ("chest",),
    20: ("chest",),
    6: ("waist",),
    7: ("legs",),
    8: ("feet",),
    9: ("wrists",),
    10: ("hands",),
    11: ("finger 1", "finger 2"),
    12: ("trinket 1", "trinket 2"),
    16: ("back",),
    13: ("main hand", "off hand"),
    21: ("main hand",),
    17: ("main hand",),
    14: ("off hand",),
    22: ("off hand",),
    23: ("off hand",),
    15: ("ranged",),
    25: ("ranged",),
    26: ("ranged",),
}


def _worn_slot_ilvl(mine: dict, slot: str) -> int:
    """Effective item level of one worn slot, treating resistance-only gear as 0."""
    equipped = mine.get(slot, {})
    return 0 if equipped.get("resistance_only") else equipped.get("item_level", 0)


def _is_ilvl_upgrade(
    mine: dict | None, entry: int, itype: int, ilvl: int, req: int, level: int
) -> bool:
    """Fallback upgrade check when `drive` does not cover the holder."""
    slots = _SLOTS_FOR.get(itype)
    if not slots or req > level or mine is None:
        return False
    if any(slot in mine and mine[slot]["entry"] == entry for slot in slots):
        return False
    return all(ilvl > _worn_slot_ilvl(mine, slot) for slot in slots)


def _row_wearable(row: dict, itype: int, level: int) -> bool:
    """Whether the holder's class can wear `row`, using `itemplan.wearable`."""
    if "class_id" not in row:
        return True
    class_id = _int(row.get("class_id"))
    item_class = _int(row.get("item_class"))
    subclass = _int(row.get("subclass"))
    allowable_class = _int(row.get("allowable_class"), -1)
    if class_id is None or item_class is None or subclass is None:
        return False
    probe_stack = itemplan.Stack(
        holder="",
        loc=itemplan.BACKPACK,
        entry=0,
        name="",
        item_class=item_class,
        subclass=subclass,
        quality=1,
        count=1,
        sell=0,
        bind=itemplan.BIND_NONE,
        allowable_class=allowable_class,
    )
    probe_member = itemplan.Member(name="", family="", level=level, class_id=class_id)
    return itemplan.wearable(probe_stack, probe_member, inventory_type=itype)


def _parse_verdict_row(row) -> tuple | None:
    try:
        return (
            str(row["member"]),
            int(row["entry"]),
            int(row["inventory_type"]),
            int(row["item_level"]),
            int(row["req_level"]),
            int(row["level"]),
        )
    except (KeyError, TypeError, ValueError):
        return None


def upgrade_verdict_selection(
    worn: dict, bag_rows, drive=None, *, by_guid: bool = False
) -> tuple[dict, frozenset]:
    """`({(member, entry): "wear"}, frozenset[Stack.key])` for carried gear.

    For a member in `drive`, the equip judge's verdict is the authority
    (keyed by item guid when `by_guid=True`, else entry). For every other
    member (one equipscore cannot judge), a bag piece gets "wear" only when:
    - the holder's class can wear it (`itemplan.wearable`'s own table);
    - its item level beats every worn slot it can fill and `req_level <= level`;
    - it is not resistance-only; and
    - a slot it can fill has not already been claimed by a higher-ilvl (or
      earlier) piece for that holder (one piece / one copy per single slot;
      two for rings, trinkets, and one-hand weapons). Extras get no verdict
      and fall to the plan's other rules (fire resistance pieces keep R6).
    """
    drive = drive or {}
    out: dict = {}
    chosen_keys: set = set()
    candidates_by_member: dict = {}
    for idx, row in enumerate(bag_rows or ()):
        parsed = _parse_verdict_row(row)
        if parsed is None:
            continue
        member, entry, itype, ilvl, req, level = parsed
        if member in drive:
            lookup = _int(row.get("guid"), 0) if by_guid else entry
            if drive[member].get(lookup) == "wear":
                out[(member, entry)] = "wear"
                if "key" in row:
                    chosen_keys.add(row["key"])
            continue
        if _row_resistance_only(row):
            continue
        if not _is_ilvl_upgrade(worn.get(member), entry, itype, ilvl, req, level):
            continue
        if not _row_wearable(row, itype, level):
            continue
        candidates_by_member.setdefault(member, []).append(
            (-ilvl, entry, idx, itype, row.get("key"))
        )
    for member, candidates in candidates_by_member.items():
        used_slots: set = set()
        for _neg_ilvl, entry, _idx, itype, key in sorted(candidates):
            slots = _SLOTS_FOR.get(itype, ())
            free_slot = next((sl for sl in slots if sl not in used_slots), None)
            if free_slot is None:
                continue
            used_slots.add(free_slot)
            out[(member, entry)] = "wear"
            if key is not None:
                chosen_keys.add(key)
    return out, frozenset(chosen_keys)


def upgrade_verdicts(
    worn: dict, bag_rows, drive=None, *, by_guid: bool = False
) -> dict:
    """`itemplan.Context.gear_verdict`: {(member, entry): "wear"}."""
    return upgrade_verdict_selection(worn, bag_rows, drive, by_guid=by_guid)[0]


# --- auction prices --------------------------------------------------------

LISTINGS_SQL = (
    "SELECT a.id AS auction_id, a.houseid AS house, a.buyoutprice AS buyout, "
    "ii.itemEntry AS entry, ii.count AS count, it.name AS label "
    "FROM auctionhouse a "
    "JOIN item_instance ii ON ii.guid = a.itemguid "
    "JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
    "WHERE a.houseid = %s AND a.buyoutprice > 0"
)

NO_PRICE_SOURCE = (
    "no auction price source: no live buyout listing and no auction history "
    "row was read, so no entry has a price and the plan keeps the vendor price "
    "as its floor"
)


def _listing(row):
    try:
        buyout = int(row["buyout"])
        if buyout <= 0:
            return None
        return auction.Listing(
            auction_id=int(row.get("auction_id") or 0),
            entry=int(row["entry"]),
            count=max(1, int(row.get("count") or 1)),
            buyout=buyout,
            house=int(row.get("house") or 0),
        )
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def auction_prices(listing_rows, history_rows=(), house: int = 0) -> dict:
    """`itemplan.Context.market`: {entry: (copper per unit, sample count)}.

    The lowest live buyout per unit when the entry has a live listing (the
    sample count is the number of listings); else the history's fair price
    (`bankforecast.fair_price`; the count is its rows for the entry); else the
    entry is absent. Never invents a price: an entry with no listing and no
    history is not in the result, and an item no one lists does not reach the
    auction route.
    """
    live: dict = {}
    for row in listing_rows or ():
        listing = _listing(row)
        if listing is None:
            continue
        low, n = live.get(listing.entry, (None, 0))
        price = listing.per_unit
        live[listing.entry] = (price if low is None else min(low, price), n + 1)
    out = dict(live)
    history = [r for r in history_rows or () if isinstance(r, dict)]
    for entry in {_int(r.get("item_entry")) for r in history} - set(out) - {None}:
        price, _why = bankforecast.fair_price(history, entry, house)
        if price > 0:
            n = sum(1 for r in history if _int(r.get("item_entry")) == entry)
            out[entry] = (price, n)
    return out


def absent_reason(listing_rows, history_rows=()) -> str:
    """ "" when any price source had rows, else why no entry has a price."""
    if listing_rows or history_rows:
        return ""
    return NO_PRICE_SOURCE


__all__ = [
    "EQUIPPED_SQL",
    "ITEM_INSTANCE_SQL",
    "ITEM_TEMPLATE_SQL",
    "KNOWN_SPELLS_SQL",
    "LISTINGS_SQL",
    "NO_PRICE_SOURCE",
    "QUEST_LOG_SQL",
    "QUEST_TEMPLATE_SQL",
    "WORN_BAGS_SQL",
    "absent_reason",
    "auction_prices",
    "equipped",
    "item_templates",
    "known_spells_by_member",
    "open_quest_items",
    "quest_needs",
    "upgrade_verdict_selection",
    "upgrade_verdicts",
    "verdict_rows",
    "worn_bags",
    "worn_entries",
]


KNOWN_SPELLS_SQL = (
    "SELECT DISTINCT c.name AS member, cs.spell AS spell "
    "FROM characters c "
    "JOIN character_spell cs ON cs.guid = c.guid "
    "LEFT JOIN guild_member gm ON gm.guid = c.guid "
    "WHERE cs.spell IN (%s) "
    "AND (c.name IN (%s) OR gm.guildid IN ("
    "SELECT gm2.guildid FROM guild_member gm2 "
    "JOIN characters c2 ON c2.guid = gm2.guid WHERE c2.name IN (%s)))"
)


# The class spells these members know (#2622), out of the ones that use an item.
MEMBER_SPELLS_SQL = (
    "SELECT c.name AS member, cs.spell AS spell FROM characters c "
    "JOIN character_spell cs ON cs.guid = c.guid "
    "WHERE c.name IN (%s) AND cs.spell IN (%s)"
)


def known_spells_by_member(rows) -> dict:
    """{member: frozenset[spell_id]} from `KNOWN_SPELLS_SQL` rows."""
    out: dict = {}
    for row in rows or ():
        try:
            member = str(row["member"])
            spell = _int(row["spell"])
        except (KeyError, TypeError, AttributeError):
            continue
        if not member or spell is None or spell <= 0:
            continue
        out.setdefault(member, set()).add(spell)
    return {member: frozenset(spells) for member, spells in out.items()}


# Listings of one item instance that were written and applied (#2605): an item
# still carried after two of them has been listed, expired and come back twice,
# and may go to a vendor. The `list guid:<n> ...` command names the instance;
# the core mails an expired listing's item back as the same instance.
LISTING_HISTORY_SQL = (
    "SELECT SUBSTRING_INDEX(SUBSTRING_INDEX(command, 'guid:', -1), ' ', 1) "
    "AS item_guid, COUNT(*) AS listings FROM overseer_command "
    "WHERE kind = 'auction' AND command LIKE 'list guid:%%' "
    "AND status IN ('applied', 'delivered') GROUP BY item_guid"
)


def failed_listings(history_rows, carried_rows) -> dict:
    """(holder, entry) -> how many listings of that carried stack were applied.

    Only instances still carried count: a stack that sold is gone, and one that
    is still here after a listing was returned by the house unsold."""
    carried = {}
    for r in carried_rows:
        try:
            carried[int(r.get("item_guid"))] = (str(r["holder"]), int(r["entry"]))
        except (TypeError, ValueError, KeyError):
            continue
    out: dict = {}
    for h in history_rows:
        try:
            key = carried.get(int(h.get("item_guid")))
            n = int(h.get("listings"))
        except (TypeError, ValueError):
            continue
        if key is not None and n > 0:
            out[key] = max(out.get(key, 0), n)
    return out
