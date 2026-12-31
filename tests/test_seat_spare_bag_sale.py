"""A raid seat sells the empty bag no seat of its guild would wear (#3731).

The handover posts every bag that some seat would wear. What stays behind is
cargo of the smallest size, and the item plan's vendor route never sold a bag.
"""

import unittest
from unittest import mock

import guildbags
import itemplan
import itemplan_vendor
import seatbags
from test_guild_seat_bags import SEAT, extras_for, row
from test_guildbags_handover import bags


class WhatNobodyWouldWear(unittest.TestCase):
    def unwanted(self, *containers, names=None):
        return guildbags.unwanted(names or [c.name for c in containers], containers)

    def guid(self, holder, n=0):
        return holder.carried[n].guid

    def test_a_bag_no_larger_than_any_worn_one_is_unwanted(self):
        abel = bags("Abel", spare=(6,))
        self.assertEqual(
            self.unwanted(abel, bags("Bert", worn=(6, 8, 8, 8))), {self.guid(abel)}
        )

    def test_a_bag_that_somebody_would_swap_for_stays_to_be_posted(self):
        abel = bags("Abel", spare=(8, 6))
        bert = bags("Bert", worn=(6, 8, 8, 8))
        self.assertEqual(self.unwanted(abel, bert), {self.guid(abel, 1)})

    def test_while_one_seat_has_an_empty_place_every_bag_stays(self):
        abel = bags("Abel", spare=(6,))
        self.assertEqual(self.unwanted(abel, bags("Bert", worn=(14, 14, 14))), set())

    def test_a_bag_its_owner_would_wear_stays(self):
        self.assertEqual(self.unwanted(bags("Abel", worn=(6, 6), spare=(6,))), set())

    def test_a_filled_a_bound_and_a_special_bag_stay(self):
        spare = (
            {"slots": 6, "used": 1},
            {"slots": 6, "bound": True},
            {"slots": 6, "general": False},
        )
        self.assertEqual(self.unwanted(bags("Abel", spare=spare)), set())

    def test_a_seat_that_was_not_read_keeps_every_bag(self):
        abel = bags("Abel", spare=(6,))
        self.assertEqual(self.unwanted(abel, names=["Abel", "Bert"]), set())
        self.assertEqual(self.unwanted(), set())


class ThePlanSellsIt(unittest.TestCase):
    def sales(self, **marks):
        rows = [
            row(1, 100, "Sack", sell=250, item_class=itemplan.C_CONTAINER, **marks),
            row(2, 200, "Whistle", sell=40),
        ]
        extras = extras_for(rows)
        extras.templates[100]["container_slots"] = 6
        extras = seatbags.replace(extras, worn_bags={SEAT: (14, 14, 14, 14)})
        plan = seatbags.plan_for([SEAT], "Cave", rows, {SEAT: 2}, extras)
        return {c.guid for c in plan.sales.get(SEAT, ())}

    def test_only_a_bag_marked_unwanted_is_sold(self):
        self.assertEqual(self.sales(), {2})
        self.assertEqual(self.sales(unwanted_bag=False), {2})
        self.assertEqual(self.sales(unwanted_bag=True), {1, 2})

    def test_the_family_route_still_holds_every_bag(self):
        self.assertEqual(itemplan_vendor.HELD_BAG, "a bag is never sold by the route")


class TheBridgeMarksIt(unittest.TestCase):
    def mark(self, names, state, item_class=1):
        from test_guildsocial_bridge import bridge

        rows = [
            dict(holder=n, item_guid=10 + i, item_class=item_class)
            for i, n in enumerate(names)
        ]
        with mock.patch.object(bridge, "_fetch_bag_state", **state) as read:
            bridge._mark_unwanted_bags(rows)
        return [r.get("unwanted_bag") for r in rows], read

    def container(self, holder, guid, slots, slot, bag=0):
        return dict(
            holder=holder, guid=guid, name="Sack", slots=slots, bag=bag, slot=slot,
            used=0, entry=7, subclass=0, instance_flags=0, bonding=0,
        )  # fmt: skip

    def test_every_seat_of_the_guild_is_asked_and_the_bag_is_marked(self):
        guild = next(
            g for g in seatbags.raidteams.GROUPS if SEAT in seatbags.seats_now(g)
        )
        seats = sorted(seatbags.seats_now(guild))
        state = [
            self.container(n, 1000 + 10 * i + s, 8, 19 + s)
            for i, n in enumerate(seats)
            for s in range(4)
        ]
        state.append(self.container(SEAT, 10, 6, 30))
        marks, read = self.mark([SEAT], {"return_value": state})
        self.assertEqual(marks, [True])
        self.assertEqual(set(read.call_args.args[0]), set(seats))

        bare = [r for r in state if r["holder"] != next(n for n in seats if n != SEAT)]
        self.assertEqual(self.mark([SEAT], {"return_value": bare})[0], [None])

    def test_somebody_who_is_no_seat_is_not_read_for(self):
        marks, read = self.mark(["Nobody"], {"return_value": []})
        self.assertEqual(marks, [None])
        read.assert_not_called()

    def test_nothing_is_read_while_nobody_carries_a_bag(self):
        marks, read = self.mark([SEAT], {"return_value": []}, item_class=7)
        self.assertEqual(marks, [None])
        read.assert_not_called()


if __name__ == "__main__":
    unittest.main()
