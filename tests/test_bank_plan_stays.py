"""A stack the item plan leaves in the bank is not fetched back out (#4710).

The item plan deposited a piece nobody wears, and the bank pass took it out on
the next visit for a reason of its own: a spare copy to sell from the bags, a
piece still close to the holder's level, a gem for the guild vault. The bags
filled again and the next trip put the same stacks back. The plan's word on a
banked stack (`Storage.plan_stays`) now holds.
"""

import pathlib
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import bank  # noqa: E402
import itemplan  # noqa: E402
import itemplan_shadow as shadow  # noqa: E402
from test_bank_plan_fetch import HELD, NAMES, banked_row, import_bridge  # noqa: E402
from test_bank_plan_leaves import guild  # noqa: E402

ROBE = dict(name="Plain Robe", item_class=4, quality=2, sell_price=900)
GEM = dict(name="Moss Agate", item_class=3, quality=2, count=5)


def withdrawn(rows, **facts):
    storage = bank.storage_from(HELD, **facts)
    result = bank.plan(
        bank.members_from_rows(rows, NAMES),
        bank.family_from_skills(HELD),
        storage=storage,
    )
    return [m.guid for m in result.moves if m.verb == bank.WITHDRAW]


class WhatThePlanBanksStaysBanked(unittest.TestCase):
    def test_a_spare_copy_the_plan_banks_is_not_fetched_for_a_sale(self):
        rows = [banked_row(21, 40, **ROBE)]
        self.assertEqual([21], withdrawn(rows, spare={21}))
        self.assertEqual([], withdrawn(rows, spare={21}, plan_stays={21}))

    def test_a_piece_the_bags_wanted_is_not_fetched(self):
        rows = [banked_row(21, 40, name="Gold Pickup Schedule", item_class=12)]
        self.assertEqual([21], withdrawn(rows))
        self.assertEqual([], withdrawn(rows, plan_stays={21}))

    def test_a_gem_the_plan_banks_is_not_carried_to_the_vault(self):
        rows = [banked_row(21, 40, **GEM)]
        vault = {"guild": guild()}
        self.assertEqual([21], withdrawn(rows, **vault))
        self.assertEqual([], withdrawn(rows, plan_stays={21}, **vault))

    def test_what_the_guild_holds_enough_of_is_not_carried_to_the_vault(self):
        # The deposit side keeps it out of the vault, so the next visit would
        # put the fetched stack straight back. The other gem still goes.
        rows = [banked_row(21, 40, **GEM), banked_row(22, 41, **GEM)]
        vault = {"guild": guild()}
        self.assertEqual([21, 22], withdrawn(rows, **vault))
        enough = {9021: "the guild holds 40 against a target of 10"}
        self.assertEqual([22], withdrawn(rows, over_target=enough, **vault))

    def test_only_the_named_stack_stays(self):
        rows = [banked_row(21, 40, **ROBE), banked_row(22, 41, **ROBE)]
        self.assertEqual([22], withdrawn(rows, spare={21, 22}, plan_stays={21}))

    def test_a_hand_off_and_a_craft_errand_still_fetch_it(self):
        rows = [banked_row(21, 40, **ROBE)]
        self.assertEqual([21], withdrawn(rows, routed={21: "Zug"}, plan_stays={21}))
        wants = {"Ugga": {9021}}
        self.assertEqual([21], withdrawn(rows, craft_wants=wants, plan_stays={21}))


def decision(key, route, reason="kept for later"):
    return types.SimpleNamespace(key=key, route=route, reason=reason)


class ThePlanNamesWhatStays(unittest.TestCase):
    def test_a_stack_it_would_carry_or_send_away_is_not_named(self):
        plan_ = types.SimpleNamespace(
            decisions=[
                decision("a", itemplan.BANK_PERSONAL),
                decision("b", itemplan.BANK_PERSONAL, "worn next; stays banked"),
                decision("c", itemplan.GUILD_BANK),
                decision("d", itemplan.SELL_VENDOR),
                decision("e", itemplan.BANK_PERSONAL),
            ]
        )
        pairs = [
            (types.SimpleNamespace(key=key), {"item_guid": guid})
            for key, guid in (("a", 1), ("b", 2), ("c", 3), ("d", 4))
        ]
        self.assertEqual(frozenset({1}), shadow.stays_banked(plan_, pairs))


def read_plan(stays, judged):
    """What `_bank_plan_leaves` keeps of its last read."""
    judged = None if judged is None else frozenset(judged)
    return (0, (), {}, False, {}, frozenset(stays), judged)


class TheBridgePassesItOn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bridge = import_bridge()

    def setUp(self):
        self.bridge._BANK_LEAVES_CACHE.clear()

    def test_nothing_stays_before_a_plan_was_read(self):
        self.assertEqual(frozenset(), self.bridge._bank_plan_stays(["Ugga"]))

    def test_the_last_read_answers_while_the_bank_route_is_on(self):
        b = self.bridge
        b._BANK_LEAVES_CACHE[("Bork", "Ugga")] = read_plan({7}, {7})
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertEqual({7}, b._bank_plan_stays(["Ugga", "Bork"]))
        with mock.patch.dict("os.environ", {"ITEMPLAN_BANK": "off"}, clear=True):
            self.assertEqual(frozenset(), b._bank_plan_stays(["Ugga", "Bork"]))

    def stays(self, plan_, rows):
        self.bridge._BANK_LEAVES_CACHE[("Ugga",)] = plan_
        with mock.patch.dict("os.environ", {}, clear=True):
            return self.bridge._bank_plan_stays(["Ugga"], rows)

    def test_a_stack_banked_since_the_plan_was_read_waits_for_the_next_one(self):
        # 21 was judged and may come out; 22 the plan still saw in the bags.
        rows = [banked_row(21, 40, **ROBE), banked_row(22, 41, **ROBE)]
        stays = self.stays(read_plan((), {21}), rows)
        self.assertEqual({22}, stays)
        self.assertEqual([21], withdrawn(rows, spare={21, 22}, plan_stays=stays))

    def test_a_carried_stack_is_not_named(self):
        rows = [banked_row(23, 23, **ROBE)]  # a backpack slot
        self.assertEqual(frozenset(), self.stays(read_plan((), ()), rows))

    def test_a_plan_that_could_not_be_read_holds_nothing_back(self):
        rows = [banked_row(21, 40, **ROBE)]
        self.assertEqual(frozenset(), self.stays(read_plan((), None), rows))


if __name__ == "__main__":
    unittest.main()
