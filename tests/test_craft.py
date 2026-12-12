"""Which recipe a character should stand and cast, to level a crafting trade.

WHY THIS SUITE EXISTS (tracker-46b60185). craft.py answers exactly one question -
given a character who already holds a crafting skill at some value, which
recipe (if any) is worth aiming them at right now - and nothing else. The
mod_overseer.cpp side (DriveCraft) is what actually casts the spell and reads
the reagents back from the character's real bags; this module never touches
either, which is what these tests hold it to.
"""

import pathlib
import unittest
from unittest import mock

import craft
import craft_rhythm
import goals
import professions
import source_utils
import travel

# ---------------------------------------------------------------------------
# THE WORLDSERVER'S OWN ANSWER FOR EVERY SPELL `craft.RECIPES` NAMES.
# `Spell.dbc` field 18, `RequiresSpellFocus`, resolved through
# `SpellFocusObject.dbc`: 0 none, 1 Anvil, 2 Loom, 3 Forge, 4 Cooking Fire.
#
# WHY THIS TABLE EXISTS AT ALL (tracker-dd64929d, built as part of tracker-29f4693e). The
# guard this replaces was `assertEqual(recipe.focus, 0)`, and `Recipe.focus`
# DEFAULTS to 0 - so it compared the declared field against itself and could
# never fail. Eleven Engineering entries declared 0 while the server required
# an Anvil, every one of them refused on every twenty-second poll for its whole
# life, in a table that had a test for exactly this. tracker-770ce471 worked around
# it by pinning focus-4 spell ids by number and tracker-e977da5e did the same for the
# smelts; both catch one focus id each and neither catches a wrong value for
# any spell nobody happened to list. This is the projection tracker-dd64929d asked
# for instead: every id the table names, against the server's answer, so a new
# entry cannot be added without stating a measurement in a second place.
#
# PROVENANCE, AND IT IS CHECKABLE RATHER THAN ASSERTED. Read on 2026-09-13 from
# `/azerothcore/env/dist/data/dbc/` copied out of the running worldserver pod
# and md5-verified byte-identical against the pod's own `md5sum`:
#
#     Spell.dbc             543b9fe61355b6a77a01714d52fea2e5   49839 x 234
#     SkillLineAbility.dbc  d8c11abfcfe70596cb9068c0e97a1d9a   10219 x 14
#     SpellFocusObject.dbc  797c65a49ae1e6336c9d851eb18011e0
#
# `tools/spell_focus_from_dbc.py` regenerates this block from those files, so
# the next reader re-derives it in one command rather than by hand.
#
# THE FIELD INDEX IS THE TRAP, AND THE ANCHOR DOES NOT CATCH IT. tracker-fedba3eb's
# anchor - spell 2963 resolves to Reagent[0]=2589, ReagentCount[0]=2 - proves
# Reagent/ReagentCount/EffectItemType/SpellName and touches neither focus nor
# tool. `RequiresSpellFocus` is field **18** and `EquippedItemClass` field
# **68** in the 3.3.5a layout. Read at 23 and 69 - which a first pass at this
# did, and which tracker-e977da5e's own write-up implies - every smelt answers
# `focus = 0` and only eleven spells in the whole file carry any value at all.
# The tell is the total: the real field is non-zero for 647 Anvil spells alone.
MEASURED_FOCUS = {
    # TAILORING
    2963: 0,
    8776: 0,
    2964: 0,
    3757: 0,
    3839: 0,
    8760: 0,
    8762: 0,
    3865: 0,
    8791: 0,
    8799: 0,
    12053: 0,
    12065: 0,
    18401: 0,
    18402: 0,
    18417: 0,
    # FIRST AID
    3275: 0,
    3276: 0,
    3277: 0,
    3278: 0,
    7928: 0,
    7929: 0,
    10840: 0,
    10841: 0,
    18629: 0,
    18630: 0,
    # ENGINEERING - eleven Anvils, and tracker-dd64929d is the issue for them
    3918: 0,
    3922: 1,
    7430: 1,
    3923: 1,
    3929: 0,
    3931: 0,
    3973: 0,
    3938: 1,
    3953: 0,
    3945: 0,
    12585: 0,
    12590: 1,
    12589: 1,
    12591: 1,
    12599: 1,
    12619: 1,
    19788: 0,
    19791: 1,
    19795: 1,
    # MINING - the smelts have explicit focus routes
    2657: 3,
    2659: 3,
    14891: 543,
    # COOKING
    2538: 4,
    2540: 4,
    8607: 4,
    2545: 4,
    3397: 4,
    15855: 4,
    18243: 4,
    24801: 4,
    # ALCHEMY - 3450 and 11467 are the raid-consumable brackets, and their
    # focus is a measurement rather than an inherited assumption: the brief
    # that asked for them stated that Alchemy's high-tier flasks need an
    # "Alchemy Lab" focus, and on this realm that is FALSE for every flask,
    # elixir and potion. Alchemy Lab is focus 663 and exactly six spells in
    # the whole file want it, all of them Alchemist's Stones.
    2330: 0,
    2337: 0,
    3447: 0,
    3450: 0,
    3173: 0,
    7181: 0,
    11449: 0,
    11450: 0,
    11457: 0,
    11460: 0,
    11467: 0,
    17553: 0,
    17556: 0,
    # BLACKSMITHING - 2665 is gone, see craft.py's COLOUR BANDS block, and
    # 9920 Solid Grinding Stone is gone too, replaced at the same bracket by
    # 9918 Solid Sharpening Stone - see craft.py's RAID CONSUMABLES block
    2660: 0,
    3320: 0,
    3326: 0,
    3337: 0,
    9918: 0,
    16641: 0,
    # The worn recipes: Anvil, and a Blacksmith Hammer in the bags.
    7818: 1,
    2666: 1,
    14379: 1,
    2668: 1,
    2672: 1,
    3506: 1,
    3501: 1,
    7223: 1,
    9928: 1,
    9935: 1,
    9964: 1,
    16649: 1,
    16657: 1,
    # LEATHERWORKING
    2881: 0,
    2152: 0,
    9058: 0,
    3756: 0,
    3763: 0,
    2167: 0,
    7135: 0,
    20649: 0,
    3818: 0,
    3780: 0,
    7151: 0,
    7156: 0,
    10487: 0,
    10507: 0,
    10548: 0,
    10558: 0,
    19052: 0,
    19082: 0,
    # ENCHANTING (#2411)
    7418: 0,
    7457: 0,
    14807: 0,
    7857: 0,
    13501: 0,
    13642: 0,
    13661: 0,
    13746: 0,
    13822: 0,
    13939: 0,
    20008: 0,
    20028: 0,
}

# THE SIBLING PROJECTION, FOR THE TWO FIELDS NOTHING CHECKED AT ALL.
# spell id -> (MinSkillLineRank, TrivialSkillLineRankLow, TrivialSkillLineRankHigh)
# straight out of the running worldserver's `SkillLineAbility.dbc`
# (d8c11abfcfe70596cb9068c0e97a1d9a), regenerated by
# tools/spell_bands_from_dbc.py. Checked in for the same reason MEASURED_FOCUS
# is: CI runs this suite stdlib-only with no cluster access, so a checked-in
# projection is the only form of the server's answer a pull request can be
# gated on, and being a second copy is the point - one of the two has to be
# typed from memory and the other cannot be.
#
# `min_skill` and `max_skill` were guide numbers until this table existed, and
# TEN of the sixty-one entries disagreed with the realm. See craft.py's COLOUR
# BANDS block for the list and for why a wrong edge is invisible from outside.
MEASURED_BANDS = {
    # TAILORING
    2963: (1, 25, 50),
    8776: (1, 50, 85),
    2964: (1, 90, 105),
    3757: (1, 105, 140),
    3839: (1, 135, 145),
    8760: (1, 155, 165),
    8762: (1, 170, 180),
    3865: (1, 180, 185),
    8791: (1, 205, 225),
    8799: (1, 215, 235),
    12053: (1, 230, 260),
    12065: (1, 240, 270),
    18401: (1, 255, 260),
    18402: (1, 270, 300),
    18417: (1, 290, 320),
    # FIRST AID
    3275: (1, 30, 60),
    3276: (1, 50, 100),
    3277: (1, 80, 150),
    3278: (1, 115, 185),
    7928: (1, 150, 210),
    7929: (1, 180, 240),
    10840: (1, 210, 270),
    10841: (1, 240, 300),
    18629: (1, 260, 320),
    18630: (1, 290, 350),
    # ENGINEERING
    3918: (1, 20, 40),
    3922: (1, 45, 60),
    7430: (1, 70, 90),
    3923: (1, 60, 90),
    3929: (1, 85, 95),
    3931: (1, 90, 105),
    3973: (1, 110, 140),
    3938: (1, 105, 155),
    3953: (145, 145, 195),
    3945: (1, 125, 145),
    12585: (1, 175, 195),
    12590: (1, 175, 215),
    12589: (1, 195, 235),
    12591: (1, 200, 240),
    12599: (1, 215, 255),
    12619: (1, 235, 275),
    19788: (1, 250, 260),
    19791: (1, 280, 300),
    19795: (1, 295, 315),
    # MINING
    2657: (1, 25, 70),
    2659: (65, 65, 115),
    14891: (1, 300, 310),
    # COOKING
    2538: (1, 45, 85),
    2540: (1, 45, 85),
    8607: (40, 80, 120),
    2545: (85, 125, 165),
    3397: (110, 150, 190),
    15855: (175, 215, 255),
    18243: (250, 275, 295),
    24801: (285, 310, 335),
    # ALCHEMY - 2337's floor of 80 is the twenty-point wall Ugga walked into
    2330: (1, 55, 95),
    2337: (80, 85, 125),
    3447: (1, 135, 175),
    3450: (1, 195, 235),
    3173: (1, 145, 185),
    7181: (1, 175, 215),
    11449: (1, 205, 245),
    11450: (1, 215, 255),
    11457: (1, 230, 270),
    11460: (1, 245, 285),
    11467: (1, 255, 295),
    17553: (1, 275, 315),
    17556: (1, 290, 330),
    # BLACKSMITHING
    2660: (1, 15, 55),
    3320: (1, 45, 85),
    3326: (1, 75, 100),
    3337: (1, 125, 150),
    9918: (1, 200, 210),
    16641: (1, 255, 260),
    7818: (1, 105, 110),
    2666: (80, 110, 150),
    14379: (1, 155, 160),
    2668: (95, 145, 175),
    2672: (120, 150, 180),
    3506: (1, 180, 205),
    3501: (1, 190, 215),
    7223: (1, 210, 235),
    9928: (1, 225, 245),
    9935: (1, 235, 255),
    9964: (1, 255, 275),
    16649: (1, 290, 310),
    16657: (1, 315, 335),
    # LEATHERWORKING
    2881: (1, 20, 40),
    2152: (1, 30, 60),
    9058: (1, 40, 70),
    3756: (1, 85, 115),
    3763: (1, 110, 140),
    2167: (100, 125, 150),
    7135: (1, 140, 165),
    20649: (1, 150, 160),
    3818: (1, 160, 170),
    3780: (1, 170, 190),
    7151: (1, 195, 215),
    7156: (1, 210, 230),
    10487: (1, 220, 240),
    10507: (1, 225, 245),
    10548: (1, 250, 270),
    10558: (1, 255, 275),
    19052: (1, 285, 305),
    19082: (1, 310, 330),
    # ENCHANTING (#2411)
    7418: (1, 70, 110),
    7457: (1, 100, 140),
    14807: (1, 110, 150),
    7857: (1, 145, 185),
    13501: (1, 155, 195),
    13642: (1, 185, 225),
    13661: (1, 200, 240),
    13746: (1, 225, 265),
    13822: (1, 230, 270),
    13939: (1, 260, 300),
    20008: (1, 275, 315),
    20028: (1, 305, 340),
}

# The eleven entries that declare a focus nothing in this repo walks to yet.
# NOT an excuse list: the test below asserts this is EXACTLY the set, so a
# twelfth cannot be added, and each of these is already filed (tracker-dd64929d for
# the table, tracker-7325b558 for the anvil walk). They are Engineering's whole
# ladder above Rough Blasting Powder.
FOCUS_WITHOUT_A_WALK = {
    3922,
    7430,
    3923,
    3938,
    12590,
    12589,
    12591,
    12599,
    12619,
    19791,
    19795,
}

# THE WORN BLACKSMITHING RECIPES (Anvil plus a Blacksmith Hammer) are NOT in
# that debt: DriveCraft walks a smith to the Anvil and fetches the hammer
# (tracker-a6327b37, live on the dev realm), and craft.TOOL_WALKS names the
# hammer, so `craft.walked` is true for them (#1590).


class RecipeForTests(unittest.TestCase):
    def test_woolen_bag_carries_tailoring_from_101_to_124(self):
        """The operator's 2026-10-05 ask: Og levels tailoring, and the family
        gets bigger bags. Woolen Bag is both, and its edges are the realm's:
        taught at 80, grey at 140, handing off to Bolt of Silk Cloth at 125."""
        tailoring = goals.SKILL_IDS["tailoring"]
        for value in (101, 110, 124):
            with self.subTest(value=value):
                self.assertEqual(craft.recipe_for(tailoring, value).spell_id, 3757)
        self.assertEqual(craft.recipe_for(tailoring, 100).spell_id, 2964)
        self.assertEqual(craft.recipe_for(tailoring, 125).spell_id, 3839)

    def test_tailoring_climbs_without_a_break_from_1_to_300(self):
        """Every value from 1 to 300 has a recipe, so a tailor is never left at
        a value with nothing to cast. 145-174, 185-249 and 260-300 were the
        gaps where `recipe_for` answered None and Og stopped leveling."""
        tailoring = goals.SKILL_IDS["tailoring"]
        missing = [v for v in range(1, 301) if craft.recipe_for(tailoring, v) is None]
        self.assertEqual(missing, [])

    def test_the_filled_bands_follow_the_route(self):
        """Each filled band hands to the rung the route names, at the edges the
        realm's trainer ranks and grey values allow."""
        tailoring = goals.SKILL_IDS["tailoring"]
        route = (
            (145, 159, 8760),  # Azure Silk Hood
            (160, 174, 8762),  # Silk Headband
            (175, 184, 3865),  # Bolt of Mageweave
            (185, 204, 8791),  # Crimson Silk Vest
            (205, 214, 8799),  # Crimson Silk Pantaloons
            (215, 224, 12053),  # Black Mageweave Gloves
            (225, 249, 12065),  # Mageweave Bag
            (250, 259, 18401),  # Bolt of Runecloth
            (260, 284, 18402),  # Runecloth Belt
            (285, 300, 18417),  # Runecloth Gloves
        )
        for low, high, spell in route:
            for value in (low, high):
                with self.subTest(value=value):
                    self.assertEqual(craft.recipe_for(tailoring, value).spell_id, spell)

    def test_no_rung_starts_below_the_rank_a_trainer_teaches_it(self):
        """`trainer_spell.ReqSkillRank` (read 2026-10-05) is the real learn
        gate; MEASURED_BANDS' MinSkillLineRank is 1 for every tailoring craft,
        so it cannot catch a rung aimed below the trainer's rank."""
        taught = {
            8760: 145,
            8762: 160,
            8791: 185,
            8799: 195,
            12053: 215,
            12065: 225,
            18402: 255,
            18417: 275,
        }
        for recipe in craft.RECIPES[goals.SKILL_IDS["tailoring"]]:
            if recipe.spell_id in taught:
                with self.subTest(recipe=recipe.name):
                    self.assertGreaterEqual(recipe.min_skill, taught[recipe.spell_id])

    def test_the_pattern_taught_runecloth_bag_is_not_a_rung(self):
        """Runecloth Bag (18405) is taught only by Pattern 14468, which no
        trainer replaces; nothing on the ladder learns from a pattern."""
        spells = {r.spell_id for r in craft.RECIPES[goals.SKILL_IDS["tailoring"]]}
        self.assertNotIn(18405, spells)

    def test_finds_linen_belt_bracket(self):
        # tracker-7a8ba596's own acceptance criteria: the first Tailoring bracket
        # unblocked once craft_supply.REAGENTS could buy its thread.
        recipe = craft.recipe_for(goals.SKILL_IDS["tailoring"], 61)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 8776)
        self.assertEqual(
            craft.recipe_for(goals.SKILL_IDS["tailoring"], 67).spell_id, 8776
        )

    def test_woolen_cloth_bracket_starts_after_linen_belt(self):
        # Woolen Cloth's own min_skill shifted from the guide's 61 to 68 to
        # make room for Linen Belt (61-67) directly below it.
        recipe = craft.recipe_for(goals.SKILL_IDS["tailoring"], 68)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 2964)

    def test_returns_none_above_every_bracket(self):
        self.assertIsNone(craft.recipe_for(goals.SKILL_IDS["tailoring"], 301))

    def test_finds_bolt_of_woolen_cloth_bracket(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["tailoring"], 75)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 2964)

    def test_finds_bolt_of_silk_cloth_bracket(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["tailoring"], 130)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 3839)

    def test_finds_bolt_of_mageweave_bracket(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["tailoring"], 180)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 3865)

    def test_finds_bolt_of_runecloth_bracket(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["tailoring"], 255)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 18401)

    def test_returns_none_for_a_profession_with_no_entry(self):
        # Inscription has no verified recipe in craft.RECIPES (Enchanting
        # had none until #2411), and an unverified id is never guessed in.
        self.assertIsNone(craft.recipe_for(goals.SKILL_IDS["inscription"], 1))

    def test_finds_the_bracket_a_skill_value_falls_in(self):
        # 2963, NOT 3910. Spell 3910 is named "Tailoring" in the
        # worldserver's own Spell.dbc - the Expert rank profession spell,
        # no reagents, creates nothing - so this bracket named a non-recipe
        # for its whole life and DriveCraft dropped every errand built from
        # it (tracker-fedba3eb). 2963 is the real Bolt of Linen Cloth, confirmed
        # by six live casts once the id was corrected.
        recipe = craft.recipe_for(goals.SKILL_IDS["tailoring"], 1)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 2963)

    def test_no_tailoring_bracket_names_a_profession_rank_spell(self):
        # The exact shape of tracker-fedba3eb: 3908/3909/3910/3911/12180/26790 are
        # the Apprentice/Journeyman/Expert/Artisan/Master/Grand Master
        # Tailoring RANK spells, not recipes. One of them sat in this table
        # labelled "Bolt of Linen Cloth" because nothing asserted the
        # difference, and a rank spell creates no item, so the bracket could
        # never have worked for anyone.
        rank_spells = {3908, 3909, 3910, 3911, 12180, 26790}
        for recipe in craft.RECIPES[goals.SKILL_IDS["tailoring"]]:
            self.assertNotIn(recipe.spell_id, rank_spells)

    def test_bracket_boundaries_are_inclusive(self):
        self.assertIsNotNone(craft.recipe_for(goals.SKILL_IDS["tailoring"], 60))
        self.assertIsNone(craft.recipe_for(goals.SKILL_IDS["tailoring"], 0))

    def test_blacksmithing_finds_the_bracket_a_skill_value_falls_in(self):
        # Grug's real starting bracket - Rough Sharpening Stone, 1-29.
        recipe = craft.recipe_for(goals.SKILL_IDS["blacksmithing"], 1)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 2660)

    def test_blacksmithing_returns_none_in_an_anvil_gated_gap(self):
        # With no tool walk (TOOL_WALKS empty), 100-124 and the other Anvil
        # bands must stay None rather than fall back to a stone recipe past
        # its own grey, which would grant no skill-up (#1590 keeps this).
        with mock.patch.object(craft, "TOOL_WALKS", frozenset()):
            self.assertNotIn(craft.BLACKSMITH_HAMMER, craft.TOOL_WALKS)
            for value in (100, 124, 150, 199, 210, 249, 260, 300):
                with self.subTest(value=value):
                    self.assertIsNone(
                        craft.recipe_for(goals.SKILL_IDS["blacksmithing"], value)
                    )

    def test_blacksmithing_anvil_bands_are_the_worn_hammer_recipes(self):
        # 100-124 and the other Anvil bands are real skill range with real
        # recipes (Runed Copper Belt, Silver Rod, Rough Bronze Leggings), all
        # needing an Anvil and a Blacksmith Hammer. DriveCraft walks a smith
        # to the Anvil and fetches the hammer (#1590), so these hand out the
        # worn recipe. With no tool walk they answer None rather than falling
        # back to a stone past its own grey, which would grant no skill-up.
        blacksmithing = goals.SKILL_IDS["blacksmithing"]
        for value in (100, 124, 150, 199, 210, 249, 260, 300):
            with self.subTest(value=value):
                recipe = craft.recipe_for(blacksmithing, value)
                self.assertEqual(recipe.tool, craft.BLACKSMITH_HAMMER)
                with mock.patch.object(craft, "TOOL_WALKS", frozenset()):
                    self.assertIsNone(craft.recipe_for(blacksmithing, value))

    def test_the_grinding_stones_carry_the_smith_to_their_own_grey(self):
        """Coarse Grinding Stone's grey is 100 and Heavy Grinding Stone's 150,
        so they cover 91-99 and 141-149, which were empty while the guide's
        anvil hand-offs at 90 and 140 had nothing behind them."""
        blacksmithing = goals.SKILL_IDS["blacksmithing"]
        for value in range(75, 100):
            with self.subTest(value=value):
                self.assertEqual(craft.recipe_for(blacksmithing, value).spell_id, 3326)
        for value in range(125, 150):
            with self.subTest(value=value):
                self.assertEqual(craft.recipe_for(blacksmithing, value).spell_id, 3337)

    def test_blacksmithing_finds_the_top_bracket(self):
        # Dense Sharpening Stone, 250-259 - the highest verified entry. It
        # ends at 259 and not 260 because 260 is its own grey value, where
        # the core rolls no skill-up at all.
        recipe = craft.recipe_for(goals.SKILL_IDS["blacksmithing"], 259)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 16641)

    def test_blacksmithing_stops_at_dense_sharpening_stones_grey(self):
        """260 IS THE GREY VALUE, not a bracket the table gave up on. Casting
        there produces the item and never the point - see craft.py's COLOUR
        BANDS block for the other nine edges that had the same fault. The
        smith moves on to the worn Mithril Spurs there instead."""
        recipe = craft.recipe_for(goals.SKILL_IDS["blacksmithing"], 260)
        self.assertNotEqual(recipe.spell_id, 16641)  # Dense Sharpening Stone
        self.assertEqual(recipe.spell_id, 9964)  # Mithril Spurs

    def test_blacksmithing_returns_none_past_the_last_verified_bracket(self):
        self.assertIsNone(craft.recipe_for(goals.SKILL_IDS["blacksmithing"], 301))

    def test_blacksmithing_never_aims_below_a_recipes_learn_floor(self):
        """THE 65-74 WALL THAT STOPPED GRUG. Coarse Sharpening Stone's
        MinSkillLineRank on this realm is 75, but the guide's route hands it
        the 65-75 band and the table copied that - so at 65 Grug was handed a
        spell he cannot hold and DriveCraft dropped it as a planner bug. Rough
        Grinding Stone (grey 85) covers the window instead."""
        blacksmithing = goals.SKILL_IDS["blacksmithing"]
        for value in range(65, 75):
            with self.subTest(skill_value=value):
                recipe = craft.recipe_for(blacksmithing, value)
                self.assertIsNotNone(recipe)
                self.assertEqual(recipe.spell_id, 3320)
        self.assertEqual(craft.recipe_for(blacksmithing, 75).spell_id, 3326)

    def test_coarse_sharpening_stone_is_gone_entirely(self):
        """Its honest bracket would be 75-79 (floor 75, grey 80), a window
        Coarse Grinding Stone already owns with a grey of 100. Pinned so it
        cannot come back from a guide reading."""
        for recipe in craft.RECIPES[goals.SKILL_IDS["blacksmithing"]]:
            self.assertNotEqual(recipe.spell_id, 2665)

    def test_leatherworking_picks_light_leather_at_skill_1(self):
        # 3x Ruined Leather Scraps -> 1x Light Leather, spell 2881, no
        # purchased reagent - the recycle recipe every leatherworker knows.
        recipe = craft.recipe_for(goals.SKILL_IDS["leatherworking"], 1)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 2881)

    def test_leatherworking_picks_light_armor_kit_mid_bracket(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["leatherworking"], 30)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 2152)

    def test_leatherworking_picks_heavy_leather_at_150(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["leatherworking"], 150)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 20649)

    def test_leatherworking_1_to_300_is_covered_with_no_gap_at_all(self):
        """THE LAST GAP IS CLOSED. 46-55 was the only hole left in this
        profession and it was held open by a misreading rather than a missing
        fact - see craft.py's comment beside the bracket. Every point of
        1-300 now answers."""
        for skill_value in range(1, 301):
            with self.subTest(skill_value=skill_value):
                self.assertIsNotNone(
                    craft.recipe_for(goals.SKILL_IDS["leatherworking"], skill_value)
                )

    def test_the_handstitched_leather_cloak_bracket_is_filled(self):
        """9058 was refused because no `trainer_spell` row teaches it and no
        pattern item names it. Both true; neither is evidence. Its
        SkillLineAbility row is AcquireMethod 1 / ClassMask 0 - auto-learned
        by every class - and an auto-learned ability has no trainer row BY
        DEFINITION, exactly as Smelt Copper and Linen Bandage already do in
        this same table."""
        leatherworking = goals.SKILL_IDS["leatherworking"]
        for value in range(46, 56):
            with self.subTest(skill_value=value):
                self.assertEqual(craft.recipe_for(leatherworking, value).spell_id, 9058)
        # and it hands off to Embossed Leather Gloves, which is ORANGE from 56
        self.assertEqual(craft.recipe_for(leatherworking, 56).spell_id, 3756)

    def test_leatherworking_picks_embossed_leather_gloves(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["leatherworking"], 100)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 3756)

    def test_leatherworking_picks_fine_leather_belt(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["leatherworking"], 125)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 3763)

    def test_leatherworking_picks_dark_leather_boots(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["leatherworking"], 126)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 2167)

    def test_leatherworking_picks_dark_leather_pants(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["leatherworking"], 149)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 7135)

    def test_leatherworking_picks_cured_heavy_hide(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["leatherworking"], 156)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 3818)

    def test_leatherworking_picks_heavy_armor_kit(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["leatherworking"], 180)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 3780)

    def test_leatherworking_picks_barbaric_shoulders(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["leatherworking"], 181)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 7151)

    def test_leatherworking_picks_guardian_gloves(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["leatherworking"], 200)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 7156)

    def test_leatherworking_picks_thick_armor_kit(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["leatherworking"], 205)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 10487)

    def test_leatherworking_picks_nightscape_headband(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["leatherworking"], 235)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 10507)

    def test_leatherworking_picks_nightscape_pants(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["leatherworking"], 250)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 10548)

    def test_leatherworking_picks_nightscape_boots(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["leatherworking"], 260)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 10558)

    def test_leatherworking_picks_wicked_leather_bracers(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["leatherworking"], 290)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 19052)

    def test_leatherworking_picks_runic_leather_headband_at_the_top(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["leatherworking"], 300)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 19082)


class LeatherworkingAndAlchemyLadderTests(unittest.TestCase):
    """The route is wow-professions.com's classic guides; the edges are the
    realm's (Spell.dbc, SkillLineAbility.dbc and trainer_spell, 2026-10-05)."""

    LEATHER = (
        (1, 19, 2881),
        (20, 45, 2152),
        (46, 55, 9058),
        (56, 100, 3756),
        (101, 125, 3763),
        (126, 137, 2167),
        (138, 149, 7135),
        (150, 155, 20649),
        (156, 165, 3818),
        (166, 180, 3780),
        (181, 190, 7151),
        (191, 200, 7156),
        (201, 205, 10487),
        (206, 235, 10507),
        (236, 250, 10548),
        (251, 264, 10558),
        (265, 290, 19052),
        (291, 300, 19082),
    )
    ALCHEMY = (
        (1, 79, 2330),
        (80, 109, 2337),
        (110, 139, 3447),
        (140, 154, 3173),
        (155, 174, 7181),
        (175, 184, 3450),
        (185, 209, 11449),
        (210, 214, 11450),
        (215, 229, 11457),
        (230, 239, 11460),
        (240, 264, 11467),
        (265, 274, 17553),
        (275, 300, 17556),
    )
    # trainer_spell.ReqSkillRank, read 2026-10-05. A recipe with no row is
    # auto-learned (guildjobs.AUTO_LEARNED) or taught by a pattern only.
    TAUGHT = {
        3756: 55,
        3763: 80,
        2167: 100,
        7135: 115,
        20649: 150,
        3818: 150,
        3780: 150,
        7151: 175,
        7156: 190,
        10487: 200,
        10507: 205,
        10548: 230,
        10558: 235,
        19052: 265,
        19082: 290,
        2337: 55,
        3447: 110,
        3173: 120,
        7181: 155,
        3450: 175,
        11449: 185,
        11450: 195,
        11457: 215,
        11460: 230,
        11467: 240,
        17553: 260,
        17556: 275,
    }

    def test_leatherworking_climbs_without_a_break_from_1_to_300(self):
        skill = goals.SKILL_IDS["leatherworking"]
        missing = [v for v in range(1, 301) if craft.recipe_for(skill, v) is None]
        self.assertEqual(missing, [])

    def test_alchemy_climbs_without_a_break_from_1_to_300(self):
        skill = goals.SKILL_IDS["alchemy"]
        missing = [v for v in range(1, 301) if craft.recipe_for(skill, v) is None]
        self.assertEqual(missing, [])

    def test_each_band_hands_to_the_rung_the_route_names(self):
        for trade, route in (
            ("leatherworking", self.LEATHER),
            ("alchemy", self.ALCHEMY),
        ):
            skill = goals.SKILL_IDS[trade]
            for low, high, spell in route:
                for value in range(low, high + 1):
                    with self.subTest(trade=trade, value=value):
                        self.assertEqual(craft.recipe_for(skill, value).spell_id, spell)

    def test_no_rung_starts_below_the_rank_a_trainer_teaches_it(self):
        """MEASURED_BANDS' MinSkillLineRank reads 1 for nearly every rung, so
        only trainer_spell.ReqSkillRank catches a bracket aimed too low."""
        for trade in ("leatherworking", "alchemy"):
            for recipe in craft.RECIPES[goals.SKILL_IDS[trade]]:
                if recipe.spell_id in self.TAUGHT:
                    with self.subTest(recipe=recipe.name):
                        self.assertGreaterEqual(
                            recipe.min_skill, self.TAUGHT[recipe.spell_id]
                        )

    def test_every_rung_is_auto_learned_or_trainer_taught(self):
        import guildjobs

        for trade in ("leatherworking", "alchemy"):
            for recipe in craft.RECIPES[goals.SKILL_IDS[trade]]:
                with self.subTest(recipe=recipe.name):
                    self.assertTrue(
                        recipe.spell_id in guildjobs.AUTO_LEARNED
                        or recipe.spell_id in self.TAUGHT
                    )

    def test_the_pattern_taught_wicked_leather_gauntlets_is_not_a_rung(self):
        """19049 has no trainer_spell row; only Pattern 15725 teaches it, and
        nothing on the ladder learns from a pattern. Wicked Leather Bracers
        (19052, rank 265) is the guide's own sibling with the same reagents."""
        spells = {r.spell_id for r in craft.RECIPES[goals.SKILL_IDS["leatherworking"]]}
        self.assertNotIn(19049, spells)
        self.assertIn(19052, spells)

    def test_the_fallback_keeps_the_gauntlets_reagents(self):
        import craft_supply

        self.assertEqual(
            craft_supply.REAGENTS[19052],
            (
                (2325, "Black Dye", 1000, 1),
                (14341, "Rune Thread", 5000, 1),
            ),
        )
        self.assertEqual(
            [(r.entry, r.per_cast) for r in craft_rhythm.GATHERED[19052]],
            [(8170, 8)],
        )
        self.assertNotIn(19049, craft_supply.REAGENTS)
        self.assertNotIn(19049, craft_rhythm.GATHERED)

    def test_no_rung_needs_a_focus_and_none_is_crew_supplied(self):
        for trade in ("leatherworking", "alchemy"):
            for recipe in craft.RECIPES[goals.SKILL_IDS[trade]]:
                with self.subTest(recipe=recipe.name):
                    self.assertEqual(recipe.focus, 0)
                    self.assertNotIn(recipe.spell_id, craft.CREW_SUPPLIED)

    def test_every_vendor_reagent_of_a_rung_is_bought(self):
        """Thread, dye, salt and vials are vendor-bought by craft_supply; a
        rung whose bought half were missing would be refused every poll."""
        import craft_supply

        bought = {
            3756: 2320,
            2167: 2321,
            3818: 4289,
            7151: 2321,
            7156: 4291,
            10558: 8343,
            19082: 14341,
            3447: 3372,
            3173: 3371,
            11457: 8925,
        }
        for spell, entry in bought.items():
            have = {e for e, _n, _p, _q in craft_supply.REAGENTS.get(spell, ())}
            if spell in craft_supply.REAGENT:
                have.add(craft_supply.REAGENT[spell][0])
            with self.subTest(spell=spell):
                self.assertIn(entry, have)


class EngineeringRecipeForTests(unittest.TestCase):
    """Engineering (tracker-46b60185's follow-up) is the first skill with more than
    one bracket, so it is what actually exercises `recipe_for` picking among
    several entries rather than the trivial single-entry case Tailoring
    covers above."""

    def test_thorium_widget_starts_at_its_trainer_rank(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["engineering"], 260)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 19791)

    def test_first_bracket_covers_skill_one(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["engineering"], 1)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 3918)  # Rough Blasting Powder

    def test_a_middle_bracket_answers_its_own_value(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["engineering"], 200)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 12589)  # Mithril Tube

    def test_last_bracket_covers_skill_three_hundred(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["engineering"], 300)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 19795)  # Thorium Tube

    def test_bronze_tube_now_fills_the_106_124_bracket(self):
        # tracker-9b6ef3c7: Weak Flux is a real, verified vendor purchase (see
        # craft_supply.REAGENT), so Bronze Tube (spell 3938) now fills the
        # bracket that used to answer None here.
        recipe = craft.recipe_for(goals.SKILL_IDS["engineering"], 115)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 3938)

    def test_standard_scope_is_still_deliberately_deferred(self):
        # Standard Scope's own reagent, Moss Agate, was checked against
        # acore_world.npc_vendor directly and found NOT vendor-sold (a mined
        # gem, not a general good) - so unlike Bronze Tube it stays out of
        # RECIPES, and skill 125 still answers with Heavy Blasting Powder's
        # own bracket rather than a Standard Scope entry that could never
        # complete. See craft.py's module-level comment.
        recipe = craft.recipe_for(goals.SKILL_IDS["engineering"], 125)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 3945)  # Heavy Blasting Powder

    def test_bronze_framework_fills_the_145_174_bracket(self):
        # The 145-174 hole #774 named is closed: Bronze Framework
        # (spell 3953, taught at 145, grey 195, needs no focus) eats
        # Bronze Bars from Smelt Bronze (2659) in Mining.
        recipe = craft.recipe_for(goals.SKILL_IDS["engineering"], 160)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 3953)


class ToolRecipeTests(unittest.TestCase):
    """The tool-vs-consumable distinction (tracker-46b60185's Engineering follow-up):
    a recipe that creates a permanent tool, not something to spam, is marked
    `repeatable=False` and MUST use a single-skill-point bracket - that
    narrow bracket, not an inventory check this module cannot make, is what
    stops DriveCraft from recasting it once the skill-up lands."""

    def test_every_non_repeatable_recipe_has_a_single_point_bracket(self):
        for recipes in craft.RECIPES.values():
            for recipe in recipes:
                if not recipe.repeatable:
                    self.assertEqual(
                        recipe.min_skill,
                        recipe.max_skill,
                        f"{recipe.name} is marked repeatable=False but spans "
                        f"more than one skill point - it would be recast "
                        f"like a consumable",
                    )

    def test_arclight_spanner_is_marked_not_repeatable(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["engineering"], 51)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 7430)
        self.assertFalse(recipe.repeatable)

    def test_gyromatic_micro_adjustor_is_marked_not_repeatable(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["engineering"], 195)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 12590)
        self.assertFalse(recipe.repeatable)

    def test_ordinary_consumable_recipes_default_to_repeatable(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["tailoring"], 1)
        self.assertTrue(recipe.repeatable)


class AlchemyRecipeForTests(unittest.TestCase):
    """One assertion per bracket - the full skill 1-300 Alchemy progression,
    verified against real spell/reagent data (see craft.RECIPES's own
    comment). Boundaries checked explicitly since the brackets abut without
    overlapping (RecipeTableDisciplineTests.test_brackets_do_not_overlap
    already holds the general shape; this pins the actual numbers)."""

    def test_minor_healing_potion_covers_1_to_79(self):
        """1-79, NOT the 1-59 an earlier pass wrote. Lesser Healing Potion's
        MinSkillLineRank on this realm is 80, so 60-79 used to name a recipe
        Ugga cannot hold - a twenty-point wall twenty-six points above where
        she stands. 2330's own grey is 95, so 79 is still conservative."""
        alchemy = goals.SKILL_IDS["alchemy"]
        for value in (1, 59, 60, 79):
            with self.subTest(skill_value=value):
                self.assertEqual(craft.recipe_for(alchemy, value).spell_id, 2330)

    def test_lesser_healing_potion_covers_80_to_109(self):
        # THE POTION-AS-REAGENT BRACKET: this recipe's own reagent is the
        # previous recipe's output (1x Minor Healing Potion), not a raw herb.
        # 80 is its MinSkillLineRank, read from the realm's own DBC.
        alchemy = goals.SKILL_IDS["alchemy"]
        self.assertEqual(craft.recipe_for(alchemy, 80).spell_id, 2337)
        self.assertEqual(craft.recipe_for(alchemy, 109).spell_id, 2337)

    def test_healing_potion_covers_110_to_139(self):
        alchemy = goals.SKILL_IDS["alchemy"]
        self.assertEqual(craft.recipe_for(alchemy, 110).spell_id, 3447)
        self.assertEqual(craft.recipe_for(alchemy, 139).spell_id, 3447)

    def test_lesser_mana_potion_covers_140_to_154(self):
        alchemy = goals.SKILL_IDS["alchemy"]
        self.assertEqual(craft.recipe_for(alchemy, 140).spell_id, 3173)
        self.assertEqual(craft.recipe_for(alchemy, 154).spell_id, 3173)

    def test_greater_healing_potion_covers_155_to_174(self):
        """WAS 155-184. The last ten points went to Elixir of Fortitude, which
        is ORANGE across all of them (yellow 195) where this is YELLOW from
        175 - so the raid consumable is better on skill AND on output. See
        craft.py's RAID CONSUMABLES block."""
        alchemy = goals.SKILL_IDS["alchemy"]
        self.assertEqual(craft.recipe_for(alchemy, 155).spell_id, 7181)
        self.assertEqual(craft.recipe_for(alchemy, 174).spell_id, 7181)

    def test_elixir_of_fortitude_covers_175_to_184(self):
        """The first raid consumable this family will ever reach, and the only
        one on this realm a TRAINER teaches below Alchemy 200."""
        alchemy = goals.SKILL_IDS["alchemy"]
        self.assertEqual(craft.recipe_for(alchemy, 175).spell_id, 3450)
        self.assertEqual(craft.recipe_for(alchemy, 184).spell_id, 3450)

    def test_elixir_of_agility_covers_185_to_209(self):
        alchemy = goals.SKILL_IDS["alchemy"]
        self.assertEqual(craft.recipe_for(alchemy, 185).spell_id, 11449)
        self.assertEqual(craft.recipe_for(alchemy, 209).spell_id, 11449)

    def test_elixir_of_greater_defense_covers_210_to_214(self):
        alchemy = goals.SKILL_IDS["alchemy"]
        self.assertEqual(craft.recipe_for(alchemy, 210).spell_id, 11450)
        self.assertEqual(craft.recipe_for(alchemy, 214).spell_id, 11450)

    def test_superior_healing_potion_covers_215_to_229(self):
        alchemy = goals.SKILL_IDS["alchemy"]
        self.assertEqual(craft.recipe_for(alchemy, 215).spell_id, 11457)
        self.assertEqual(craft.recipe_for(alchemy, 229).spell_id, 11457)

    def test_elixir_of_detect_undead_covers_230_to_239(self):
        """WAS 230-264. Elixir of Greater Agility took the last twenty-five,
        being orange across all of them (yellow 255) where this goes yellow at
        245 - and it makes something a melee raider drinks rather than an
        elixir that detects undead."""
        alchemy = goals.SKILL_IDS["alchemy"]
        self.assertEqual(craft.recipe_for(alchemy, 230).spell_id, 11460)
        self.assertEqual(craft.recipe_for(alchemy, 239).spell_id, 11460)

    def test_elixir_of_greater_agility_covers_240_to_264(self):
        alchemy = goals.SKILL_IDS["alchemy"]
        self.assertEqual(craft.recipe_for(alchemy, 240).spell_id, 11467)
        self.assertEqual(craft.recipe_for(alchemy, 264).spell_id, 11467)

    def test_superior_mana_potion_covers_265_to_274(self):
        """WAS 265-284. Major Healing Potion reaches down to 275, which is the
        rank this realm's own trainer_spell states for it - the top bracket was
        already a raid consumable and was simply starting ten points late."""
        alchemy = goals.SKILL_IDS["alchemy"]
        self.assertEqual(craft.recipe_for(alchemy, 265).spell_id, 17553)
        self.assertEqual(craft.recipe_for(alchemy, 274).spell_id, 17553)

    def test_major_healing_potion_covers_275_to_300(self):
        alchemy = goals.SKILL_IDS["alchemy"]
        self.assertEqual(craft.recipe_for(alchemy, 275).spell_id, 17556)
        self.assertEqual(craft.recipe_for(alchemy, 300).spell_id, 17556)

    def test_nothing_above_300(self):
        self.assertIsNone(craft.recipe_for(goals.SKILL_IDS["alchemy"], 301))


class CraftErrandTests(unittest.TestCase):
    def test_zero_for_a_character_with_no_crafting_trade(self):
        # Tailoring at 0 means "not learned yet" (professions.py's trainer
        # errand owns that), and inscription has no craft.RECIPES entry
        # (Enchanting has one since #2411) - so this must fall all the way
        # through to 0, never a guessed spell id. No secondary (First
        # Aid/Cooking) keys are given, so the fallback finds nothing learned.
        self.assertEqual(
            craft.craft_errand(
                "Og",
                {"tailoring": 0, "inscription": 1},
                primaries=("tailoring", "inscription"),
            ),
            0,
        )

    def test_zero_for_a_trade_not_yet_learned(self):
        # Og is assigned tailoring but a skill value of 0 means the trainer
        # errand has not landed yet - craft.py must never invent a recipe for
        # a trade nobody has learned. professions.assigned("Og") includes
        # "tailoring" per the family's real assignment table.
        self.assertEqual(craft.craft_errand("Og", {"tailoring": 0}), 0)

    def test_finds_the_recipe_for_a_learned_crafting_trade(self):
        # Og: tailoring + enchanting. tailoring has a verified recipe;
        # enchanting does not (it is also a non-CREATE_ITEM output, flagged as
        # deferred in the design doc), so the learned tailoring value must be
        # what answers this.
        spell_id = craft.craft_errand("Og", {"tailoring": 1, "enchanting": 1})
        self.assertEqual(spell_id, 2963)

    def test_finds_the_alchemy_recipe_for_uggas_learned_trade(self):
        # Ugga: herbalism + alchemy (professions.ROSTER) - herbalism is a
        # GATHERING trade with no craft.RECIPES entry (it climbs on its own
        # per the module docstring), so the learned alchemy value must be
        # what answers this.
        spell_id = craft.craft_errand("Ugga", {"herbalism": 132, "alchemy": 80})
        self.assertEqual(spell_id, 2337)  # Lesser Healing Potion's bracket
        # and at 60 - where this test used to sit - she stays on the recipe
        # she can actually hold, because 2337's learn floor is 80.
        self.assertEqual(
            craft.craft_errand("Ugga", {"herbalism": 132, "alchemy": 60}), 2330
        )

    def test_finds_the_leatherworking_recipe_for_bork(self):
        # Bork: skinning + leatherworking (professions.ROSTER). Skinning is a
        # GATHERING trade with no craft.RECIPES entry, so the leatherworking
        # value is what must answer this.
        spell_id = craft.craft_errand("Bork", {"skinning": 40, "leatherworking": 1})
        self.assertEqual(spell_id, 2881)

    def test_never_answers_for_a_trade_this_character_does_not_hold(self):
        # Grug is assigned mining + blacksmithing (a GATHERING trade and a
        # CRAFTING one that now has verified recipe entries). Even if
        # `skills` claimed a tailoring value (bad data from a stale row,
        # say), craft_errand must not answer with a tailoring recipe for a
        # character professions.py never assigned it - the same permission
        # discipline professions.py itself holds for `wanted`.
        spell_id = craft.craft_errand("Grug", {"mining": 8, "tailoring": 50})
        self.assertEqual(spell_id, 0)

    def test_finds_grogs_engineering_recipe(self):
        # Grog: mining + engineering (professions.ROSTER). mining is a
        # GATHERING trade with no craft.RECIPES entry; engineering now has a
        # full bracket table, so his engineering value must be what answers
        # this.
        spell_id = craft.craft_errand("Grog", {"mining": 40, "engineering": 1})
        self.assertEqual(spell_id, 3918)  # Rough Blasting Powder

    def test_finds_the_recipe_for_grugs_blacksmithing(self):
        # Grug: mining + blacksmithing. mining is a GATHERING trade with no
        # RECIPES entry (it climbs on its own, per the module docstring);
        # blacksmithing now has Rough Sharpening Stone at 1-29.
        spell_id = craft.craft_errand("Grug", {"mining": 8, "blacksmithing": 1})
        self.assertEqual(spell_id, 2660)


class FirstAidAndCookingTests(unittest.TestCase):
    """tracker-5145ad67's Cooking/First Aid slice - the two SECONDARY skills every
    family character already holds, verified independently of the
    per-character CRAFTING assignment `professions.assigned` gates."""

    def test_finds_linen_bandage_bracket(self):
        recipe = craft.recipe_for(goals.SKILL_IDS["first aid"], 1)
        self.assertIsNotNone(recipe)
        self.assertEqual(recipe.spell_id, 3275)

    def test_linen_bandage_runs_to_its_real_grey_value(self):
        """59, not 39 (tracker-383add19).

        `SkillLineAbility.dbc` from the running worldserver gives 3275 a grey
        (TrivialSkillLineRankHigh) of 60, so 59 is the last value it can still
        grant a point at. The old 39 was not a measurement of 3275 at all - it
        was where Heavy Linen Bandage used to take over, and that recipe is a
        trainer purchase this family cannot reach.
        """
        first_aid = goals.SKILL_IDS["first aid"]
        for value in (1, 39, 40, 59):
            with self.subTest(value=value):
                recipe = craft.recipe_for(first_aid, value)
                self.assertIsNotNone(recipe)
                self.assertEqual(recipe.spell_id, 3275)

    def test_first_aid_climbs_without_a_break_from_1_to_300(self):
        """The bandage ladder (operator, 2026-10-05): one rung for every value,
        the route wow-professions.com gives, each band the realm's own."""
        first_aid = goals.SKILL_IDS["first aid"]
        want = (
            (1, 59, 3275),
            (60, 79, 3276),
            (80, 114, 3277),
            (115, 149, 3278),
            (150, 179, 7928),
            (180, 209, 7929),
            (210, 239, 10840),
            (240, 259, 10841),
            (260, 289, 18629),
            (290, 300, 18630),
        )
        for low, high, spell in want:
            for value in range(low, high + 1):
                with self.subTest(value=value):
                    recipe = craft.recipe_for(first_aid, value)
                    self.assertIsNotNone(recipe)
                    self.assertEqual(recipe.spell_id, spell)

    def test_every_bandage_rung_is_cloth_alone_and_gathered(self):
        """A crew member is aimed at a rung only when craft_rhythm.GATHERED can
        judge it (guildjobs._open_recipe), and cloth is a kill drop."""
        for recipe in craft.RECIPES[goals.SKILL_IDS["first aid"]]:
            with self.subTest(recipe=recipe.name):
                reagents = craft_rhythm.GATHERED[recipe.spell_id]
                self.assertEqual(len(reagents), 1)
                self.assertEqual(recipe.focus, 0)

    def test_the_family_is_never_handed_a_trainer_bandage(self):
        """3276 and up are trainer purchases for every class the family plays,
        and no First Aid trainer is reachable for it (tracker-d649d28d), so
        craft_errand stays silent past Linen Bandage's grey, exactly as before
        the ladder was filled."""
        for value in (60, 74, 75, 150, 300):
            with self.subTest(value=value):
                self.assertEqual(
                    craft.craft_errand("Grug", {"first aid": value}, primaries=()),
                    0,
                )
        self.assertEqual(
            craft.craft_errand("Grug", {"first aid": 59}, primaries=()), 3275
        )

    def test_cooking_has_a_campfire_supported_ladder(self):
        recipes = craft.RECIPES[goals.SKILL_IDS["cooking"]]
        self.assertTrue(recipes)
        self.assertEqual(craft.recipe_for(185, 1).spell_id, 2538)
        self.assertEqual(craft.recipe_for(185, 50).spell_id, 2540)
        self.assertEqual(craft.recipe_for(185, 75).spell_id, 8607)
        self.assertEqual(craft.recipe_for(185, 120).spell_id, 2545)
        self.assertEqual(craft.recipe_for(185, 165).spell_id, 3397)
        self.assertEqual(craft.recipe_for(185, 190).spell_id, 15855)
        self.assertEqual(craft.recipe_for(185, 250).spell_id, 18243)
        self.assertEqual(craft.recipe_for(185, 285).spell_id, 24801)
        self.assertTrue(all(recipe.focus == 4 for recipe in recipes))

    def test_craft_errand_finds_first_aid_for_a_character_assigned_no_primary_with_recipe(
        self,
    ):
        # Grug: assigned mining + blacksmithing (professions.ROSTER), neither
        # of which has a craft.RECIPES entry, so the primary loop finds
        # nothing - but every character, Grug included, already holds First
        # Aid, so the secondary fallthrough must answer with it.
        spell_id = craft.craft_errand("Grug", {"mining": 8, "first aid": 1})
        self.assertEqual(spell_id, 3275)

    def test_craft_errand_prefers_a_live_primary_recipe_over_a_secondary_one(self):
        # Og: assigned tailoring, which DOES have a verified recipe - that
        # must win over First Aid even though Og also holds First Aid, same
        # "one craft_spell at a time" contract craft_errand always had.
        spell_id = craft.craft_errand(
            "Og", {"tailoring": 1, "first aid": 1, "cooking": 1}
        )
        self.assertEqual(spell_id, 2963)

    def test_craft_errand_zero_for_first_aid_not_yet_learned(self):
        # A value of 0 means the trainer errand has not landed yet, the same
        # rule craft_errand already holds for a primary trade - never invent
        # a recipe for a skill nobody has actually trained.
        spell_id = craft.craft_errand("Grug", {"mining": 8, "first aid": 0})
        self.assertEqual(spell_id, 0)

    def test_craft_errand_is_silent_once_first_aid_is_past_its_grey(self):
        """There is nothing to fall through TO, and that is the honest answer.

        This test used to assert a fall-through to Charred Wolf Meat (2538).
        That recipe needed a Cooking Fire the system cannot light, so the
        fall-through delivered a permanently refused cast dressed as progress.
        0 means "no standing craft errand" - the schema's own sentinel - and a
        caller that wants to know WHY asks
        `professions.SECONDARY_BLOCKED['cooking']`.
        """
        spell_id = craft.craft_errand(
            "Grug", {"mining": 8, "first aid": 60, "cooking": 1}
        )
        self.assertEqual(spell_id, 0)

    def test_cooking_never_shadows_first_aid_in_the_secondary_fallthrough(self):
        """The ordering defect the Cooking entry was hiding (tracker-383add19).

        `craft_errand` walks `sorted(professions.SECONDARY)`, and "cooking"
        sorts before "first aid". So for as long as Cooking carried a bracket
        at value 1, every character reaching the secondary fall-through got
        the focus-gated Cooking recipe and First Aid was never consulted at
        all - the castable recipe was shadowed by the inert one.
        """
        self.assertLess(
            sorted(professions.SECONDARY).index("cooking"),
            sorted(professions.SECONDARY).index("first aid"),
            "if this ever stops being true the shadowing below changes shape",
        )
        spell_id = craft.craft_errand(
            "Grug", {"mining": 8, "first aid": 1, "cooking": 1}
        )
        self.assertEqual(spell_id, 3275)


class RecipeTableDisciplineTests(unittest.TestCase):
    """The module's own stated rule: one verified entry beats five guessed
    ones. This suite is what keeps a future edit honest about that."""

    def test_every_recipe_has_a_positive_spell_id(self):
        for recipes in craft.RECIPES.values():
            for recipe in recipes:
                self.assertGreater(recipe.spell_id, 0)

    def test_every_recipe_key_is_a_real_profession_skill(self):
        # CRAFTING (a primary, slot-costing trade) and SECONDARY (First Aid /
        # Cooking / Fishing, free and held by everyone) are the two kinds of
        # skill `craft_errand` answers for, and GATHERING joined them as a
        # RECIPES key in tracker-29f4693e - not as a third thing `craft_errand`
        # considers (it still does not; see `test_craft_errand_never_answers_
        # with_a_smelt` below) but because this table is keyed by SKILL ID
        # rather than by trade class, and Mining's smelt brackets are real
        # castable recipes on a gathering skill. A key outside all three is a
        # typo, not a new profession.
        real_ids = {
            goals.SKILL_IDS[name]
            for name in (
                professions.CRAFTING | professions.SECONDARY | professions.GATHERING
            )
            if name in goals.SKILL_IDS
        }
        for skill_id in craft.RECIPES:
            self.assertIn(skill_id, real_ids)

    def test_the_only_gathering_key_is_the_one_with_a_walk_behind_it(self):
        """Widening the key rule above must not become a general permission.

        Herbalism and Skinning have no craftable recipe of their own and no
        focus object anybody walks to, so a bracket appearing under either
        would be the key rule being read as "any profession may have recipes"
        rather than as the one deliberate addition it is."""
        gathering_keys = {
            skill_id
            for skill_id in craft.RECIPES
            if skill_id
            in {
                goals.SKILL_IDS[n]
                for n in professions.GATHERING
                if n in goals.SKILL_IDS
            }
        }
        self.assertEqual(gathering_keys, {goals.SKILL_IDS["mining"]})

    def test_brackets_do_not_overlap_within_one_skill(self):
        for recipes in craft.RECIPES.values():
            ordered = sorted(recipes, key=lambda r: r.min_skill)
            for a, b in zip(ordered, ordered[1:]):
                self.assertLess(a.max_skill, b.min_skill)


class MeasuredCraftBands(unittest.TestCase):
    def test_recipe_brackets_stay_inside_measured_skill_bands(self):
        recipes = {
            recipe.spell_id: recipe
            for skill_recipes in craft.RECIPES.values()
            for recipe in skill_recipes
        }
        self.assertEqual(set(recipes), set(MEASURED_BANDS))
        # These are routing ranges. The DBC bands overlap, so the next route
        # can end a recipe before its own grey cutoff. The five gaps below are
        # intentional places where no castable recipe covers the intervening
        # values.
        gap_starts = {
            12585: 175,
            19791: 260,
            3337: 125,
            9918: 200,
            16641: 250,
            18243: 250,
            14891: 230,
        }
        for skill_recipes in craft.RECIPES.values():
            for index, recipe in enumerate(skill_recipes):
                learn_floor, yellow, grey = MEASURED_BANDS[recipe.spell_id]
                next_min = (
                    skill_recipes[index + 1].min_skill
                    if index + 1 < len(skill_recipes)
                    else 301
                )
                previous_end = skill_recipes[index - 1].max_skill if index else 0
                expected_min = gap_starts.get(recipe.spell_id, previous_end + 1)
                with self.subTest(spell_id=recipe.spell_id):
                    self.assertEqual(recipe.min_skill, expected_min)
                    self.assertEqual(recipe.max_skill, min(grey - 1, next_min - 1, 300))
                    self.assertGreaterEqual(recipe.min_skill, learn_floor)
                    self.assertLessEqual(yellow, grey)


class TheModeConstant(unittest.TestCase):
    def test_it_matches_the_vocabulary(self):
        import jobs

        self.assertEqual(craft.MODE, "craft")
        self.assertIn(craft.MODE, jobs.MODES)
        self.assertIn(craft.MODE, jobs.IMPLEMENTED)


class NoForecastOfTheWorldserversAnswer(unittest.TestCase):
    """tracker-aea157ec. This pins an ABSENCE, deliberately, because the thing it
    forbids is the thing two agents reached for on the same afternoon.

    A `craft.readiness()` that asked whether each character knows its recipe -
    reading `character_spell` - was written, tested, and was WRONG: every row
    said nobody knew anything while Ugga was crafting Minor Healing Potions
    (2330) seven times over. mod-playerbots grants recipes at runtime and
    `Player::_SaveSpells` never persists them, so the saved tables are partial
    in exactly the direction that turns a guard into a false refusal.

    `Player::HasSpell` is what DriveCraft gates on and it reads live memory.
    Python cannot see that, so Python must not pretend to predict it. If a
    readiness answer is ever wanted here it has to consume DriveCraft's own
    recorded outcome, not forecast it.
    """

    def test_craft_exposes_no_readiness_predicate(self):
        self.assertFalse(
            hasattr(craft, "readiness"),
            "craft.readiness() forecasts DriveCraft's HasSpell check from "
            "saved tables that omit runtime-granted recipes - see this class's "
            "docstring and craft.py's header before re-adding it",
        )

    def test_the_module_records_why(self):
        source = source_utils.function_source(craft)
        # The header's tracked-work provenance token (the scrub turned each
        # old reference into a stable tracker-<sha256[:8]> token).
        self.assertIn("tracker-aea157ec", source)
        self.assertIn("_SaveSpells", source)


class SpellFocusTests(unittest.TestCase):
    """A recipe may need a spell focus only if something here walks to it.

    WHAT THIS CLASS USED TO ASSERT, AND WHY IT CHANGED (tracker-e977da5e ->
    tracker-29f4693e). tracker-e977da5e added `Recipe.focus` and held the WHOLE table to
    `focus == 0`, because at that moment nothing anywhere could stand a
    character next to a focus object: DriveCraft casts in place, CheckCast
    refuses a focus-gated recipe with SPELL_FAILED_REQUIRES_SPELL_FOCUS, and
    mod-overseer neither clears the errand on that refusal nor tells it from a
    cooldown - it logs a bare numeric SpellCastResult at INFO and retries every
    twenty seconds. So a focus-gated entry would have sat in the table looking
    correct and produced nothing for ever, while the log read like a transient.
    "Zero" was the right rule while the true answer was "none of them".

    tracker-29f4693e SHIPPED THE WALK FOR EXACTLY ONE OF THE THREE. `bridge._forge_once`
    stands the leader inside a spawned Forge's focus before a smelt is cast, so
    `focus = 3` is now honourable. The rule therefore becomes "zero, or a focus
    id something actually walks to" - `craft.FOCUS_AIMS` - rather than either
    "zero for ever" (which would refuse the fix) or "any non-zero is fine"
    (which would let tracker-7325b558's Anvil-gated Blacksmithing recipes in, and
    those still have no walk AND still need a Blacksmith Hammer equipped).

    THE SECOND TEST IS WHAT STOPS `FOCUS_AIMS` BECOMING A LIST OF INTENTIONS.
    A mapping that merely CLAIMS a walk exists would re-open the whole hole in
    one line, so every key is held to a `travel` helper and a `bridge` pass
    that really exist.
    """

    def test_every_declared_focus_matches_the_worldservers_own_answer(self):
        """THE GUARD THAT IS NOT VACUOUS, and the one this class used to lack.

        `assertEqual(recipe.focus, 0)` against a field that DEFAULTS to 0 is a
        comparison of the declared value with itself. This compares it with
        `Spell.dbc`'s `RequiresSpellFocus` instead, so a wrong declaration
        fails whether it was written as 0, left at its default, or typed as the
        wrong non-zero id."""
        for skill_id, recipes in craft.RECIPES.items():
            for recipe in recipes:
                with self.subTest(skill=skill_id, recipe=recipe.name):
                    self.assertIn(
                        recipe.spell_id,
                        MEASURED_FOCUS,
                        f"{recipe.name} (spell {recipe.spell_id}) is in "
                        "RECIPES with no measured RequiresSpellFocus. Pull "
                        "Spell.dbc from the worldserver pod and run "
                        "tools/spell_focus_from_dbc.py - a recipe whose focus "
                        "nobody looked up is how eleven Engineering brackets "
                        "sat refused for their whole life (tracker-dd64929d).",
                    )
                    self.assertEqual(
                        recipe.focus,
                        MEASURED_FOCUS[recipe.spell_id],
                        f"{recipe.name} (spell {recipe.spell_id}) declares "
                        f"focus={recipe.focus} and the worldserver's own "
                        f"Spell.dbc says {MEASURED_FOCUS[recipe.spell_id]}. "
                        "The declaration is what `craft.focus_for` hands the "
                        "forge pass, so a wrong one either sends nobody to a "
                        "focus they need or sends them to the wrong object.",
                    )

    def test_the_measured_table_has_no_entries_for_recipes_that_are_gone(self):
        """A projection that outlives its subject is a projection nobody is
        reading. Kept exactly in step so the assertion above cannot be
        satisfied by a stale row."""
        named = {
            recipe.spell_id for recipes in craft.RECIPES.values() for recipe in recipes
        }
        self.assertEqual(set(MEASURED_FOCUS), named)

    def test_a_focus_gated_recipe_without_a_walk_is_a_named_counted_debt(self):
        """The other half: a declaration can be HONEST and still name a focus
        nothing stands a character in, which is the eleven Engineering entries
        tracker-dd64929d is filed for. They stay in the table - removing them would
        hide the gap rather than close it - but the set is pinned exactly, so
        another cannot be added without a walk. The worn Blacksmithing rows
        left this debt when the Anvil walk went live (#1590)."""
        stranded = {
            recipe.spell_id
            for skill_id, recipes in craft.RECIPES.items()
            for recipe in recipes
            if not craft.walked(recipe) and skill_id != goals.SKILL_IDS["cooking"]
        }
        self.assertEqual(
            stranded,
            FOCUS_WITHOUT_A_WALK,
            "a recipe declaring a focus nothing walks to sits refused on every "
            "poll for ever, logged by DriveCraft as a bare SpellCastResult "
            "that reads like a cooldown. Land the aim and add the focus id to "
            "craft.FOCUS_AIMS in the same change.",
        )

    def test_the_stranded_ones_are_all_the_anvil_and_all_engineering(self):
        """Says what the debt IS, so the number above is not just a number:
        one focus object, one profession, one issue."""
        stranded = {
            recipe.spell_id: recipe.focus
            for skill_id, recipes in craft.RECIPES.items()
            for recipe in recipes
            if not craft.walked(recipe) and skill_id != goals.SKILL_IDS["cooking"]
        }
        self.assertEqual(set(stranded.values()), {1})  # Anvil, and only Anvil
        engineering = {
            r.spell_id for r in craft.RECIPES[goals.SKILL_IDS["engineering"]]
        }
        self.assertLessEqual(set(stranded), engineering)
        # No stranded row needs a tool: the worn Blacksmithing ones are walked
        # by DriveCraft now that TOOL_WALKS names the hammer (#1590).
        self.assertFalse([s for s in stranded if craft.tool_for(s)])
        self.assertIn(craft.BLACKSMITH_HAMMER, craft.TOOL_WALKS)

    def test_an_anvil_gated_recipe_is_still_refused(self):
        """tracker-7325b558's half stays fenced. Anvil is focus 1 and there is no
        anvil walk, so widening the rule above for the forge must not have
        quietly admitted every other focus object too."""
        self.assertNotIn(1, craft.FOCUS_AIMS)  # Anvil
        self.assertNotIn(2, craft.FOCUS_AIMS)  # Loom

    def test_craft_errand_never_hands_out_a_focus_nothing_walks_to(self):
        """#53's first criterion, read where it bites: the stranded rows stay
        in the table as a counted debt, but the family's errand must never be
        one of them. Before this, Grog at Engineering 31 was handed Handful of
        Copper Bolts (3922) and DriveCraft was refused for want of an Anvil on
        every poll. Swept over every value of every crafting trade, so a new
        stranded row is caught here as well as in the debt pin above."""
        for skill_name in sorted(professions.CRAFTING):
            for value in range(1, 451):
                spell = craft.craft_errand("Grog", {skill_name: value}, (skill_name,))
                focus = craft.focus_for(spell)
                walked_tool = craft.tool_for(spell) in craft.TOOL_WALKS
                with self.subTest(skill=skill_name, value=value, spell=spell):
                    self.assertTrue(
                        focus == 0
                        or focus in craft.FOCUS_AIMS
                        or focus == 4
                        or walked_tool,
                        f"craft_errand names {spell} at {skill_name} {value}, "
                        f"which needs focus {focus} and nothing walks there",
                    )

    def test_a_stranded_rung_falls_through_to_the_secondary(self):
        """Not a silent zero either: a character whose primary rung needs an
        Anvil gets the free secondary skill-up instead of standing still."""
        skills = {"mining": 40, "engineering": 31, "first aid": 1}
        self.assertEqual(craft.recipe_for(goals.SKILL_IDS["engineering"], 31).focus, 1)
        self.assertEqual(craft.craft_errand("Grog", skills), 3275)  # Linen Bandage
        self.assertEqual(
            craft.craft_errand("Grog", {"mining": 40, "engineering": 31}), 0
        )

    def test_the_forge_aim_is_not_merely_claimed(self):
        # FOCUS_AIMS says something walks to focus 3. These are the two halves
        # of that claim: the pure aim builder, and the bridge pass that writes
        # what it returns. Imported by name rather than by grepping source, so
        # a rename breaks this instead of silently passing.
        self.assertEqual(set(craft.FOCUS_AIMS), {3, craft.BLACK_FORGE_FOCUS_ID})
        self.assertEqual(craft.FOCUS_AIMS[3], "forge")
        self.assertEqual(craft.FOCUS_AIMS[craft.BLACK_FORGE_FOCUS_ID], "black-forge")
        self.assertEqual(travel.FORGE_FOCUS_ID, 3)
        self.assertTrue(callable(travel.forge_aim))
        self.assertTrue(callable(travel.within_focus))

    def test_each_smelt_is_a_mining_recipe_with_its_required_focus(self):
        """Every shipped smelt is a Mining ability with its measured focus."""
        smelt_spells = {
            2657: "Smelt Copper",
            14891: "Smelt Dark Iron",
            2658: "Smelt Silver",
            2659: "Smelt Bronze",
            3304: "Smelt Tin",
            3307: "Smelt Iron",
            3308: "Smelt Gold",
            3569: "Smelt Steel",
            10097: "Smelt Mithril",
            10098: "Smelt Truesilver",
            16153: "Smelt Thorium",
        }
        for skill_id, recipes in craft.RECIPES.items():
            for recipe in recipes:
                if recipe.spell_id not in smelt_spells:
                    continue
                with self.subTest(recipe=recipe.name):
                    self.assertEqual(
                        skill_id,
                        goals.SKILL_IDS["mining"],
                        "%s is a Mining ability (SkillLineAbility.dbc skill "
                        "line 186) and cannot be cast off any other skill"
                        % recipe.name,
                    )
                    self.assertEqual(
                        recipe.focus,
                        543 if recipe.spell_id == 14891 else 3,
                        "%s carries its required focus in "
                        "Spell.dbc; declaring anything else here would skip "
                        "the walk" % recipe.name,
                    )

    def test_the_trainer_taught_smelts_are_deliberately_absent(self):
        """Only Smelt Copper is `AcquireMethod = 1` - granted with Apprentice
        Mining. The other eight trainer-taught smelts are absent from
        RECIPES because nothing in this repo sends a character to a Mining
        trainer for an individual recipe, so naming one would make DriveCraft
        drop the errand with its "does not know the recipe ... a planner bug"
        WARN.         Bronze and Steel are absent for a different reason again: both
        consume two smelted bars and a character holds one craft_spell, so
        neither can ever be stocked. Smelt Bronze (2659) is the exception:
        it ships so the 145-174 Engineering rung can consume Bronze Bars.
        Smelt Tin (3304) stays out of RECIPES too (#2415): its band overlaps
        Bronze's, so it is that rung's supply cast, bought with it."""
        named = {
            recipe.spell_id for recipes in craft.RECIPES.values() for recipe in recipes
        }
        for spell in (2658, 3304, 3307, 3308, 3569, 10097, 10098, 16153):
            with self.subTest(spell=spell):
                self.assertNotIn(spell, named)
        self.assertIn(2657, named)
        self.assertIn(2659, named)
        self.assertEqual([r.spell_id for r in craft.RUNG_SUPPLY[2659]], [3304])
        self.assertEqual(craft.focus_for(3304), 3)  # Forge, like every smelt
        self.assertEqual(craft.TRAINER_RECIPES[3304], (65, 50))

    def test_craft_errand_never_answers_with_a_smelt(self):
        """The two readers stay separate.

        `professions.assigned` lists both of the family's miners with mining
        FIRST - Grug ("mining", "blacksmithing"), Grog ("mining",
        "engineering") - so had the Mining bracket been admitted by widening
        `craft_errand`'s own loop instead of adding `smelt_errand` beside it,
        the first matching bracket would have become the smelt for both of
        them permanently and their crafting trades would have stopped the day
        it shipped."""
        skills = {"mining": 8, "blacksmithing": 1}
        self.assertEqual(craft.craft_errand("Grug", skills), 2660)
        self.assertEqual(craft.smelt_errand("Grug", skills), 2657)

    def test_smelt_errand_is_zero_for_a_character_with_no_gathering_trade(self):
        self.assertEqual(craft.smelt_errand("Og", {"tailoring": 1}), 0)

    def test_smelt_errand_is_zero_above_the_one_shipped_bracket(self):
        """Smelt Copper covers 1-64 (grey at 70, clipped to 64 to avoid the
        Smelt Bronze bracket at 65-114). At mining 65-114, smelt_errand names
        Smelt Bronze (2659) - the character still needs a Mining trainer visit
        to hold it, but the errand names it. Above 114, nothing."""
        self.assertEqual(craft.smelt_errand("Grug", {"mining": 70}), 2659)
        self.assertEqual(craft.smelt_errand("Grug", {"mining": 69}), 2659)
        self.assertEqual(craft.smelt_errand("Grug", {"mining": 64}), 2657)
        self.assertEqual(craft.smelt_errand("Grug", {"mining": 115}), 0)

    def test_focus_for_reads_the_table_so_callers_do_not(self):
        self.assertEqual(craft.focus_for(2657), 3)
        self.assertEqual(craft.focus_for(2660), 0)  # Rough Sharpening Stone
        self.assertEqual(craft.focus_for(0), 0)
        self.assertEqual(craft.focus_for(999999), 0)  # a spell this table lost

    def test_cooking_recipes_declare_their_fire_requirement(self):
        """Every cooking recipe accurately declares its Cooking Fire focus.

        WHY THIS EXISTS SEPARATELY FROM `test_no_recipe_requires_a_spell_focus`
        ABOVE, and it is the hole that let an inert recipe ship. That test
        compares `recipe.focus` against 0 - which is to say it compares the
        declared field against itself. `Recipe.focus` defaults to 0, so an
        entry written before the field existed, or one added by someone who
        never looked the spell up, declares 0 and passes while the worldserver
        refuses it every twenty seconds. Charred Wolf Meat (2538) sat in this
        table in exactly that state: declared 0, `Spell.dbc` says 4.

        So this test pins ids, the way `test_no_recipe_is_a_smelt_spell` does,
        because an id is a fact a future edit cannot accidentally re-declare.
        Every value below was read off `Spell.dbc` and `SpellFocusObject.dbc`
        pulled from the running worldserver, with the parse proved first
        against this table's own anchor (2963 -> Reagent[0]=2589,
        ReagentCount[0]=2).

        37836 (Spice Bread) is on the list deliberately. tracker-d649d28d called it
        "the cheapest real point of secondary progress available" because the
        family demonstrably owns it - and it is focus 4 like the rest, with a
        yellow/grey of 30/40 that is shorter than the Charred Wolf Meat it
        would have replaced. It is a worse version of the same mistake, and
        this test is what says no to it.
        """
        fire_spells = {
            2538: "Charred Wolf Meat",
            2540: "Roasted Boar Meat",
            8607: "Smoked Bear Meat",
            2545: "Cooked Crab Claw",
            15855: "Roast Raptor",
            3370: "Crocolisk Steak",
            3371: "Blood Sausage",
            3372: "Murloc Fin Soup",
            3373: "Crocolisk Gumbo",
            3376: "Curiously Tasty Omelet",
            3377: "Gooey Spider Cake",
            3397: "Big Bear Steak",
            3398: "Hot Lion Chops",
            6412: "Kaldorei Spider Kabob",
            6413: "Scorpid Surprise",
            6414: "Roasted Kodo Meat",
            6415: "Fillet of Frenzy",
            6416: "Strider Stew",
            6417: "Dig Rat Stew",
            7751: "Brilliant Smallfish",
            7752: "Slitherskin Mackerel",
            37836: "Spice Bread",
            18243: "Nightfin Soup",
            24801: "Smoked Desert Dumplings",
        }
        cooking = craft.RECIPES[goals.SKILL_IDS["cooking"]]
        self.assertTrue(cooking)
        self.assertTrue({recipe.spell_id for recipe in cooking} <= set(fire_spells))
        self.assertTrue(all(recipe.focus == 4 for recipe in cooking))

    def test_the_module_records_the_forge_finding(self):
        # The measurements behind this are the expensive part of tracker-e2e899e1,
        # tracker-e977da5e and tracker-29f4693e, and the reason none of it will be
        # re-litigated from a wiki.
        source = source_utils.function_source(craft)
        # The two tracked-work provenance tokens for the forge investigation
        # (the scrub turned each old reference into a stable
        # tracker-<sha256[:8]> token).
        self.assertIn("tracker-e2e899e1", source)
        self.assertIn("tracker-29f4693e", source)
        self.assertIn("RequiresSpellFocus", source)
        self.assertIn("2657", source)
        # The field-index correction, which is the trap the next reader
        # re-deriving these facts from Spell.dbc will otherwise fall into.
        self.assertIn("field 18", source)
        self.assertIn("AcquireMethod", source)

    def test_the_module_records_the_cooking_fire_finding(self):
        # Same reason as the forge finding above: the campfire measurement
        # (spell 818 -> gameobject 29784, type 8 / Data0 4 / Data1 10) is the
        # expensive part of tracker-383add19, and it is what stops the next reader
        # concluding that Cooking is merely missing a bracket.
        source = source_utils.function_source(craft)
        self.assertIn("818", source)
        self.assertIn("29784", source)
        self.assertIn("Cooking Fire", source)


class ColourBandTests(unittest.TestCase):
    """EVERY BRACKET EDGE AGAINST THE REALM'S OWN NUMBER, which is the check
    that did not exist while ten of sixty-one entries were wrong.

    `test_brackets_do_not_overlap_within_one_skill` already holds this table's
    INTERNAL consistency - no two entries claiming one point - and it passed
    happily throughout, because a bracket can be perfectly tidy with respect to
    its neighbours and still name a value the worldserver will not act on.
    Tidiness is a property of the table; a colour band is a property of the
    realm, and only the second one decides whether a character's skill moves.
    """

    def test_no_bracket_reaches_its_own_grey_value(self):
        """THE SILENT HALF. At or past TrivialSkillLineRankHigh the core rolls
        no skill-up at all, so these casts consume reagents, produce the item,
        log nothing unusual, and grant nothing. Og sat at Tailoring 50 against
        Bolt of Linen Cloth's grey of 50 and had 151 bolts in his bags to show
        for it."""
        for skill_id, recipes in craft.RECIPES.items():
            for recipe in recipes:
                _req, _yellow, grey = MEASURED_BANDS[recipe.spell_id]
                with self.subTest(skill=skill_id, recipe=recipe.name):
                    self.assertLess(
                        recipe.max_skill,
                        grey,
                        "%s (spell %d) runs to %d against a grey value of %d - "
                        "the last %d point(s) of that bracket cast for nothing"
                        % (
                            recipe.name,
                            recipe.spell_id,
                            recipe.max_skill,
                            grey,
                            recipe.max_skill - grey + 1,
                        ),
                    )

    def test_no_bracket_starts_below_its_own_learn_floor(self):
        """THE LOUD HALF, which was still missed for a year. Below
        MinSkillLineRank the character cannot hold the spell, so DriveCraft
        drops the errand and logs 'a planner bug' - on a twenty-second loop,
        into a log nobody reads. Coarse Sharpening Stone claimed 65 against a
        floor of 75 and Lesser Healing Potion claimed 60 against 80."""
        for skill_id, recipes in craft.RECIPES.items():
            for recipe in recipes:
                req, _yellow, _grey = MEASURED_BANDS[recipe.spell_id]
                with self.subTest(skill=skill_id, recipe=recipe.name):
                    self.assertGreaterEqual(
                        recipe.min_skill,
                        req,
                        "%s (spell %d) starts at %d but cannot be learned "
                        "until %d"
                        % (recipe.name, recipe.spell_id, recipe.min_skill, req),
                    )

    def test_the_projection_is_kept_exactly_in_step_with_the_table(self):
        """Same rule as MEASURED_FOCUS: a projection that outlives its subject
        is one nobody is reading, and a missing row would make both assertions
        above raise KeyError rather than fail with a sentence."""
        named = {
            recipe.spell_id for recipes in craft.RECIPES.values() for recipe in recipes
        }
        self.assertEqual(set(MEASURED_BANDS), named)

    def test_the_generator_exists_and_asserts_its_anchors(self):
        """The projection is only as good as the parse behind it, and this
        file cannot re-derive it (CI has no cluster and Spell.dbc is 48MB).
        So pin that the tool is present and still anchored - a generator that
        stopped checking 2963/2657/3275 could emit plausible nonsense."""
        tool = (
            pathlib.Path(__file__).resolve().parents[1]
            / "tools"
            / "spell_bands_from_dbc.py"
        )
        self.assertTrue(tool.exists(), "tools/spell_bands_from_dbc.py is gone")
        source = tool.read_text(encoding="utf-8", errors="replace")
        for anchor in ("2963", "2657", "3275", "3276"):
            self.assertIn(anchor, source)
        # the field-offset trap and the two-ability-rows trap, both recorded
        self.assertIn("18", source)
        self.assertIn("0x20", source)

    def test_the_module_records_the_colour_band_finding(self):
        """The expensive part of this pass is the measurement, not the ten
        edits, and craft.py is where the next reader will look."""
        source = source_utils.function_source(craft)
        self.assertIn("TrivialSkillLineRankHigh", source)
        self.assertIn("MinSkillLineRank", source)
        self.assertIn("COLOUR BANDS", source)


# trainer_spell TrainerId 96 (the classic Enchanting trainers), read
# 2026-11-13: spell -> ReqSkillRank, for every bought Enchanting rung and rod.
ENCHANTING_TRAINER_RANK = {
    7457: 50,
    14807: 70,
    7795: 100,
    7857: 120,
    13501: 130,
    13628: 150,
    13642: 165,
    13661: 180,
    13702: 200,
    13746: 205,
    13822: 210,
    13939: 240,
    20008: 255,
    20028: 290,
}
# Spell.dbc RequiredTotemCategoryID of each rung -> the rod item it needs.
ENCHANTING_ROD = {
    7418: 6218,
    7457: 6218,
    14807: 6218,
    7857: 6339,
    13501: 6339,
    13642: 11130,
    13661: 11130,
    13746: 11145,
    13822: 11145,
    13939: 11145,
    20008: 11145,
    20028: 11145,
}


class EnchantingLadderTests(unittest.TestCase):
    """#2411: Enchanting 1-300 from the realm's own trainer and DBC."""

    ENCHANTING = goals.SKILL_IDS["enchanting"]

    def test_enchanting_climbs_without_a_break_from_1_to_300(self):
        for value in range(1, 301):
            with self.subTest(value=value):
                self.assertIsNotNone(craft.recipe_for(self.ENCHANTING, value))

    def test_every_rung_is_auto_learned_or_trainer_taught_at_its_rank(self):
        for recipe in craft.RECIPES[self.ENCHANTING]:
            with self.subTest(recipe=recipe.name):
                if recipe.spell_id in craft.AUTO_LEARNED:
                    continue
                rank, _cost = craft.TRAINER_RECIPES[recipe.spell_id]
                self.assertEqual(rank, ENCHANTING_TRAINER_RANK[recipe.spell_id])
                self.assertGreaterEqual(recipe.min_skill, rank)

    def test_every_rung_names_the_rod_the_dbc_asks_for(self):
        for recipe in craft.RECIPES[self.ENCHANTING]:
            with self.subTest(recipe=recipe.name):
                self.assertEqual(recipe.tool, ENCHANTING_ROD[recipe.spell_id])
                self.assertIn(recipe.tool, craft.TOOL_WALKS)

    def test_the_bought_rods_are_trainer_recipes_at_their_rank(self):
        for rod in craft.ROD_RECIPES[self.ENCHANTING]:
            with self.subTest(rod=rod.name):
                if rod.spell_id == 7421:  # AcquireMethod 1, comes with Apprentice
                    self.assertNotIn(7421, craft.TRAINER_RECIPES)
                    continue
                rank, _cost = craft.TRAINER_RECIPES[rod.spell_id]
                self.assertEqual(rank, ENCHANTING_TRAINER_RANK[rod.spell_id])
                self.assertEqual(rod.min_skill, rank)

    def test_rod_for_asks_for_the_rods_tier_only_when_none_is_held(self):
        self.assertEqual(craft.rod_for(7418, {}).spell_id, 7421)
        self.assertIsNone(craft.rod_for(7418, {6218: 1}))
        self.assertIsNone(craft.rod_for(7418, {16207: 1}))  # Arcanite answers all
        self.assertEqual(craft.rod_for(13501, {6218: 1}).spell_id, 7795)
        self.assertEqual(craft.rod_for(13746, {6339: 1}).spell_id, 13702)
        self.assertIsNone(craft.rod_for(2963, {}))  # not an Enchanting rung

    def test_a_rung_needs_a_bought_recipe_before_the_learn_errand_buys_it(self):
        self.assertTrue(craft.holds(7418, frozenset()))  # auto-learned
        self.assertTrue(craft.holds(7421, frozenset()))  # rod, auto-learned
        self.assertFalse(craft.holds(7457, frozenset()))
        self.assertTrue(craft.holds(7457, frozenset({7457})))


if __name__ == "__main__":
    unittest.main()
