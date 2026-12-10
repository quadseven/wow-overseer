"""The acore_world loot and chest reads of the quest catalogue (#3768).

questcatalogue.py used to keep its own copy of the creature drop and chest
SQL, beside a second copy in classquest.py. The catalogue now reads both
through load(read, scope): one place owns the query text, and a fix such as
the creature_questitem branch (#1931) lands once.

load(read, scope) takes the item ids a quest asks for and returns LootFacts,
the rows of the two reads as the driver returned them. An empty scope reads
nothing. The rows are not reshaped here: questcatalogue still builds its own
evidence from them, as it did before the move.
"""

from __future__ import annotations

from dataclasses import dataclass

DROP_SQL = (
    "SELECT l.Item AS item, c.entry AS entry FROM acore_world.creature_loot_template l "
    "JOIN acore_world.creature_template c ON c.lootid = l.Entry WHERE l.Item IN ({ids}) "
    "UNION SELECT r.Item, c.entry FROM acore_world.creature_loot_template l "
    "JOIN acore_world.reference_loot_template r ON r.Entry = l.Reference "
    "JOIN acore_world.creature_template c ON c.lootid = l.Entry "
    "WHERE l.Reference <> 0 AND r.Item IN ({ids}) "
    # A quest-only drop can be listed in creature_questitem without an
    # ordinary loot-template row (Ghoul Rib for Ghoulish Effigy, #1931;
    # the same class the quester loot read fixed for quest 167).
    "UNION SELECT qi.ItemId AS item, c.entry AS entry "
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
