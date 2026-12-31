"""Tests for guild bank surplus uncommon recipe clearance (wow-overseer#2261).

Each test pins one of the five bounds:
  1. One copy stays for any unlearned guild trade holder while the recipe is
     within RECIPE_REACH of the guild's best crafter (#3731).
  2. Never a raidsupply.DROP_RECIPES recipe, Quality >= 3, or quest/reputation bound.
  3. A recipe somebody can learn NOW is never sold, not even a second copy.
  4. Copies in a guildmate's bags count as outside only if same guild and unreserved.
  5. WITHDRAW_KEEP_FREE (8) is not lowered for surplus recipe withdrawals.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import bankforecast as bf  # noqa: E402
import raidsupply  # noqa: E402

TAILORING = 197
LEATHERWORKING = 165
JEWELCRAFTING = 755

# Sourced from live acore_world.item_template (Bonkers / Cave vaults, 2026-12-30).
HANDS_OF_DARKNESS = bf.Item(
    entry=7092,
    name="Pattern: Hands of Darkness",
    item_class=bf.ITEM_CLASS_RECIPE,
    subclass=2,
    quality=2,
    max_stack=1,
    sell_price=250,
    required_skill=TAILORING,
    required_rank=145,
    spell_id=8780,
)
WOOLEN_SHOULDERS = bf.Item(
    entry=4347,
    name="Pattern: Reinforced Woolen Shoulders",
    item_class=bf.ITEM_CLASS_RECIPE,
    subclass=2,
    quality=2,
    max_stack=1,
    sell_price=150,
    required_skill=TAILORING,
    required_rank=120,
    spell_id=3849,
)
RUBY_SERPENT = bf.Item(
    entry=21949,
    name="Design: Ruby Serpent",
    item_class=bf.ITEM_CLASS_RECIPE,
    subclass=10,
    quality=2,
    max_stack=1,
    sell_price=2500,
    required_skill=JEWELCRAFTING,
    required_rank=260,
    spell_id=26900,
)


def _master(name: str = "Zug", free_slots: int = 12) -> tuple:
    return (bf.Withdrawer(name=name, rank=bf.GUILD_MASTER_RANK, free_slots=free_slots),)


class Bound1OneCopyForAnyUnlearnedTradeHolder(unittest.TestCase):
    def test_one_copy_stays_within_reach_even_low_level_and_duplicates_withdraw(self):
        # Bound (1): three members hold Tailoring, the best 100 points short
        # (including a level 5 whose skill_ceiling is 75 < 120). Exactly one copy stays, two are
        # surplus VENDOR, and plan_surplus_withdrawals takes only those two.
        members = (
            bf.Member("Lowbie", 5, {TAILORING: 1}),
            bf.Member("Alt1", 60, {TAILORING: 20}),
            bf.Member("Alt2", 60, {TAILORING: 1}),
        )
        stacks = (
            bf.Stack(101, 4347, 1, 0),
            bf.Stack(102, 4347, 1, 0),
            bf.Stack(103, 4347, 1, 0),
        )
        forecast = bf.plan(stacks, {4347: WOOLEN_SHOULDERS}, members, {})
        (line,) = forecast.lines
        self.assertEqual(bf.LATER, line.kind)
        self.assertEqual(1, line.target)
        self.assertEqual(1, line.count(bf.KEEP))
        self.assertEqual(2, line.count(bf.VENDOR))
        taken = bf.plan_surplus_withdrawals(forecast, _master(free_slots=12))
        self.assertEqual([102, 103], sorted(w.stack.guid for w in taken))

    def test_no_copy_stays_past_the_reach_of_the_best(self):
        members = (bf.Member("Alt1", 60, {TAILORING: 19}),)
        stacks = (bf.Stack(101, 4347, 1, 0),)
        forecast = bf.plan(stacks, {4347: WOOLEN_SHOULDERS}, members, {})
        taken = bf.plan_surplus_withdrawals(forecast, _master(free_slots=12))
        self.assertEqual([101], [w.stack.guid for w in taken])

    def test_all_trade_holders_already_know_it_is_surplus_and_withdrawn(self):
        # Bound (1): every guild member with Tailoring already knows spell 3849.
        members = (
            bf.Member("Oz", 60, {TAILORING: 151}, spells=frozenset({3849})),
            bf.Member("Alt1", 60, {TAILORING: 130}, spells=frozenset({3849})),
        )
        stacks = (bf.Stack(201, 4347, 1, 0),)
        forecast = bf.plan(stacks, {4347: WOOLEN_SHOULDERS}, members, {})
        (line,) = forecast.lines
        self.assertEqual(bf.SURPLUS, line.kind)
        self.assertEqual(0, line.target)
        self.assertEqual(1, line.count(bf.VENDOR))
        taken = bf.plan_surplus_withdrawals(forecast, _master(free_slots=12))
        self.assertEqual([201], [w.stack.guid for w in taken])

    def test_no_trade_holder_in_guild_is_surplus_and_withdrawn(self):
        members = (bf.Member("Grug", 60, {TAILORING: 100}),)
        stacks = (bf.Stack(202, 21949, 1, 0),)
        forecast = bf.plan(stacks, {21949: RUBY_SERPENT}, members, {})
        (line,) = forecast.lines
        self.assertEqual(bf.SURPLUS, line.kind)
        self.assertEqual(0, line.target)
        taken = bf.plan_surplus_withdrawals(forecast, _master(free_slots=12))
        self.assertEqual([202], [w.stack.guid for w in taken])


class Bound2ProtectedRecipesNeverSoldOrWithdrawn(unittest.TestCase):
    def test_raid_drop_recipe_is_never_surplus_or_withdrawn(self):
        drop_entry = sorted(raidsupply.DROP_RECIPES)[0]
        drop_item = bf.Item(
            entry=drop_entry,
            name="Recipe: Greater Fire Protection Potion",
            item_class=bf.ITEM_CLASS_RECIPE,
            subclass=6,
            quality=2,
            max_stack=1,
            sell_price=500,
            required_skill=171,
            required_rank=290,
            spell_id=17573,
        )
        stacks = (bf.Stack(301, drop_entry, 1, 0), bf.Stack(302, drop_entry, 1, 0))
        forecast = bf.plan(stacks, {drop_entry: drop_item}, (), {})
        (line,) = forecast.lines
        self.assertEqual(bf.RAID, line.kind)
        self.assertEqual(2, line.count(bf.KEEP))
        self.assertEqual(
            (), bf.plan_surplus_withdrawals(forecast, _master(free_slots=12))
        )

    def test_quality_3_or_higher_recipe_is_never_surplus_or_withdrawn(self):
        rare = bf.Item(
            entry=15772,
            name="Pattern: Devilsaur Leggings",
            item_class=bf.ITEM_CLASS_RECIPE,
            subclass=1,
            quality=3,
            max_stack=1,
            sell_price=2500,
            required_skill=LEATHERWORKING,
            required_rank=300,
            spell_id=19097,
        )
        stacks = (bf.Stack(303, 15772, 1, 0), bf.Stack(304, 15772, 1, 0))
        forecast = bf.plan(stacks, {15772: rare}, (), {})
        (line,) = forecast.lines
        self.assertEqual(2, line.count(bf.KEEP))
        self.assertEqual(
            (), bf.plan_surplus_withdrawals(forecast, _master(free_slots=12))
        )

    def test_reputation_or_quest_bound_recipe_is_never_surplus_or_withdrawn(self):
        rep_item = bf.Item(
            entry=19215,
            name="Pattern: Wisdom of the Timbermaw",
            item_class=bf.ITEM_CLASS_RECIPE,
            subclass=2,
            quality=2,
            max_stack=1,
            sell_price=500,
            required_skill=TAILORING,
            required_rank=290,
            spell_id=23662,
            required_reputation=576,
        )
        quest_starter = bf.Item(
            entry=99001,
            name="Pattern: Quest Starter",
            item_class=bf.ITEM_CLASS_RECIPE,
            subclass=2,
            quality=2,
            max_stack=1,
            sell_price=500,
            required_skill=TAILORING,
            required_rank=100,
            spell_id=99001,
            start_quest=1234,
        )
        quest_bound = bf.Item(
            entry=99002,
            name="Pattern: Quest Bound",
            item_class=bf.ITEM_CLASS_RECIPE,
            subclass=2,
            quality=2,
            max_stack=1,
            sell_price=500,
            required_skill=TAILORING,
            required_rank=100,
            spell_id=99002,
            bonding=4,
        )
        items = {19215: rep_item, 99001: quest_starter, 99002: quest_bound}
        stacks = (
            bf.Stack(305, 19215, 1, 0),
            bf.Stack(306, 99001, 1, 0),
            bf.Stack(307, 99002, 1, 0),
        )
        forecast = bf.plan(stacks, items, (), {})
        self.assertEqual(
            [bf.KEEP, bf.KEEP, bf.KEEP], [d.action for d in forecast.decisions()]
        )
        self.assertEqual(
            (), bf.plan_surplus_withdrawals(forecast, _master(free_slots=12))
        )


class Bound3LearnableNowNotSoldEvenSecondCopy(unittest.TestCase):
    def test_second_copy_is_not_sold_while_member_can_learn_it_now(self):
        # Bound (3): Oz has Tailoring 151 >= 145 and has not learned spell 8780.
        # Both vault copies stay KEEP until Oz learns it.
        members = (
            bf.Member("Oz", 60, {TAILORING: 151}),
            bf.Member("Alt1", 60, {TAILORING: 1}),
        )
        stacks = (bf.Stack(401, 7092, 1, 0), bf.Stack(402, 7092, 1, 0))
        forecast = bf.plan(stacks, {7092: HANDS_OF_DARKNESS}, members, {})
        (line,) = forecast.lines
        self.assertEqual(bf.NOW, line.kind)
        self.assertEqual(2, line.count(bf.KEEP))
        self.assertEqual(0, line.count(bf.VENDOR))
        self.assertEqual(
            (), bf.plan_surplus_withdrawals(forecast, _master(free_slots=12))
        )

        # Once Oz learns spell 8780, Alt1 (skill 1) still needs 1 copy; the 2nd is surplus.
        learned = (
            bf.Member("Oz", 60, {TAILORING: 151}, spells=frozenset({8780})),
            bf.Member("Alt1", 60, {TAILORING: 1}),
        )
        after = bf.plan(stacks, {7092: HANDS_OF_DARKNESS}, learned, {})
        (after_line,) = after.lines
        self.assertEqual(bf.LATER, after_line.kind)
        self.assertEqual(1, after_line.count(bf.KEEP))
        self.assertEqual(1, after_line.count(bf.VENDOR))
        taken = bf.plan_surplus_withdrawals(after, _master(free_slots=12))
        self.assertEqual([402], [w.stack.guid for w in taken])


class Bound4OutsideCopiesCountOnlyWhenSameGuildAndUnreserved(unittest.TestCase):
    def test_reserved_copy_in_same_guild_tailors_bags_leaves_one_in_bank(self):
        # Bound (4): two in bank, one in Alice's bags. Alice holds Tailoring and
        # has not learned it, so she reserves her copy for herself. Bank keeps 1,
        # sells 1 (not 2).
        members = (
            bf.Member("Alice", 60, {TAILORING: 50}),
            bf.Member("Bob", 60, {TAILORING: 1}),
        )
        stacks = (bf.Stack(501, 4347, 1, 0), bf.Stack(502, 4347, 1, 0))
        forecast = bf.plan(
            stacks,
            {4347: WOOLEN_SHOULDERS},
            members,
            {4347: 1},
            carried={"Alice": {4347: 1}},
        )
        (line,) = forecast.lines
        self.assertEqual(1, line.count(bf.KEEP))
        self.assertEqual(1, line.count(bf.VENDOR))

    def test_unreserved_copy_in_same_guild_non_tailors_bags_counts_toward_target(self):
        # Bound (4): two in bank, one in Zug's bags. Zug does not hold Tailoring,
        # so Zug does not reserve it for himself -> both bank copies are surplus.
        members = (
            bf.Member("Alice", 60, {TAILORING: 50}),
            bf.Member("Zug", 60, {}),
        )
        stacks = (bf.Stack(503, 4347, 1, 0), bf.Stack(504, 4347, 1, 0))
        forecast = bf.plan(
            stacks,
            {4347: WOOLEN_SHOULDERS},
            members,
            {4347: 1},
            carried={"Zug": {4347: 1}},
        )
        (line,) = forecast.lines
        self.assertEqual(0, line.count(bf.KEEP))
        self.assertEqual(2, line.count(bf.VENDOR))

    def test_already_learned_guildmates_copy_is_unreserved(self):
        # Bound (4): Oz already knows spell 3849, so Oz's carried copy is unreserved.
        members = (
            bf.Member("Oz", 60, {TAILORING: 151}, spells=frozenset({3849})),
            bf.Member("Alt1", 60, {TAILORING: 1}),
        )
        stacks = (bf.Stack(505, 4347, 1, 0), bf.Stack(506, 4347, 1, 0))
        forecast = bf.plan(
            stacks,
            {4347: WOOLEN_SHOULDERS},
            members,
            {4347: 1},
            carried={"Oz": {4347: 1}},
        )
        (line,) = forecast.lines
        self.assertEqual(0, line.count(bf.KEEP))
        self.assertEqual(2, line.count(bf.VENDOR))

    def test_other_guild_holder_never_counts_as_outside(self):
        # Bound (4): Stranger is not in `members` (another guild), so their copy
        # is ignored and the bank keeps 1, sells 1.
        members = (bf.Member("Alice", 60, {TAILORING: 50}),)
        stacks = (bf.Stack(507, 4347, 1, 0), bf.Stack(508, 4347, 1, 0))
        forecast = bf.plan(
            stacks,
            {4347: WOOLEN_SHOULDERS},
            members,
            {4347: 1},
            carried={"Stranger": {4347: 1}},
        )
        (line,) = forecast.lines
        self.assertEqual(1, line.count(bf.KEEP))
        self.assertEqual(1, line.count(bf.VENDOR))


class Bound5FullBagWithdrawRuleStands(unittest.TestCase):
    def test_withdraw_keep_free_is_unchanged_and_blocks_at_or_below_eight(self):
        # Bound (5): WITHDRAW_KEEP_FREE stays 8; a taker at 7 or 8 free slots
        # takes 0 surplus recipes, and a taker at 9 takes 1.
        self.assertEqual(8, bf.WITHDRAW_KEEP_FREE)
        stacks = (bf.Stack(601, 21949, 1, 0), bf.Stack(602, 21949, 1, 0))
        forecast = bf.plan(stacks, {21949: RUBY_SERPENT}, (), {})
        self.assertEqual(
            (), bf.plan_surplus_withdrawals(forecast, _master("Grug", free_slots=7))
        )
        self.assertEqual(
            (), bf.plan_surplus_withdrawals(forecast, _master("Grug", free_slots=8))
        )
        taken = bf.plan_surplus_withdrawals(forecast, _master("Grug", free_slots=9))
        self.assertEqual([601], [w.stack.guid for w in taken])


if __name__ == "__main__":
    unittest.main()
