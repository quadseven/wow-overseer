"""A raid seat that wears no bag at all is read for a bag before the others (#3731).

The bag pass reads twelve members in turn over every guild. A seat with only
its backpack is full after sixteen stacks, and its turn came once in hours.
"""

import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest import mock

import guildbags
import guildjobs
import guildroute
from test_guildjobs import member


def raider(name, **changes):
    facts = dict(role=guildjobs.RAIDER, level=60, money=90000, free_slots=0)
    return member(name, **{**facts, "bag_slots": 40, **changes})


def bagless(name, **changes):
    return raider(name, bag_slots=guildjobs.BACKPACK_SLOTS, **changes)


CROWD = [raider("Ab%s" % chr(97 + i)) for i in range(20)]


class WhoIsReadFirst(unittest.TestCase):
    def reads(self, members, offset=0, limit=12):
        return guildbags.reads(members, offset, limit)

    def test_a_seat_without_a_bag_is_read_in_every_pass(self):
        crowd = CROWD + [bagless("Zed")]
        offset = 0
        for _ in range(4):
            chosen, offset = self.reads(crowd, offset)
            self.assertEqual(chosen[0], "Zed")
            self.assertEqual(len(chosen), 12)

    def test_the_others_still_all_get_their_turn(self):
        seen, offset = set(), 0
        for _ in range(3):
            chosen, offset = self.reads(CROWD + [bagless("Zed")], offset)
            seen.update(chosen)
        self.assertEqual(seen, {m.name for m in CROWD} | {"Zed"})

    def test_many_seats_without_a_bag_take_at_most_half_the_reads(self):
        many = [bagless("Zed%s" % chr(97 + i)) for i in range(15)]
        chosen, _ = self.reads(CROWD + many)
        self.assertEqual(len(chosen), 12)
        self.assertEqual(len([n for n in chosen[:6] if n.startswith("Zed")]), 6)
        self.assertEqual(len([n for n in chosen if n.startswith("Ab")]), 6)

    def test_only_a_raid_seat_short_of_room_goes_first(self):
        for other in (
            bagless("Zed", role=guildjobs.MAINTENANCE),
            bagless("Zed", free_slots=9),
            raider("Zed"),
            replace(raider("Zed"), bag_slots=None),
        ):
            self.assertNotIn("Zed", self.reads(CROWD + [other])[0])


class TheBridgeAsksIt(unittest.IsolatedAsyncioTestCase):
    async def steps(self, members, offers):
        from test_guildsocial_bridge import bridge

        with (
            mock.patch.object(bridge, "_fetch_bag_state", return_value=[]) as read,
            mock.patch.object(bridge, "_fetch_backpack_used", return_value={}),
            mock.patch.object(bridge, "_fetch_bag_vendors", return_value=offers),
        ):
            steps = await bridge.Bridge._job_bag_steps(
                SimpleNamespace(), members, (), set(), guildroute.FAR_WALK_YARDS
            )
        return steps, read.call_args.args[0]

    async def test_it_is_sent_to_the_vendor_in_the_first_pass(self):
        offer = dict(
            entry=900001,
            name="Vendor",
            map_id=0,
            yards=40,
            item=4496,
            item_name="Pouch",
            slots=8,
            price=2500,
        )
        steps, asked = await self.steps(CROWD + [bagless("Zed")], [offer])
        self.assertIn("Zed", asked)
        self.assertIn("walk-to-vendor item:4496", steps["Zed"].step.walk.command)

    async def test_the_log_names_it_when_no_vendor_is_in_reach(self):
        with self.assertLogs("wow-overseer", "INFO") as logs:
            await self.steps(
                [bagless(n) for n in ("Za", "Zb", "Zc", "Zd", "Ze", "Zed")], []
            )
        said = [line for line in logs.output if "Zed" in line]
        self.assertEqual(len(said), 1)
        self.assertIn("no vendor within", said[0])

    async def test_the_log_names_it_when_its_purse_is_too_small(self):
        offer = dict(
            entry=900001,
            name="Vendor",
            map_id=0,
            yards=3,
            item=4496,
            item_name="Pouch",
            slots=8,
            price=2500,
        )
        poor = [bagless(n, money=1) for n in ("Za", "Zb", "Zc", "Zd", "Ze", "Zed")]
        with self.assertLogs("wow-overseer", "INFO") as logs:
            steps, _ = await self.steps(poor, [offer])
        self.assertEqual(steps, {})
        self.assertEqual(len([line for line in logs.output if "Zed" in line]), 1)


if __name__ == "__main__":
    unittest.main()
