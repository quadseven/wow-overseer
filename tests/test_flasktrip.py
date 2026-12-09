"""Holds the flask trip table and its gate order to the realm's own facts.

WHY THIS SUITE EXISTS. Every row in flasktrip.TRIPS restates a fact that
raidcraft, raidsupply or a live read of the running worldserver (2026-12-09)
already measured, and a restated fact is a fact that can drift. Each test
below is the second copy of one of those facts, so a change to either side
lands as a red test and not as a trip that trains an alchemist for the wrong
rank or gathers the wrong herb - the same reason test_raidcraft keeps its own
MEASURED_* projections for raidcraft's hand-typed rows.

The gates are held to one fixed order (recipe, rank, reagents, lab, cast) so
a caller can never read two answers from one set of facts, and the sweep at
the bottom proves the only success word the module can answer is CAST with
every gate verifiably green - nothing in it records or implies a craft, whose
only completion is the worldserver's own record.
"""

import json
import unittest

import flasktrip
import raidcraft
import raidsupply
import tradespec

# ---------------------------------------------------------------------------
# THE LIVE READS, typed 2026-12-09 from the running worldserver and held here
# so a change lands as a red test. `raidsupply.TOP_RECIPES` names the four
# loot-only roads (LBRS, UBRS, Scholomance, Stratholme live) and their item
# entries; 6055, the entry fire potion's recipe, is the one vendor-sold one.
MEASURED_RECIPE_ITEMS = {
    # spell: (recipe item entry, vendor-sold?)
    7257: (6055, True),
    17574: (13494, False),
    17635: (13519, False),
    17636: (13520, False),
    17637: (13521, False),
}

# raidcraft.py's md5-verified Spell.dbc block, typed here entry by entry -
# the same read that settled raidgoals.RECIPES' reagent lines. (entry, count)
# in the block's own order, which a GATHER step's shortfall tuple follows.
MEASURED_REAGENTS = {
    17574: ((7068, 1), (13463, 1), (8925, 1)),
    17635: ((8846, 7), (13423, 3), (13468, 1), (8925, 1)),
    17636: ((13463, 7), (13467, 3), (13468, 1), (8925, 1)),
    17637: ((13463, 7), (13465, 3), (13468, 1), (8925, 1)),
}

# The one row whose counts this suite treats as unread: spellreagents.json
# lacks it, raidcraft's block covers its Greater sibling (17574) and not it,
# and raidsupply's Make row carries classic's counts but marks them not yet
# checked against the running worldserver. Pinned here so nobody "fills it
# in" from that unverified row - a trip with guessed reagents is a trip that
# gathers the wrong thing.
UNMEASURED_COUNTS = (7257,)

# raidcraft carries the three flasks and the Greater potion; the entry fire
# potion is raidsupply's row (its SUPPLIES stand-in, #892).
RAIDCRAFT_CARRIED = (17574, 17635, 17636, 17637)

# craftbook.json's Alchemy skill line.
ALCHEMY_LINE = "171"


def trip(spell):
    found = flasktrip.trip_for(spell)
    assert found is not None, "the table lost spell %d" % spell
    return found


class TestTable(unittest.TestCase):
    """Every row held to the module it restates."""

    def test_every_raidcraft_row_is_raidcrafts_row(self):
        for spell in RAIDCRAFT_CARRIED:
            one = trip(spell)
            row = raidcraft.by_spell(spell)
            self.assertIsNotNone(row, "raidcraft lost spell %d" % spell)
            self.assertEqual(row.name, one.name, spell)
            self.assertEqual(row.item, one.item, spell)
            self.assertEqual(row.floor, one.floor, spell)
            self.assertEqual(row.focus, one.focus, spell)
            # All four recipes are pattern-taught on this realm - an
            # auto-learned craft would make the recipe gate's learn/buy/hunt
            # roads the wrong shape entirely.
            self.assertEqual(row.taught, raidcraft.RECIPE_ITEM, spell)

    def test_the_entry_potion_is_raidsupplys_row(self):
        # raidcraft carries only the Greater potion; the entry fire potion is
        # raidsupply's stand-in supply (#892), and the trip holds to IT.
        mine = trip(7257)
        supply = next(
            one for one in raidsupply.SUPPLIES if one.make and one.make.spell == 7257
        )
        self.assertEqual(supply.entry, mine.item)
        self.assertEqual(supply.name, mine.name)
        self.assertEqual(supply.make.recipe_item, mine.recipe_item)
        self.assertEqual(supply.make.recipe_skill, mine.floor)
        # recipe_price nonzero is raidsupply's own "a vendor sells it" mark,
        # which is what makes the recipe gate a BUY and not a HUNT.
        self.assertGreater(supply.make.recipe_price, 0)
        self.assertTrue(mine.vendor_recipe)
        # The counts raidsupply carries but marks unverified on this realm -
        # pinned here to prove the trip refused them rather than lost them.
        self.assertEqual(
            tuple(supply.make.reagents)
            + tuple((entry, count) for entry, count, _ in supply.make.vendor),
            ((4402, 1), (3818, 1), (3372, 1)),
        )
        self.assertEqual(mine.reagents, ())

    def test_the_greater_potion_is_double_sourced(self):
        # raidcraft's md5-verified block and raidsupply's Make row are two
        # checked-in copies of the same measurement; they must agree.
        supply = next(
            one for one in raidsupply.SUPPLIES if one.make and one.make.spell == 17574
        )
        self.assertEqual(
            tuple(supply.make.reagents)
            + tuple((entry, count) for entry, count, _ in supply.make.vendor),
            MEASURED_REAGENTS[17574],
        )

    def test_floors_match_raidsupplys_raid_ranks(self):
        ranks = {name: rank for rank, name in raidsupply.ALCHEMY_RAID_RANKS}
        self.assertEqual(trip(7257).floor, ranks["Fire Protection Potion"])
        self.assertEqual(trip(17574).floor, ranks["Greater Fire Protection Potion"])
        for spell in (17635, 17636, 17637):
            self.assertEqual(trip(spell).floor, ranks["flasks"], spell)

    def test_recipe_items_match_the_live_reads(self):
        for spell, (entry, vendor) in MEASURED_RECIPE_ITEMS.items():
            one = trip(spell)
            self.assertEqual(one.recipe_item, entry, spell)
            self.assertEqual(one.vendor_recipe, vendor, spell)

    def test_reagents_are_the_verified_block(self):
        for spell, expected in MEASURED_REAGENTS.items():
            self.assertEqual(trip(spell).reagents, expected, spell)
        for spell in UNMEASURED_COUNTS:
            self.assertEqual(trip(spell).reagents, (), spell)

    def test_chromatic_resistance_is_absent_until_its_counts_are_read(self):
        self.assertIsNone(flasktrip.trip_for(17638))

    def test_craftbook_agrees_with_every_row(self):
        # craftbook's trivialLow for the entry fire potion, typed from the
        # committed projection (raidcraft carries no row for it).
        typed_yellow = {7257: 210}
        with open("craftbook.json", "r", encoding="utf-8") as handle:
            book = json.load(handle)
        for one in flasktrip.TRIPS:
            entry = book[ALCHEMY_LINE][str(one.spell)]
            # [name, reqSkillValue, trivialLow, acquireMethod, createdItem]
            self.assertEqual(entry[0], one.name, one.spell)
            if one.spell in RAIDCRAFT_CARRIED:
                self.assertEqual(
                    entry[2], raidcraft.by_spell(one.spell).yellow, one.spell
                )
            else:
                self.assertEqual(entry[2], typed_yellow[one.spell], one.spell)
            # AcquireMethod 0 is an explicit grant (trainer, quest or recipe
            # item), the only kind the recipe gate's roads serve.
            self.assertEqual(entry[3], tradespec.ACQUIRE_TRAINED, one.spell)
            self.assertEqual(entry[4], one.item, one.spell)

    def test_the_lab_focus_is_the_alchemy_labs_id(self):
        # Measured twice: raidcraft's Spell.dbc block names Alchemy Lab focus
        # 663, and the live gameobject_template read of 2026-12-09 found every
        # Alchemy Lab row type GOOBER with data0 = 663.
        self.assertEqual(flasktrip.ALCHEMY_LAB_FOCUS, 663)
        # And no row in the table demands it, which is that same measurement
        # and not an assumption.
        for one in flasktrip.TRIPS:
            self.assertEqual(one.focus, 0, one.spell)


# ---------------------------------------------------------------------------
# GATE FIXTURES. `held` is the alchemist the trip wants: recipe known, rank
# reached, every reagent in the bags, no focus. Each gate test below breaks
# exactly one leg of it.


def held(spell, skill=None, known=True, bags=None, name="Ugga"):
    one = trip(spell)
    if bags is None:
        bags = {entry: count for entry, count in one.reagents}
    return flasktrip.Alchemist(
        name,
        skill=one.floor if skill is None else skill,
        known=frozenset({spell}) if known else frozenset(),
        bags=bags,
    )


class TestGates(unittest.TestCase):
    """One fixed order - recipe, rank, reagents, lab, cast - first miss first."""

    def test_teaching_item_in_the_bags_learns(self):
        step = flasktrip.decide(trip(17635), held(17635, known=False, bags={13519: 1}))
        self.assertEqual(step.kind, flasktrip.LEARN)

    def test_vendor_recipe_buys(self):
        step = flasktrip.decide(trip(7257), held(7257, known=False, bags={}))
        self.assertEqual(step.kind, flasktrip.BUY)

    def test_loot_only_recipe_hunts(self):
        step = flasktrip.decide(trip(17635), held(17635, known=False, bags={}))
        self.assertEqual(step.kind, flasktrip.HUNT)
        for spell in (17574, 17636, 17637):
            step = flasktrip.decide(trip(spell), held(spell, known=False, bags={}))
            self.assertEqual(step.kind, flasktrip.HUNT, spell)

    def test_under_the_floor_trains(self):
        for spell in (7257, 17574, 17635, 17636, 17637):
            step = flasktrip.decide(
                trip(spell), held(spell, skill=trip(spell).floor - 1)
            )
            self.assertEqual(step.kind, flasktrip.TRAIN, spell)
        # The ticket's own facts: Cave's Ugga at alchemy 91 knows no flask and
        # sits 209 under the floor - the TRAIN answer is the honest one.
        ugga = flasktrip.Alchemist("Ugga", skill=91, known=frozenset({17635}))
        self.assertEqual(flasktrip.decide(trip(17635), ugga).kind, flasktrip.TRAIN)

    def test_unmeasured_counts_stand_down(self):
        step = flasktrip.decide(trip(7257), held(7257))
        self.assertEqual(step.kind, flasktrip.STAND_DOWN)
        self.assertIn("never", step.why)

    def test_short_bags_gather_in_the_trips_order(self):
        step = flasktrip.decide(
            trip(17635), held(17635, bags={8846: 5, 13423: 3, 13468: 1, 8925: 1})
        )
        self.assertEqual(step.kind, flasktrip.GATHER)
        self.assertEqual(step.short, ((8846, 2),))
        step = flasktrip.decide(trip(17635), held(17635, bags={}))
        self.assertEqual(
            step.short,
            tuple((entry, count) for entry, count in trip(17635).reagents),
        )

    def test_exact_bags_cast(self):
        # Held == per_cast is enough: DriveCraft eats the real bags, and one
        # short is one refused cast.
        bags = {8846: 7, 13423: 3, 13468: 1, 8925: 1}
        step = flasktrip.decide(trip(17635), held(17635, bags=bags))
        self.assertEqual(step.kind, flasktrip.CAST)

    def test_the_recipe_gate_answers_first(self):
        # Unknown recipe, no rank, empty bags: the first gate, not the loudest
        # shortage, is what a caller reads.
        step = flasktrip.decide(trip(17635), held(17635, skill=0, known=False, bags={}))
        self.assertEqual(step.kind, flasktrip.HUNT)

    def test_the_rank_gate_precedes_the_reagent_gate(self):
        step = flasktrip.decide(trip(17635), held(17635, skill=299, bags={}))
        self.assertEqual(step.kind, flasktrip.TRAIN)

    def test_the_reagent_gate_precedes_the_lab_gate(self):
        import dataclasses

        focused = dataclasses.replace(trip(17635), focus=flasktrip.ALCHEMY_LAB_FOCUS)
        step = flasktrip.decide(focused, held(17635, bags={}), labs=())
        self.assertEqual(step.kind, flasktrip.GATHER)

    def test_a_demanded_focus_without_a_lab_stands_down(self):
        import dataclasses

        focused = dataclasses.replace(trip(17635), focus=flasktrip.ALCHEMY_LAB_FOCUS)
        step = flasktrip.decide(focused, held(17635), labs=())
        self.assertEqual(step.kind, flasktrip.STAND_DOWN)
        # A verified lab of the WRONG focus is no lab at all.
        wrong = flasktrip.Lab(focus=999, spawn="somewhere")
        step = flasktrip.decide(focused, held(17635), labs=(wrong,))
        self.assertEqual(step.kind, flasktrip.STAND_DOWN)

    def test_a_verified_lab_casts_to_its_spawn(self):
        import dataclasses

        focused = dataclasses.replace(trip(17635), focus=flasktrip.ALCHEMY_LAB_FOCUS)
        lab = flasktrip.Lab(focus=663, spawn="lab-1", where="the cave")
        step = flasktrip.decide(focused, held(17635), labs=(lab,))
        self.assertEqual(step.kind, flasktrip.CAST)
        self.assertEqual(step.aim, "lab-1")

    def test_no_focus_casts_in_place(self):
        step = flasktrip.decide(trip(17635), held(17635))
        self.assertEqual(step.kind, flasktrip.CAST)
        self.assertEqual(step.aim, "")
        for spell in (17574, 17636, 17637):
            step = flasktrip.decide(trip(spell), held(spell))
            self.assertEqual(step.kind, flasktrip.CAST, spell)
            self.assertEqual(step.aim, "", spell)
        # 7257 with every other gate green still stands down: its counts were
        # never verified on this realm, and the reagent gate is the honest
        # end of that trip.
        step = flasktrip.decide(trip(7257), held(7257))
        self.assertEqual(step.kind, flasktrip.STAND_DOWN)


class TestNoInventedSuccess(unittest.TestCase):
    """The sweep: CAST only when every gate verifiably held."""

    def test_cast_only_with_every_gate_green(self):
        import dataclasses

        skills = (0, 100, 300)
        bag_sets = ("empty", "partial", "full")
        checked = 0
        for one in flasktrip.TRIPS:
            full = {entry: count for entry, count in one.reagents}
            partial = {entry: max(0, count - 1) for entry, count in full.items()}
            for skill in skills:
                for knows in (False, True):
                    for label in bag_sets:
                        bags = {"empty": {}, "partial": partial, "full": full}[label]
                        facts = flasktrip.Alchemist(
                            "X",
                            skill=skill,
                            known=frozenset({one.spell}) if knows else frozenset(),
                            bags=dict(bags),
                        )
                        focused = dataclasses.replace(one, focus=663)
                        for variant in (one, focused):
                            for labs in ((), (flasktrip.Lab(663, "l", "w"),)):
                                step = flasktrip.decide(variant, facts, labs=labs)
                                checked += 1
                                if step.kind != flasktrip.CAST:
                                    continue
                                # Every leg must verifiably have held.
                                self.assertTrue(knows, one.spell)
                                self.assertGreaterEqual(skill, one.floor, one.spell)
                                missing = flasktrip._shortfall(one, bags)
                                self.assertEqual(missing, (), one.spell)
                                if variant.focus:
                                    self.assertTrue(
                                        any(lab.focus == variant.focus for lab in labs),
                                        one.spell,
                                    )
        self.assertGreater(checked, 100)

    def test_no_fact_set_ever_yields_an_unknown_word(self):
        words = {
            flasktrip.LEARN,
            flasktrip.BUY,
            flasktrip.HUNT,
            flasktrip.TRAIN,
            flasktrip.GATHER,
            flasktrip.STAND_DOWN,
            flasktrip.CAST,
        }
        facts = flasktrip.Alchemist("X", skill=0)
        for one in flasktrip.TRIPS:
            self.assertIn(flasktrip.decide(one, facts).kind, words)


if __name__ == "__main__":
    unittest.main()
