"""The shared acore_world quest loot and chest queries (#3768).

The quest catalogue reads both queries through load(read, scope).
The bridge uses the same queries for class quests and questers and supplies
the item scope for each read.

load(read, scope) takes the item ids a quest asks for and returns LootFacts,
the rows of the two reads as the driver returned them. An empty scope reads
nothing. The rows are not reshaped here: questcatalogue still builds its own
evidence from them, as it did before the move.
"""

from __future__ import annotations

from dataclasses import dataclass

# `chance` is the percent a direct creature loot row gives the item, 0 where the
# world does not say it per item (a reference group, a creature_questitem row,
# a loot group row): 0 means unknown, never "never drops".
DROP_SQL = (
    "SELECT l.Item AS item, c.entry AS entry, l.Chance AS chance "
    "FROM acore_world.creature_loot_template l "
    "JOIN acore_world.creature_template c ON c.lootid = l.Entry WHERE l.Item IN ({ids}) "
    "UNION SELECT r.Item, c.entry, 0 FROM acore_world.creature_loot_template l "
    "JOIN acore_world.reference_loot_template r ON r.Entry = l.Reference "
    "JOIN acore_world.creature_template c ON c.lootid = l.Entry "
    "WHERE l.Reference <> 0 AND r.Item IN ({ids}) "
    # A quest-only drop can be listed in creature_questitem without an
    # ordinary loot-template row (Ghoul Rib for Ghoulish Effigy, #1931;
    # the same class the quester loot read fixed for quest 167).
    "UNION SELECT qi.ItemId AS item, c.entry AS entry, 0 "
    "FROM acore_world.creature_questitem qi "
    "JOIN acore_world.creature_template c ON c.entry = qi.CreatureEntry "
    "WHERE qi.ItemId IN ({ids})"
)
# Chests that hold an item: a required item with one of these is not
# "without a source" (#2735, #2736).
OBJECT_LOOT_SQL = (
    "SELECT DISTINCT l.Item AS item, g.entry AS entry "
    "FROM acore_world.gameobject_loot_template l "
    "JOIN acore_world.gameobject_template g ON g.type = 3 AND g.Data1 = l.Entry "
    "WHERE l.Item IN ({ids})"
)


@dataclass(frozen=True)
class LootFacts:
    """The creature drops and the chests that hold each item in scope."""

    drops: tuple = ()
    object_loot: tuple = ()


def load(read, scope) -> LootFacts:
    """Read drops and chests for `scope`, a collection of item ids.

    `read(sql)` returns rows. The ids go into each query sorted, de-duplicated
    and without zero, the same text the catalogue sent before the move."""
    ids = sorted({int(i) for i in scope} - {0})
    if not ids:
        return LootFacts()
    listed = ", ".join(map(str, ids))
    return LootFacts(
        drops=tuple(read(DROP_SQL.format(ids=listed)) or ()),
        object_loot=tuple(read(OBJECT_LOOT_SQL.format(ids=listed)) or ()),
    )
