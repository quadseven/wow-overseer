"""Which Darkmoon cards a raid seat may sell at a vendor (#3731).

WHY IT EXISTS. A deck needs one of each of its eight ranks, and the ace is the
rank a guild lacks. The common ranks pile up in the bags of its members, a seat
short of room carries them on every raid, and its bag plan kept them all: the
plan runs over many seats at once, and between them four ranks of a suit are
always found, so each card read as part of a set nobody collects.

THE RULE. A card is spare when the guild can still finish as many decks of its
suit as it holds aces without the seats' own copies. So a seat's card may go
only while the members who hold no raid seat, and the guild vault, hold at
least as many copies of that very card as the guild has aces of the suit. At
least one copy always stays with them, and two of a high rank (five to eight),
which drops less often. An ace is never spare, and nothing is spare in a guild
whose cards were not read.

Only copies outside the seats are counted, so two seats that sell on the same
pass cannot each count on the other's copy.

PURE: rows in, an answer out. The bridge supplies the read and the names.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass

import bag_pressure

ACE = "Ace"
HIGH_RANKS = frozenset({"Five", "Six", "Seven", "Eight"})
KEEP_COMMON = 1
KEEP_HIGH = 2

CARD_NAMES = tuple(sorted(bag_pressure._DARKMOON_CARDS))
_MARKS = ",".join(["%s"] * len(CARD_NAMES))

# Every card a guild holds: `holder` is the member, '' for the guild vault.
# `in_hand` is 0 for a card in the mail or at the auction house: such an ace
# still counts as an ace, and such a copy is no copy to rely on.
# Parameters: the guild id, CARD_NAMES, the guild id, CARD_NAMES.
GUILD_CARDS_SQL = (
    "SELECT c.name AS holder, it.name AS card, SUM(ii.count) AS units, "  # noqa: S608 - module constants only
    "ci.item IS NOT NULL AS in_hand "
    "FROM guild_member gm "
    "JOIN characters c ON c.guid = gm.guid "
    "JOIN item_instance ii ON ii.owner_guid = gm.guid "
    "JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
    "LEFT JOIN character_inventory ci ON ci.item = ii.guid "
    f"WHERE gm.guildid = %s AND it.name IN ({_MARKS}) "
    "GROUP BY c.name, it.name, ci.item IS NOT NULL "
    "UNION ALL "
    "SELECT '' AS holder, it.name AS card, SUM(ii.count) AS units, 1 AS in_hand "
    "FROM guild_bank_item gbi "
    "JOIN item_instance ii ON ii.guid = gbi.item_guid "
    "JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
    f"WHERE gbi.guildid = %s AND it.name IN ({_MARKS}) "
    "GROUP BY it.name"
)


@dataclass(frozen=True)
class Stock:
    """A guild's cards: suit -> aces it owns, card -> copies outside the seats."""

    aces: Mapping[str, int]
    outside: Mapping[str, int]


def stock_from_rows(rows: Iterable[Mapping], seats: Collection[str]) -> Stock:
    """The guild's stock from `GUILD_CARDS_SQL` rows; `seats` are the holders
    whose copies are not relied on."""
    aces: dict[str, int] = {}
    outside: dict[str, int] = {}
    for row in rows:
        name = str(row["card"])
        card = bag_pressure.darkmoon_card(name)
        if card is None:
            continue
        rank, suit = card
        units = int(row["units"])
        if rank == ACE:
            aces[suit] = aces.get(suit, 0) + units
        elif int(row["in_hand"]) and str(row["holder"]) not in seats:
            outside[name] = outside.get(name, 0) + units
    return Stock(aces, outside)


def spare(name: str, stock: Stock | None) -> bool:
    """May a seat sell this card? False for an ace, for anything that is no
    card, and when the guild's cards were not read."""
    card = bag_pressure.darkmoon_card(name)
    if card is None or stock is None:
        return False
    rank, suit = card
    if rank == ACE:
        return False
    keep = KEEP_HIGH if rank in HIGH_RANKS else KEEP_COMMON
    return stock.outside.get(name, 0) >= max(keep, stock.aces.get(suit, 0))
