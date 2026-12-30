"""A quester with full bags may sell declined gear, as a family member may (#1813).

The bag floor relief (#3731) was called for the four families only, and the
quester sale dropped every stack above common before the loot policy was asked.
Read live on 2026-12-28 at 14Z: thirteen questers at 0 free slots carried 104
weapon and armor pieces of uncommon or better quality ten or more item levels
under their holder, and none was ever offered to a vendor."""

import unittest
from unittest import mock

import bag_pressure
import questers
from test_questers_bridge import bridge
from test_questers_sell import (
    ARMOR,
    CHEST,
    GREY,
    catalogue,
    kept,
    quester,
    run_pass,
    sold,
    stack,
    worn,
)

RECIPE = 9
GREEN = stack(
    30,
    700,
    ARMOR,
    subclass=1,
    quality=2,
    price=900,
    item_level=8,
    required_level=5,
    inventory_type=CHEST,
)
OTHER = stack(
    31,
    701,
    ARMOR,
    subclass=1,
    quality=2,
    price=800,
    item_level=8,
    required_level=5,
    inventory_type=CHEST,
)


def picked(c):
    return bag_pressure.SellCandidate("Mirra", c.guid, c.count, None)


class TheSaleTakesTheReliefsPicks(unittest.TestCase):
    def sale(self, carried, relief, guard=None):
        return questers.sell_step(
            quester(),
            carried,
            worn(),
            kept(),
            catalogue(),
            (),
            0,
            (),
            guard,
            relief=frozenset(relief),
        )

    def test_a_picked_green_piece_is_sold_and_another_is_not(self):
        step = self.sale((GREY, GREEN, OTHER), {30})
        self.assertEqual(sorted(sold(step)), ["guid:1", "guid:30"])

    def test_a_quester_with_nothing_but_a_pick_is_sent(self):
        self.assertEqual(sold(self.sale((GREEN,), {30})), ["guid:30"])

    def test_the_guard_is_asked_about_a_pick(self):
        self.assertIsNone(self.sale((GREEN,), {30}, guard=lambda c: False))

    def test_a_pick_reserved_in_overseer_keep_stays(self):
        reserved = stack(6, 505, ARMOR, quality=2, price=900, inventory_type=CHEST)
        self.assertIsNone(self.sale((reserved,), {6}))


class TheBridgeAsksTheFamilysRelief(unittest.TestCase):
    """`_quester_floor_relief`: one quester judged alone by the function the
    families use, with what boundgear.kept holds taken out of the choice."""

    def setUp(self):
        self.addCleanup(bridge._drop_floor_relief, ["Mirra"])
        self.gear = [
            {"holder": "Mirra", "item_guid": 30, "instance_flags": 1, "item_class": 4},
            {"holder": "Mirra", "item_guid": 31, "instance_flags": 0, "item_class": 4},
        ]
        self.asked = {}

    def relief(self, picks=(GREEN,), held=None, **over):
        def family(names, free_slots, gear_rows, fits, counts, bank_keeps=None, **kw):
            self.asked.update(names=names, free=free_slots, keeps=dict(bank_keeps))
            sales = tuple(picked(c) for c in picks)
            bridge._grant_floor_relief(sales, free_slots, {}, set())
            return sales

        def bound(wanted, _rows):
            self.asked["bound"] = dict(wanted)
            return dict(held or {})

        patches = dict(
            _fetch_surplus_gear=lambda names: list(self.gear),
            _fetch_family_equipped=lambda names: [],
            _fetch_equip_candidate_gear=lambda names: [],
            _fetch_vendor_items=lambda names: [],
            _bank_policy=lambda names, fresh=False: {99: "a second set"},
            _fetch_epic_facts=lambda guids: [{"item_guid": int(g)} for g in guids],
            _bound_gear_kept=bound,
            _bag_floor_relief_sales=family,
        )
        patches.update(over)
        with mock.patch.multiple(bridge, **patches):
            return bridge._quester_floor_relief(quester(free_slots=0), (GREEN, OTHER))

    def test_the_quester_is_judged_alone_and_its_picks_come_back(self):
        self.assertEqual(self.relief(), frozenset({30}))
        self.assertEqual(self.asked["names"], ["Mirra"])
        self.assertEqual(self.asked["free"], {"Mirra": 0})

    def test_a_piece_with_a_second_use_takes_no_place(self):
        self.relief(held={30: "it is a set piece"})
        self.assertEqual(self.asked["bound"], {30: "Mirra"})
        self.assertEqual(set(self.asked["keeps"]), {30, 99})

    def test_a_recipe_is_not_sold_and_its_grant_is_taken_back(self):
        recipe = stack(40, 800, RECIPE, quality=2, price=500)
        gear = [*self.gear]
        with mock.patch.object(self, "gear", gear):
            self.assertEqual(self.relief(picks=(GREEN, recipe)), frozenset({30}))
        self.assertIsNotNone(bridge._floor_relief_context("Mirra", 30))
        self.assertIsNone(bridge._floor_relief_context("Mirra", 40))

    def test_a_failed_read_sells_nothing_and_leaves_no_grant(self):
        bridge._grant_floor_relief((picked(GREEN),), {"Mirra": 0}, {}, set())

        def broken(names):
            raise OSError("no database")

        with self.assertLogs(bridge.log, "ERROR"):
            self.assertEqual(self.relief(_fetch_surplus_gear=broken), frozenset())
        self.assertIsNone(bridge._floor_relief_context("Mirra", 30))

    def test_unread_bags_are_not_judged(self):
        with mock.patch.object(bridge, "_fetch_surplus_gear") as read:
            got = bridge._quester_floor_relief(quester(free_slots=None), (GREEN,))
        self.assertEqual(got, frozenset())
        read.assert_not_called()


class ThePassSellsThePick(unittest.TestCase):
    def test_a_declined_green_piece_passes_the_real_policy_with_its_grant(self):
        # Unbound and wanted by nobody: the policy files it for the bank or the
        # auction house, and only the relief's grant lets the sell row go.
        def relief(member, carried):
            bridge._grant_floor_relief((picked(GREEN),), {"Mirra": 0}, {}, set())
            return frozenset({30})

        self.addCleanup(bridge._drop_floor_relief, ["Mirra"])
        with mock.patch.object(bridge, "_expected_auction_copper", lambda h, r: 900):
            run, _asked = run_pass(quester(), (GREEN,), relief=relief)
        (step,) = run.started
        self.assertEqual((step.action, sold(step)), (questers.SELL_ACTION, ["guid:30"]))

    def test_a_pick_without_a_grant_stays(self):
        with mock.patch.object(bridge, "_expected_auction_copper", lambda h, r: 900):
            run, _asked = run_pass(
                quester(), (GREEN,), relief=lambda member, carried: frozenset({30})
            )
        self.assertNotIn(questers.SELL_ACTION, [s.action for s in run.started])

    def test_a_quester_whose_sale_cools_is_not_judged(self):
        # The grants of a sale on its way must not be dropped under it.
        relief = mock.Mock(return_value=frozenset())
        with mock.patch.object(questers, "selling_lately", lambda name, recent: True):
            run_pass(quester(), (GREEN,), relief=relief)
        relief.assert_not_called()


if __name__ == "__main__":
    unittest.main()
