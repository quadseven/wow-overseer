"""A stand-in guest with full bags is the last choice, and a seated one sells (#2117).

The dungeon door asks a guest for the same free slots as a family member, and no
pass looked after a guest's bags: the family's passes leave a guest out, the
guild's count it as busy. So a guest with full bags kept the whole family out.
Names, guids and places are invented.
"""

import asyncio
import types
import unittest
from unittest import mock

import bag_pressure
import followhold
import guildjobs
import standin
from test_guildsocial_bridge import bridge
from test_muster_seat_sells_once import SELL, full, vendor, walked
from test_guild_seat_bags import SEAT
from test_standin import MAGE, WARLOCK, facts, lock_facts, member, seated

FLOOR = bag_pressure.TOWN_RUN_FREE_SLOTS


class WhoIsSeated(unittest.TestCase):
    def setUp(self):
        self.first = member("Zappy", 20, MAGE)
        self.second = member("Locky", 21, WARLOCK)

    def seat(self, **room):
        found = standin.step(facts(candidates=(self.first, self.second), bag_room=room))
        return found.seat.in_name

    def test_a_guest_at_the_door_s_floor_makes_way_for_one_with_room(self):
        best = self.seat()
        other = {"Zappy": "Locky", "Locky": "Zappy"}[best]
        self.assertEqual(other, self.seat(**{best: FLOOR, other: FLOOR + 1}))
        self.assertEqual(best, self.seat(**{best: FLOOR + 1, other: 16}))

    def test_with_nobody_else_a_full_guest_is_still_seated(self):
        self.assertEqual(self.seat(), self.seat(Zappy=0, Locky=0))
        only = standin.step(facts(candidates=(self.first,), bag_room={"Zappy": 0}))
        self.assertEqual("Zappy", only.seat.in_name)

    def test_bags_that_were_not_read_count_as_room(self):
        best = self.seat()
        other = {"Zappy": "Locky", "Locky": "Zappy"}[best]
        self.assertEqual(best, self.seat(**{other: 16}))

    def test_a_seated_guest_does_not_lose_the_seat_over_its_bags(self):
        step = standin.step(
            facts(candidates=(self.second,), current=seated(), bag_room={"Locky": 0})
        )
        self.assertEqual(standin.KEEP, step.action)


class WhoIsAsked(unittest.TestCase):
    """bridge._standin_guest_sales: one Muster per guest beside its family."""

    def sales(self, guests=(SEAT,), held=(), at=None):
        rows = {"Grug": standin.Seat("Grug", "Og", SEAT, "dps", "crafts")}
        place = {"map_id": 0, "pos_x": 10.0, "pos_y": 20.0} if at is None else at
        with (
            mock.patch.object(bridge, "_STANDIN_GUESTS", frozenset(guests)),
            mock.patch.object(bridge, "_fetch_standin_rows", return_value=rows),
            mock.patch.object(
                bridge,
                "_fetch_positions",
                return_value={"Grug": place} if place else {},
            ),
            mock.patch.object(bridge, "_fetch_vendor_spots", return_value=()),
        ):
            return bridge._standin_guest_sales(frozenset(held))

    def test_a_seated_guest_with_its_family_s_head_as_the_place(self):
        (found,) = self.sales()
        self.assertEqual({SEAT}, found.sellers)
        self.assertEqual((0, 10.0, 20.0), found.door)
        self.assertEqual(guildjobs.GUEST_SALE_EVERY, found.minutes)
        self.assertEqual(guildjobs.GUEST_SALE_RETRY, found.retry)
        self.assertEqual(FLOOR + 1, found.below)

    def test_a_failed_read_asks_nobody_and_costs_no_pass(self):
        broken = bridge.pymysql.err.OperationalError(2013, "lost")
        with (
            mock.patch.object(bridge, "_STANDIN_GUESTS", frozenset({SEAT})),
            mock.patch.object(bridge, "_fetch_standin_rows", side_effect=broken),
            mock.patch.object(bridge.log, "exception"),
        ):
            self.assertEqual((), bridge._standin_guest_sales(frozenset()))

    def test_not_one_another_order_holds(self):
        self.assertEqual((), self.sales(held=(SEAT,)))

    def test_not_with_the_head_unread_or_no_guest(self):
        self.assertEqual((), self.sales(at={}))
        self.assertEqual((), self.sales(guests=()))


class TheTrip(unittest.TestCase):
    def trips(self, m, *recent):
        beside = guildjobs.Muster(
            frozenset({SEAT}),
            (0, 0.0, 0.0),
            guildjobs.GUEST_SALE_EVERY,
            (vendor(1, 300.0),),
            FLOOR + 1,
            guildjobs.GUEST_SALE_RETRY,
        )
        return guildjobs.plan(
            [m], busy={SEAT}, recent=recent, musters=(beside,)
        ).muster_sales

    def guest(self, **over):
        return full(**{"raid_called": False, "x": 5.0, "free_slots": 0, **over})

    def test_a_full_guest_sells_at_the_vendor_beside_its_family(self):
        (step,) = self.trips(self.guest())
        self.assertEqual((SEAT, SELL), (step.holder, step.action))

    def test_a_guest_that_keeps_no_door_shut_stays_with_its_family(self):
        self.assertEqual(1, len(self.trips(self.guest(free_slots=FLOOR))))
        self.assertEqual((), self.trips(self.guest(free_slots=FLOOR + 1)))

    def test_a_guest_that_follows_takes_the_walk_a_follower_may_take(self):
        """The world lets a grouped follower walk to any vendor that buys, at one
        free slot or none, and to no vendor by name."""
        (step,) = self.trips(self.guest(follows=True))
        self.assertTrue(followhold.passes_following(step.walk.command, sale=True))
        self.assertEqual("walk-to-vendor any", step.walk.command)
        (alone,) = self.trips(self.guest())
        self.assertFalse(followhold.is_sale_walk(alone.walk.command))

    def test_a_guest_that_follows_with_more_room_is_not_asked_in_vain(self):
        for free, asked in ((0, 1), (1, 1), (2, 0)):
            with self.subTest(free=free):
                m = self.guest(follows=True, free_slots=free)
                self.assertEqual(asked, len(self.trips(m)))

    def test_a_guest_that_follows_stays_when_no_vendor_is_near(self):
        self.assertEqual((), self.trips(self.guest(follows=True, x=9000.0)))

    def test_not_twice_in_one_spell_and_not_from_inside_a_dungeon(self):
        soon = walked(guildjobs.GUEST_SALE_EVERY - 1, "applied")
        later = walked(guildjobs.GUEST_SALE_EVERY + 1, "applied")
        self.assertEqual((), self.trips(self.guest(), soon))
        self.assertEqual(1, len(self.trips(self.guest(), later)))
        self.assertEqual((), self.trips(self.guest(map_id=329)))

    def test_a_trip_that_did_not_arrive_counts_for_a_shorter_spell(self):
        """It says where the guest stood, and the guest moves with its family."""
        retry = guildjobs.GUEST_SALE_RETRY
        self.assertLess(retry, guildjobs.GUEST_SALE_EVERY)
        for status in ("unchanged", "error"):
            with self.subTest(status=status):
                self.assertEqual(
                    (), self.trips(self.guest(), walked(retry - 1, status))
                )
                self.assertEqual(
                    1, len(self.trips(self.guest(), walked(retry + 1, status)))
                )
        arrived = walked(retry + 1, "applied")
        self.assertEqual((), self.trips(self.guest(), arrived))
        self.assertEqual(
            (), self.trips(self.guest(), arrived, walked(retry + 1, "unchanged"))
        )


class TheTripStarts(unittest.TestCase):
    """The start leaves out who is in a guild run, and a guest counts as one."""

    def started(self, guests):
        ran = []

        class Pass:
            _guild_run_names = {SEAT, "Mossa"}
            _job_steps = {}
            _mail_walk_tasks = set()

            def _mail_walk_task_done(self, task):
                self._mail_walk_tasks.discard(task)

            async def _run_job_step(self, step, cap):
                ran.append(step.holder)

        def step(name):
            walk = types.SimpleNamespace(command="walk-to-spawn creature:1")
            return types.SimpleNamespace(holder=name, action=SELL, walk=walk)

        async def run():
            owner = Pass()
            plan = types.SimpleNamespace(steps=(step(SEAT), step("Mossa")))
            with (
                mock.patch.object(bridge, "_errand_names", return_value=set()),
                mock.patch.object(bridge, "_shadow_class_step"),
                mock.patch.object(bridge, "_is_crossing", return_value=False),
            ):
                bridge.Bridge._start_guild_job_steps(
                    owner, plan, 0.0, 20000, True, guests
                )
                await asyncio.gather(*owner._mail_walk_tasks)

        asyncio.run(run())
        return ran

    def test_only_the_guest_that_sells(self):
        self.assertEqual([SEAT], self.started(frozenset({SEAT})))
        self.assertEqual([], self.started(frozenset()))


class TheLockGoesFirst(unittest.TestCase):
    def test_who_opens_the_door_is_seated_with_full_bags_too(self):
        step = standin.step(lock_facts())
        self.assertTrue(step.seat is not None and step.seat.has_guest)
        name = step.seat.in_name
        again = standin.step(lock_facts(bag_room={name: 0}))
        self.assertEqual(name, again.seat.in_name)


if __name__ == "__main__":
    unittest.main()
