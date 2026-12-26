"""A bag-room errand banks first when a vendor cannot free the floor
(Refs #3731, Refs #3805).

The hand-worked case: a five-member family at the bag floor whose vendor
pass reads, per member with the leader, free slots and stacks a vendor
would buy of (14, 13), (2, 1), (0, 2), (2, 0) and (0, 1). Selling
everything a vendor would take lifts no member at the floor past it:
2+1, 0+2, 2+0 and 0+1 all stay at or under the floor of 3, and the one
member with plenty to sell is the one with 14 free slots. The item plan
meanwhile routes 111 stacks to the bank between them.
`bank_first` asked only whether the sellable sum was exactly zero, so
one sellable stack anywhere in the family kept the vendor aim for ever:
the errands walked to a vendor, sold a few of the leader's stacks, and
the bank step ran at a hub with no banker and timed out, while the
members at the floor never moved. That is the shape that held a family
at the floor for hours with its campaign withheld (#3805).

The seam is the errand's counter choice itself: `townerrand.bank_first`
(and `bank_route`, which asks it), judged on the reads the bridge passes
today plus the members' free slots.
"""

import unittest

import bag_pressure
import townerrand as te

WHY = te.BAG_PRESSURE_WHY

SELLABLE = {"Ash": 13, "Birch": 1, "Cedar": 2, "Dune": 0, "Elm": 1}
FREE = {"Ash": 14, "Birch": 2, "Cedar": 0, "Dune": 2, "Elm": 0}
BANK_ROUTED = 111

CITY = {"map_id": 0, "x": -6000.0, "y": -2000.0, "name": "City Banker"}
HEAD = {"map_id": 0, "pos_x": -6673.0, "pos_y": -2151.0}
CAMP = {"map_id": 0, "x": -6673.0, "y": -2151.0, "z": 244.0, "bind": True}


def bankers(*rows):
    return te.vendor_stops(list(rows), kind="banker")


class TheVendorCannotFreeTheFloor(unittest.TestCase):
    def test_the_hand_worked_family_banks_first(self):
        self.assertTrue(te.bank_first(WHY, SELLABLE, BANK_ROUTED, FREE))
        # No member at the floor can be lifted, so the total decides, as on
        # main. A per-member map that names nobody at the floor changes nothing.
        self.assertTrue(te.bank_first(WHY, SELLABLE, BANK_ROUTED, FREE, {}))
        self.assertTrue(te.bank_first(WHY, SELLABLE, BANK_ROUTED, FREE, {"Ash": 111}))

    def test_a_member_the_vendor_can_lift_keeps_the_vendor(self):
        # Every member at the floor can be lifted. Birch at 2 free with 5
        # sellable lands on 7; Cedar at 0 with 4 lands on 4. A deposit-only
        # neighbour would choose the bank instead (the vendor is then the
        # second step), and that case is not this family.
        sellable = {"Birch": 5, "Cedar": 4}
        free = {"Birch": 2, "Cedar": 0}
        self.assertFalse(te.bank_first(WHY, sellable, BANK_ROUTED, free))

    def test_the_old_fixture_keeps_the_vendor_without_his_deposit(self):
        # Birch at 2 free carrying 5 sellable stacks lifts past the floor.
        # Cedar, Dune and Elm do not. The old answer is the vendor when no
        # deposit is read for those floor members, including when the only
        # counted deposit belongs to Birch, whom the vendor can already lift.
        sellable = dict(SELLABLE, Birch=5)
        self.assertFalse(te.bank_first(WHY, sellable, BANK_ROUTED, FREE))
        self.assertFalse(te.bank_first(WHY, sellable, BANK_ROUTED, FREE, {"Birch": 4}))

    def test_a_lift_to_exactly_the_floor_is_not_a_lift(self):
        # Birch at 1 free with 2 sellable stacks lands on the floor, not
        # past it: he is still a member the module reads as full.
        self.assertTrue(te.bank_first(WHY, {"Birch": 2}, 4, {"Birch": 1}))

    def test_nothing_routed_to_the_bank_keeps_the_vendor(self):
        self.assertFalse(te.bank_first(WHY, SELLABLE, 0, FREE))

    def test_an_unread_sellable_count_keeps_the_vendor(self):
        sellable = dict(SELLABLE, Cedar=None)
        self.assertFalse(te.bank_first(WHY, sellable, BANK_ROUTED, FREE))

    def test_a_member_at_the_floor_with_no_free_reading_keeps_the_vendor(self):
        free = {name: slots for name, slots in FREE.items() if name != "Cedar"}
        self.assertFalse(te.bank_first(WHY, SELLABLE, BANK_ROUTED, free))

    def test_a_member_above_the_floor_with_no_free_reading_keeps_the_vendor(self):
        # The judgement is over every member with the leader: one unread
        # free count anywhere keeps the vendor, as an unread count has.
        free = {name: slots for name, slots in FREE.items() if name != "Ash"}
        self.assertFalse(te.bank_first(WHY, SELLABLE, BANK_ROUTED, free))

    def test_a_reading_outside_the_floor_range_cannot_be_lifted(self):
        # bag_pressure's own lift test only judges a reading inside
        # 0..floor; a reading outside it is not a member the vendor frees.
        self.assertTrue(te.bank_first(WHY, {"Birch": 9}, 4, {"Birch": -1}))

    def test_zero_sellable_still_banks_with_free_slots_read(self):
        sellable = {name: 0 for name in SELLABLE}
        self.assertTrue(te.bank_first(WHY, sellable, BANK_ROUTED, FREE))

    def test_zero_sellable_banks_even_with_a_free_reading_missing(self):
        # A vendor would buy nothing at all: the oldest bank case, which
        # never needed a free-slot reading and still does not.
        sellable = {name: 0 for name in SELLABLE}
        free = {name: slots for name, slots in FREE.items() if name != "Cedar"}
        self.assertTrue(te.bank_first(WHY, sellable, BANK_ROUTED, free))

    def test_a_member_with_nothing_to_sell_needs_no_free_reading(self):
        # Dune carries nothing a vendor would buy, so no sale can lift
        # him whatever his free count is; his missing reading alone does
        # not keep the vendor.
        free = {name: slots for name, slots in FREE.items() if name != "Dune"}
        self.assertTrue(te.bank_first(WHY, SELLABLE, BANK_ROUTED, free))

    def test_an_errand_that_is_not_for_bag_room_never_banks_first(self):
        self.assertFalse(te.bank_first("gear in the post", SELLABLE, BANK_ROUTED, FREE))

    def test_the_call_without_free_slots_keeps_the_old_answer(self):
        # Callers that cannot read free slots keep the zero-sum rule
        # exactly: any sellable stack at all keeps the vendor, none banks.
        self.assertFalse(te.bank_first(WHY, SELLABLE, BANK_ROUTED))
        self.assertTrue(te.bank_first(WHY, {name: 0 for name in SELLABLE}, BANK_ROUTED))


class TheBankRouteFollowsTheSameJudgement(unittest.TestCase):
    def test_the_route_aims_at_the_banker_for_the_hand_worked_family(self):
        kind, spot, _line = te.bank_route(
            WHY,
            SELLABLE,
            BANK_ROUTED,
            CAMP,
            bankers(CITY),
            None,
            HEAD,
            hub_has_banker=False,
            free_slots=FREE,
        )
        self.assertEqual(te.ROUTE_BANKER, kind)
        self.assertEqual(CITY["x"], spot["x"])

    def test_the_route_stands_down_when_the_vendor_can_lift_a_member(self):
        # Same shape as the choice test: every floor member can be lifted,
        # so the route stays the vendor.
        sellable = {"Birch": 5, "Cedar": 4}
        free = {"Birch": 2, "Cedar": 0}
        kind, spot, _line = te.bank_route(
            WHY,
            sellable,
            BANK_ROUTED,
            CAMP,
            bankers(CITY),
            None,
            HEAD,
            hub_has_banker=False,
            free_slots=free,
        )
        self.assertEqual("", kind)
        self.assertEqual({}, spot)

    def test_the_old_route_stands_down_without_his_deposit(self):
        # The original fixture. Birch lifts; Cedar, Dune and Elm do not.
        # No deposit for those three, so the vendor stays, including when
        # the only counted deposit is Birch's.
        sellable = dict(SELLABLE, Birch=5)
        for deposits in (None, {"Birch": 4}):
            kind, spot, _line = te.bank_route(
                WHY,
                sellable,
                BANK_ROUTED,
                CAMP,
                bankers(CITY),
                None,
                HEAD,
                hub_has_banker=False,
                free_slots=FREE,
                deposits=deposits,
            )
            self.assertEqual("", kind)
            self.assertEqual({}, spot)


class TheFloorIsTheTownRunFloor(unittest.TestCase):
    def test_the_errands_floor_is_bag_pressures_town_run_floor(self):
        self.assertEqual(bag_pressure.TOWN_RUN_FREE_SLOTS, te.FLOOR_FREE_SLOTS)


if __name__ == "__main__":
    unittest.main()
