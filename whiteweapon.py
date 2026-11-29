"""Why a guild member at level 50 and up still wields a white weapon (#2372).

A NAMED REASON FOR EVERY WHITE WEAPON. The quality floor (gearup.
_below_quality_floor) lets a usable green replace a worn grey or white, but
only where a green is on offer, and at level 50 and up a vendor stocks
almost none: read on the dev realm on 2026-11-29, the world's vendors sell two
unlimited-stock green weapons a level 60 can use, against about 150 white
ones. The other source is a guildmate's bags, which the guild route ranks by
item level and logs per item, never per wearer. So the 2026-11-28 sweep found
22 white weapons in main hands, off hands and ranged slots at 50 and up, and
no line anywhere said why any one of them stayed.

This module names that reason, one line per worn white weapon: the
guildmate's piece that would replace it and what holds that piece back, or
that no online guildmate carries one. Pure: rows and the guild route's own
decision in, lines out. gear.py's opinion (the gain, whether a holder would
wear a piece, the gain a hand-over needs) comes in through bag_pressure, the
one adapter that imports gear (bag_pressure.white_weapon_reasons).
"""

from dataclasses import dataclass

# The level the sweep on #2359 judges: below it a white weapon is ordinary.
MIN_LEVEL = 50
POOR, COMMON, UNCOMMON = 0, 1, 2

# character_inventory equipment positions of the three weapon slots.
MAIN_HAND, OFF_HAND, RANGED = 15, 16, 17
SLOT_WORDS = {MAIN_HAND: "main hand", OFF_HAND: "off hand", RANGED: "ranged slot"}

# InventoryType values that are weapons (a shield, 14, and a held off-hand
# item, 23, are not), and which carried weapon types replace which slot.
WEAPON_TYPES = frozenset({13, 15, 17, 21, 22, 25, 26})
REPLACES = {
    MAIN_HAND: frozenset({13, 17, 21}),
    OFF_HAND: frozenset({13, 22}),
    RANGED: frozenset({15, 25, 26}),
}


@dataclass(frozen=True)
class WhiteWeapon:
    """One grey or white weapon worn in a weapon slot by a member at 50+."""

    name: str
    level: int
    position: int
    item: str
    item_level: int
    quality: int


def worn_whites(equipped_rows, min_level=MIN_LEVEL) -> list:
    """The grey and white weapons worn at `min_level` and up, from the guild
    route's equipped rows (they carry `quality` and `item_name`). A row that
    does not state its quality is left out rather than guessed."""
    out = []
    for row in equipped_rows or ():
        try:
            level = int(row["level"])
            position = int(row["equipment_slot"])
            inventory_type = int(row["inventory_type"])
            quality = row.get("quality")
            if quality is None:
                continue
            quality = int(quality)
            item_level = int(row["item_level"])
        except (KeyError, TypeError, ValueError):
            continue
        if (
            level < min_level
            or position not in SLOT_WORDS
            or inventory_type not in WEAPON_TYPES
            or quality > COMMON
        ):
            continue
        out.append(
            WhiteWeapon(
                name=str(row["name"]),
                level=level,
                position=position,
                item=str(row.get("item_name") or "item %d" % item_level),
                item_level=item_level,
                quality=quality,
            )
        )
    return sorted(out, key=lambda w: (w.name, w.position))


def _sources(white, character, holdings, gain_of) -> list:
    """(gain, holding) for each carried green or better that would replace
    `white` on `character`, the best first."""
    out = []
    for holding in holdings:
        if (
            holding.holder == white.name
            or holding.soulbound
            or int(holding.quality) < UNCOMMON
            or int(holding.inventory_type) not in REPLACES[white.position]
            or int(holding.item_level) <= white.item_level
        ):
            continue
        gain, _why = gain_of(holding, character)
        if gain > 0:
            out.append((int(gain), holding))
    out.sort(key=lambda s: (-s[0], s[1].name, int(s[1].guid)))
    return out


def _held_back(holding, gain, white, characters, grants, wears, clear_gain):
    """(rank, what the guild route does with `holding` for `white`'s wearer).

    The rank orders the sources by how near each is to moving: routed to the
    wearer, routed to someone else, held by a route rule, kept by a holder
    who would wear it."""
    for route in grants or ():
        if int(route.guid) != int(holding.guid):
            continue
        if route.taker == white.name:
            return 0, "the guild route hands it over when the two can meet"
        return 1, "the guild route gives it to %s first, who gains more" % (route.taker)
    holder = characters.get(holding.holder)
    if holder is not None and wears(holding, holder)[0]:
        return 3, "%s would wear it, so it stays" % holding.holder
    if holding.has_effect:
        return 2, (
            "it carries an effect item level cannot price, so the guild route "
            "does not move it"
        )
    if gain < clear_gain:
        return 2, "the gain is under the %d item levels a hand-over needs" % (
            clear_gain
        )
    return 2, "the guild route ranks someone else for it"


def reasons(
    equipped_rows,
    candidates,
    holdings,
    grants=(),
    *,
    gain_of,
    wears,
    clear_gain,
    min_level=MIN_LEVEL,
):
    """One named reason per grey or white weapon worn at `min_level` and up.

    `candidates` are the guild route's (gear.Candidate, online members),
    `holdings` its guildmate holdings (bag_pressure.guild_route_holdings) and
    `grants` the routes it decided. `gain_of` is gear.upgrade_gain, `wears`
    gear.would_wear and `clear_gain` gear.CLEAR_GAIN. A wearer the route did not read (offline,
    or no candidate) gets no line: nothing here knows what it could take.
    """
    characters = {c.name: c.character for c in candidates or ()}
    holdings = list(holdings or ())
    lines = []
    for white in worn_whites(equipped_rows, min_level):
        character = characters.get(white.name)
        if character is None:
            continue
        head = "%s (level %d) keeps %s %s in the %s (item level %d)" % (
            white.name,
            white.level,
            "grey" if white.quality == POOR else "white",
            white.item,
            SLOT_WORDS[white.position],
            white.item_level,
        )
        found = _sources(white, character, holdings, gain_of)
        if not found:
            lines.append(
                "%s: no online guildmate carries a green or better weapon for "
                "that slot it can use, and a vendor rarely stocks one at this "
                "level; it waits on a drop or a quest reward" % head
            )
            continue
        # The source nearest to moving is named, the higher gain first.
        held = sorted(
            (_held_back(h, g, white, characters, grants, wears, clear_gain), -g, i)
            for i, (g, h) in enumerate(found)
        )
        (_rank, why), _neg, index = held[0]
        gain, best = found[index]
        more = len(found) - 1
        lines.append(
            "%s: %s carries %s (item level %d, +%d) for it; %s%s"
            % (
                head,
                best.holder,
                best.name,
                int(best.item_level),
                gain,
                why,
                "; %d other piece(s) could also replace it" % more if more else "",
            )
        )
    return lines
