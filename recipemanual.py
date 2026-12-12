"""Buying the Smoked Bear Meat recipe manual, which no errand writes yet.

infra#1337. `Smoked Bear Meat` (spell 8607) is taught by a manual bought from
a vendor, and nothing on the site writes the purchase errand. The module side
is already merged in mod-overseer: it reads `overseer_roster.buy_recipe_item`
(`<item entry>:<vendor entry>`), walks the character to that vendor, buys and
uses the manual, and clears the column on success or refusal. No Python code
writes the column today. This module does.

THE MANUAL. Recipe: Smoked Bear Meat - item 6892, spell 8607, learned at
Cooking 40, 250 copper - sold by two world-data vendors: Drac Roughcut 1465
(Alliance) and Andrew Hilbert 3556 (Horde). A character buys it once; after the
manual is used the spell is known and the item is gone, so a second purchase is
a no-op this module must not write.

PURE MODULE, same seam as trainjob.py, travel.py and professions.py: rows in, a
decision and some statements out. No MySQL, no Discord, no LLM. bridge.py reads
the rows, runs the statements and logs one line.

WHY THESE GATES, EACH OF THEM. The manual opens the 8607 route only while
Cooking is between the manual's own rank (40) and the top of that route (119);
below 40 the manual cannot yet be learned and above 119 another recipe is the
point.
A character that already knows spell 8607 or already carries item 6892 needs no
manual, and one short of 250 copper cannot pay. The vendor is chosen by faction
- Alliance buys from Drac Roughcut, Horde from Andrew Hilbert - and a character
whose race is neither is held back, not guessed at. And nothing is written while
an errand is already in flight: `buy_recipe_item`, `travel_npc`, `learn_skill`,
`unlearn_skill` and `craft_spell` must all be empty, because any one of them
owns the character's travel this cycle and overwriting it is the second-writer
collision this codebase has already paid for on exactly these columns.
"""

from __future__ import annotations

from dataclasses import dataclass

# goals.SKILL_IDS["cooking"]; restated here because this module is pure and the
# skill id is a fact of the deployed world, not a decision this module makes.
COOKING = 185

MANUAL_ITEM = 6892  # Recipe: Smoked Bear Meat
SPELL = 8607  # Smoked Bear Meat
MANUAL_RANK = 40  # the Cooking rank the manual is learned at
ROUTE_TOP = 119  # the top of the 8607 route in craft.RECIPES[185]
COPPER = 250  # the manual's price

ALLIANCE = "Alliance"
HORDE = "Horde"

# Race -> faction, 3.3.5a, the same split core._ALLIANCE_RACES /
# core._HORDE_RACES records. Missing or unknown races count as neither and the
# character is held back: a vendor the character cannot reach is no reason to
# write an errand.
ALLIANCE_RACES = frozenset({1, 3, 4, 7, 11})
HORDE_RACES = frozenset({2, 5, 6, 8, 10})

# faction -> (vendor name, vendor entry). buy_recipe_item carries the entry.
VENDORS = {
    ALLIANCE: ("Drac Roughcut", 1465),
    HORDE: ("Andrew Hilbert", 3556),
}

# vendor entry -> (vendor name, faction), so the log can name the seller.
_ENTRY_TO_VENDOR = {entry: (name, side) for side, (name, entry) in VENDORS.items()}


def faction(race: int) -> str:
    """The character's faction, or '' when it is not known."""
    if race in ALLIANCE_RACES:
        return ALLIANCE
    if race in HORDE_RACES:
        return HORDE
    return ""


def vendor_entry(race: int) -> int:
    """The vendor entry this character's faction buys the manual from, or 0."""
    side = faction(race)
    return VENDORS[side][1] if side else 0


@dataclass(frozen=True)
class Row:
    """One `overseer_roster` row, plus what the world says about the manual.

    `cooking` is the Cooking skill value the character holds.
    `race` is the roster's `race` column and decides which vendor.
    `money` is the copper the character carries.
    `spell_8607` is how many times spell 8607 appears in the spellbook read
    for this cycle; 0 means the character does not know Smoked Bear Meat yet.
    `item_6892` is how many copies of the manual the character is carrying.
    `buy_recipe_item`, `travel_npc`, `learn_skill`, `unlearn_skill` and
    `craft_spell` are the roster's own errand columns; all empty means no errand
    is in flight for this character.
    """

    character: str
    cooking: int = 0
    race: int = 0
    money: int = 0
    spell_8607: int = 0
    item_6892: int = 0
    buy_recipe_item: str = ""
    travel_npc: str = ""
    learn_skill: int = 0
    unlearn_skill: int = 0
    craft_spell: int = 0
    leads: bool = False


@dataclass(frozen=True)
class Purchase:
    """One purchase to write: the character and the `buy_recipe_item` value.

    The value is `<manual item entry>:<vendor entry>`, the shape mod-overseer's
    buyer reads and walks to.
    """

    character: str
    buy_recipe_item: str


@dataclass(frozen=True)
class Plan:
    """The purchases to write this cycle, one per eligible roster character."""

    purchases: tuple = ()


def _slot_free(row) -> bool:
    """No errand is in flight for this character."""
    return (
        not str(row.buy_recipe_item or "").strip()
        and not str(row.travel_npc or "").strip()
        and int(row.learn_skill or 0) == 0
        and int(row.unlearn_skill or 0) == 0
        and int(row.craft_spell or 0) == 0
    )


def plan(rows) -> Plan:
    """The purchases to write, one per eligible roster character.

    A character is eligible when Cooking sits between the manual's rank and the
    top of the 8607 route, the spell is not known, the manual is not carried,
    the copper covers the price, the faction is known, and no errand is in
    flight.
    """
    rows = list(rows or ())
    purchases = []
    for row in rows:
        if not _slot_free(row):
            continue
        cooking = int(row.cooking or 0)
        if not (MANUAL_RANK <= cooking <= ROUTE_TOP):
            continue
        if int(row.spell_8607 or 0):
            continue
        if int(row.item_6892 or 0):
            continue
        if int(row.money or 0) < COPPER:
            continue
        entry = vendor_entry(int(row.race or 0))
        if not entry:
            continue
        purchases.append(
            Purchase(
                character=str(row.character),
                buy_recipe_item="%d:%d" % (MANUAL_ITEM, entry),
            )
        )
    return Plan(purchases=tuple(purchases))


def statements(plan) -> list:
    """The writes, as (sql, params) pairs for one cursor.

    Every statement is a compare-and-swap: it sets `buy_recipe_item` only onto
    a row whose errand columns are still exactly what this pass read, so a
    writer that took the column in between keeps it and the next cycle
    re-decides. ORDER MATTERS AND IS THE ORDER RETURNED.
    """
    out = []
    for purchase in getattr(plan, "purchases", ()) or ():
        out.append(
            (
                "UPDATE overseer_roster SET buy_recipe_item = %s "
                "WHERE name = %s AND buy_recipe_item = '' "
                "AND travel_npc = '' AND learn_skill = 0 "
                "AND unlearn_skill = 0 AND craft_spell = 0",
                (purchase.buy_recipe_item, purchase.character),
            )
        )
    return out


def report(plan) -> str:
    """One sentence for the log, saying what was bought and for whom."""
    said = []
    for purchase in getattr(plan, "purchases", ()) or ():
        entry = int(purchase.buy_recipe_item.rsplit(":", 1)[1])
        vendor_name, side = _ENTRY_TO_VENDOR[entry]
        said.append(
            "%s: a Recipe: Smoked Bear Meat manual (item %d) from %s at %s "
            "copper; the worldserver walks them there and clears the column "
            "when the buy lands"
            % (
                purchase.character,
                MANUAL_ITEM,
                vendor_name,
                COPPER,
            )
        )
    return ". ".join(said)
