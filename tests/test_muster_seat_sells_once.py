"""A raid seat that musters with full bags makes one sale trip (#4874).

A waiting Molten Core muster holds its forty as called, and the jobs pass starts
no step for a called seat. So a seat that came out of a dungeon full went to the
raid's door full. It now walks once to a vendor close by, on the door's
continent. The raid's own call goes first and its start waits for nobody.
Names, guids and places are invented.
"""

import time
import unittest
from unittest import mock

import guildjobs
import raidmuster
from test_guild_seat_bags import BANKER, SEAT, carried, seat
from test_guildsocial_bridge import bridge
from test_raidmuster import MC_DOOR
from test_raidmuster import seat as muster_seat

SELL = guildjobs.SEAT_SELL_ACTION
DOOR = (0, 0.0, 0.0)


def vendor(spawn, x, y=0.0, map_id=0):
    return guildjobs.Spot(
        kind="creature", spawn=spawn, map_id=map_id, x=x, y=y, name="Vendor %d" % spawn
    )


def full(**over):
    base = dict(
        plan_sales=tuple(carried(i, entry=4100 + i, sell_price=40) for i in (1, 2, 3)),
        banker=BANKER,
        raid_called=True,
        map_id=0,
        x=3000.0,
        y=0.0,
    )
    return seat(**{**base, **over})


def muster(vendors=(vendor(1, 2800.0),), sellers=(SEAT,), minutes=30.0):
    return guildjobs.Muster(frozenset(sellers), DOOR, minutes, tuple(vendors))


def trips(m=None, q=None, *recent):
    return guildjobs.muster_sale_steps(
        [m or full()], [q or muster()], None, recent, 20000
    )


def walked(minutes, status="unchanged", reason=""):
    return guildjobs.Recent(
        SEAT, SELL, minutes, status=status, walk=True, reason=reason
    )


class TheTrip(unittest.TestCase):
    def test_a_full_seat_walks_to_the_vendor_close_by_and_sells(self):
        (step,) = trips()
        self.assertEqual((step.holder, step.action), (SEAT, SELL))
        self.assertTrue(step.walk.command.startswith("walk-to-spawn creature:1"))
        self.assertEqual([r.command for r in step.rows], ["guid:1", "guid:2", "guid:3"])

    def test_the_nearest_of_two_vendors(self):
        (step,) = trips(q=muster((vendor(1, 2500.0), vendor(2, 2900.0))))
        self.assertIn("creature:2", step.walk.command)

    def test_who_makes_none(self):
        for why, m in {
            "room enough": full(free_slots=8),
            "too little to sell": full(plan_sales=(carried(1, sell_price=40),)),
            "in a fight": full(in_combat=True),
            "in the air": full(flying=True),
            "dead": full(alive=False),
            "on another continent": full(map_id=1),
            "of a family": full(role=guildjobs.FAMILY),
        }.items():
            with self.subTest(why):
                self.assertEqual(trips(m), ())

    def test_a_seat_the_muster_does_not_let_go(self):
        self.assertEqual(trips(q=muster(sellers=())), ())


class HowFar(unittest.TestCase):
    def test_a_vendor_too_far_off_is_no_trip(self):
        self.assertEqual(trips(q=muster((vendor(1, 2199.0),))), ())
        self.assertEqual(len(trips(q=muster((vendor(1, 2201.0),)))), 1)

    def test_a_vendor_that_leads_away_from_the_door_is_no_trip(self):
        self.assertEqual(trips(q=muster((vendor(1, 3501.0),))), ())
        self.assertEqual(len(trips(q=muster((vendor(1, 3499.0),)))), 1)

    def test_a_vendor_on_another_continent_is_none(self):
        self.assertEqual(trips(q=muster((vendor(1, 2900.0, map_id=1),))), ())


class OnlyOnce(unittest.TestCase):
    def test_a_trip_of_this_muster_was_the_one(self):
        for status in ("applied", "unchanged"):
            with self.subTest(status):
                self.assertEqual(trips(None, None, walked(20, status)), ())

    def test_a_trip_from_before_the_muster_does_not_count(self):
        self.assertEqual(len(trips(None, None, walked(40))), 1)

    def test_a_walk_refused_for_the_moment_was_no_trip(self):
        reason = "character is in combat"
        self.assertIn(reason, guildjobs.PASSING_SALE_REASONS)
        self.assertEqual(len(trips(None, None, walked(5, "error", reason))), 1)

    def test_a_walk_under_way_is_not_cut_across(self):
        self.assertEqual(trips(None, None, walked(3, "verifying")), ())


class TheWholePass(unittest.TestCase):
    def test_the_trip_stands_beside_the_steps_of_the_uncalled(self):
        result = guildjobs.plan([full()], busy={SEAT}, musters=(muster(),))
        self.assertEqual([s.action for s in result.muster_sales], [SELL])
        self.assertEqual(result.steps, ())

    def test_a_pass_that_names_no_rows_and_no_cap_still_plans_the_trip(self):
        (step,) = guildjobs.plan([full()], musters=(muster(),)).muster_sales
        self.assertEqual((step.holder, len(step.rows)), (SEAT, 3))

    def test_without_a_muster_nothing_changes(self):
        self.assertEqual(guildjobs.plan([full()], busy={SEAT}).muster_sales, ())


class WhomTheMusterLetsGo(unittest.TestCase):
    def test_not_the_head_its_family_or_who_hearths(self):
        decision = raidmuster.Decision(
            ready=False,
            why="waits",
            here=("Head", "Kin", "Pebblo", "Mossa"),
            on_the_way=("Fern",),
            hearths=("Mossa",),
        )
        self.assertEqual(raidmuster.may_sell(decision, "Head", ("Kin",)), {"Pebblo"})

    def test_nobody_once_the_order_may_start(self):
        decision = raidmuster.Decision(ready=True, why="", here=("Pebblo",))
        self.assertEqual(raidmuster.may_sell(decision), frozenset())

    def test_a_seat_inside_an_instance_is_not_here(self):
        seats = [
            muster_seat("Pebblo"),
            muster_seat("Mossa", in_run=True),
            muster_seat("Fern", map_id=329),
        ]
        decision = raidmuster.evaluate("Oak", "moltencore", seats, MC_DOOR, 0.0)
        self.assertEqual(raidmuster.may_sell(decision), {"Pebblo"})


class WhatTheBridgeHandsOver(unittest.TestCase):
    def musters(self, age=0.0, clickers=()):
        entry = (frozenset({"Pebblo", "Mossa"}), MC_DOOR, 600.0, time.monotonic() - age)
        with (
            mock.patch.dict(bridge._RAID_MUSTER_SALES, {"oak": entry}, clear=True),
            mock.patch.dict(
                bridge._RAID_STONE_HELD, {"oak": set(clickers)}, clear=True
            ),
            mock.patch.object(bridge, "_fetch_vendor_spots", return_value=()),
        ):
            return bridge._raid_musters()

    def test_the_waiting_muster_without_its_clickers(self):
        (found,) = self.musters(clickers=("Mossa",))
        self.assertEqual(found.sellers, {"Pebblo"})
        self.assertAlmostEqual(found.minutes, 10.0, places=1)

    def test_a_muster_nobody_looks_at_any_more_lets_nobody_go(self):
        self.assertEqual(self.musters(age=raidmuster.STALE_SECONDS + 1), ())

    def test_the_order_that_starts_forgets_it(self):
        with (
            mock.patch.dict(bridge._RAID_MUSTER_SALES, {"oak": ()}, clear=True),
            mock.patch.object(bridge, "_memo_delete"),
        ):
            bridge._raid_muster_clear("oak", "moltencore")
            self.assertEqual(bridge._RAID_MUSTER_SALES, {})


if __name__ == "__main__":
    unittest.main()
