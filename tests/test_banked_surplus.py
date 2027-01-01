"""#747: the forecast counts a holder's banked stacks, so the sale must see them.

Measured on the dev realm 2026-12-25 (read only): one holder had 405 Linen
Cloth, 385 of them in 20 stacks in the personal bank and 20 in one carried
stack, with 390 units allotted to sell. The clearance query reads bags only,
so nothing was freed and nothing was listed.
"""

import dataclasses
import pathlib
import re
import types
import unittest

import bank
import bankforecast
import clearance
import itemplan_route
import materials
from test_bank_plan_fetch import banked_row, carried_fill

LINEN = 2589
NAMES = {"Linen Cloth"}
OVER = {LINEN: "the guild holds more Linen Cloth than its target"}


def stacks(first_guid, n, count=20, holder="Oz"):
    return [
        {
            "holder": holder,
            "item_guid": first_guid + i,
            "entry": LINEN,
            "count": count,
            "name": "Linen Cloth",
            "item_class": 7,
        }
        for i in range(n)
    ]


def surplus(carried, banked, units, over=OVER):
    return clearance.material_surplus(
        carried,
        NAMES,
        over_target=over,
        release={LINEN: {"Oz": units}},
        banked=banked,
    )


class ABankedStackPastTheTargetIsFreed(unittest.TestCase):
    def test_the_allotment_reaches_the_bank(self):
        # 390 units cover 19 whole stacks of 20; one stack always stays.
        freed = surplus(stacks(1, 1), stacks(100, 20), 390)
        self.assertEqual(19, len(freed))

    def test_a_holder_with_only_banked_stacks_is_judged(self):
        # 40 units cover two stacks of 20.
        self.assertEqual(2, len(surplus([], stacks(100, 5), 40)))

    def test_the_last_stack_stays_wherever_it_lies(self):
        self.assertEqual(4, len(surplus([], stacks(100, 5), 1000)))

    def test_a_withdrawn_stack_is_still_surplus(self):
        # The same five stacks before and after two of them are taken out, so
        # the bank pass never puts back what it just fetched.
        rows = stacks(100, 5)
        before = surplus([], rows, 40)
        after = surplus(
            [r for r in rows if r["item_guid"] in before],
            [r for r in rows if r["item_guid"] not in before],
            40,
        )
        self.assertEqual(before, after)

    def test_what_the_cap_frees_is_charged_to_the_allotment(self):
        # Ten carried stacks are 200 units, 80 past the cap of 120: four
        # stacks. An allotment of 100 leaves one more stack of 20 to free.
        freed = surplus(stacks(1, 10), stacks(100, 3), 100)
        self.assertEqual(5, len(freed))

    def test_the_cap_never_reaches_into_the_bank_or_charges_for_it(self):
        # Ten banked stacks are 200 units, past the cap of 120, with none
        # carried. An allotment of 100 frees five stacks of 20 and no more.
        self.assertEqual(5, len(surplus([], stacks(100, 10), 100)))

    def test_a_material_inside_its_target_stays_banked(self):
        self.assertEqual(frozenset(), surplus([], stacks(100, 20), 390, over={}))


class TheBridgeFetchesAndSellsBankedStacks(unittest.TestCase):
    SOURCE = (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text(
        encoding="utf-8"
    )

    def block(self, signature):
        start = self.SOURCE.index(signature)
        rest = self.SOURCE[start:]
        match = re.search(r"\n(    )?(async def |def |[A-Z_]+ = )", rest[1:])
        return rest[: match.start() + 1]

    def test_the_banked_read_covers_the_bank_slots_and_bank_bags(self):
        sql = self.block("_BANKED_MATERIALS_SQL = ")
        self.assertIn("_CLEARANCE_MATERIALS_SQL", sql)
        # Player.h: bank item slots 39-66, bank bag positions 67-73.
        self.assertIn('"ci.slot BETWEEN 39 AND 66"', sql)
        self.assertIn('"bag.slot BETWEEN 67 AND 73"', sql)

    def test_the_bank_plan_takes_the_surplus_out(self):
        self.assertIn("_banked_surplus_leaves(", self.block("def _plan_bank("))

    def test_the_item_plan_does_not_bank_it_again(self):
        self.assertIn("_without_deposits_of(", self.block("def _plan_bank("))


class TheBridgeNamesWhatGoesToMarket(unittest.TestCase):
    """The two new bridge functions, run with their reads stood in."""

    def load(self, release, carried, banked):
        source = TheBridgeFetchesAndSellsBankedStacks.SOURCE
        start = source.index("_PAST_TARGET_WHY = ")
        end = source.index("# The clearance shape of a carried stack", start)
        forecast = bankforecast.Forecast(over_target=OVER, release=release)
        space = {
            "bank": bank,
            "clearance": clearance,
            "dataclasses": dataclasses,
            "materials": materials,
            "_bank_forecast": lambda names: forecast,
            "_fetch_clearance_materials": lambda names: carried,
            "_fetch_banked_materials": lambda names: banked,
        }
        exec(compile(source[start:end], "bridge.py", "exec"), space)  # noqa: S102
        return types.SimpleNamespace(**space)

    def test_banked_and_carried_surplus_are_both_named(self):
        # 40 units cover two stacks of 20, taken smallest guid first.
        bridge = self.load({LINEN: {"Oz": 40}}, stacks(1, 1), stacks(100, 5))
        self.assertEqual(
            {1: bridge._PAST_TARGET_WHY, 100: bridge._PAST_TARGET_WHY},
            bridge._banked_surplus_leaves(["Oz"]),
        )

    def bank_moves(self, carried_stacks, other_carried):
        """What `bank.plan` does with five banked and some carried stacks of
        cloth, all past the target, beside `other_carried` other items."""
        carried, banked = stacks(1, carried_stacks), stacks(100, 5)
        leaves = self.load(
            {LINEN: {"Oz": 1000}}, carried, banked
        )._banked_surplus_leaves(["Oz"])
        rows = [
            banked_row(r["item_guid"], slot, name=r["name"], entry=LINEN, count=20)
            | {"holder": "Oz", "item_class": 7}
            for slot, r in enumerate(carried + banked, 40 - carried_stacks)
        ]
        for slot, one in enumerate(rows[:carried_stacks], 23):
            one["slot"] = slot
        rows += [
            r | {"holder": "Oz", "slot": 23 + carried_stacks + i}
            for i, r in enumerate(carried_fill(other_carried))
        ]
        held = {"Oz": {"tailoring": 151}}
        result = bank.plan(
            bank.members_from_rows(rows, ["Oz"]),
            bank.family_from_skills(held),
            storage=bank.storage_from(held, plan_leaves=leaves),
        )
        return [(m.verb, m.guid) for m in result.moves]

    def test_banked_surplus_comes_out_down_to_the_bag_floor(self):
        # Sixteen backpack slots, six in use: two stacks reach the floor of 8.
        moves = self.bank_moves(0, 6)
        self.assertEqual([(bank.WITHDRAW, 100), (bank.WITHDRAW, 101)], moves)

    def test_a_holder_at_the_bag_floor_takes_none_out(self):
        self.assertEqual([], self.bank_moves(0, bank.BACKPACK_SIZE - 8))
        self.assertEqual([], self.bank_moves(0, bank.BACKPACK_SIZE - 1))

    def test_a_carried_surplus_stack_is_not_put_down(self):
        moves = self.bank_moves(2, bank.BACKPACK_SIZE - 3)
        self.assertNotIn(bank.DEPOSIT, {verb for verb, guid in moves if guid in (1, 2)})

    def test_a_holder_with_no_allotment_is_not_named(self):
        bridge = self.load({LINEN: {"Oz": 40}}, stacks(1, 10, holder="Og"), [])
        self.assertEqual({}, bridge._banked_surplus_leaves(["Og", "Oz"]))

    def test_with_nothing_allotted_nothing_is_read(self):
        bridge = self.load({}, None, None)
        self.assertEqual({}, bridge._banked_surplus_leaves(["Oz"]))

    def test_the_item_plan_deposit_of_a_market_stack_is_dropped(self):
        def move(verb, guid):
            return bank.Move(
                character="Oz",
                verb=verb,
                guid=guid,
                item="Linen Cloth",
                count=20,
                why="test",
            )

        kept = (move(bank.DEPOSIT, 2), move(bank.WITHDRAW, 1))
        routed = itemplan_route.Routed(moves=(move(bank.DEPOSIT, 1),) + kept)
        bridge = self.load({}, [], [])
        self.assertEqual(kept, bridge._without_deposits_of(routed, {1: "sold"}).moves)


if __name__ == "__main__":
    unittest.main()
