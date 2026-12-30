"""The food vendor reads reach every member, also when the bridge restarts.

The rolling window's place was held in memory alone. The bridge restarts
about every hour, after a handful of passes, and each start began at the front
of the guild list again: the members at its end were never read, so nobody
ever sent them to buy food or drink.
"""

from __future__ import annotations

import types
import unittest
from unittest import mock

import guildjobs
from test_activity_interlude_rest import bridge

LIMIT = bridge.GUILD_SUPPLY_READS_PER_PASS
CYCLE = 900
PASSES_A_START = 4


class TheRotationOutlivesARestart(unittest.TestCase):
    def read_in_a_day(self, start_of):
        names = ["m%03d" % n for n in range(110)]
        read, now = set(), 1_700_000_000
        for _restart in range(24):
            offset = start_of(now)
            for _ in range(PASSES_A_START):
                chosen, offset = guildjobs.supply_reads(names, set(), offset, LIMIT)
                read |= set(chosen)
                now += CYCLE
        return len(read), len(names)

    def test_from_the_front_the_end_of_the_list_is_never_read(self):
        read, members = self.read_in_a_day(lambda now: 0)
        self.assertEqual(read, PASSES_A_START * LIMIT)
        self.assertLess(read, members)

    def test_from_the_clock_every_member_is_read(self):
        read, members = self.read_in_a_day(
            lambda now: guildjobs.rotation_start(now, LIMIT, CYCLE)
        )
        self.assertEqual(read, members)

    def test_one_pass_later_starts_one_window_later(self):
        first = guildjobs.rotation_start(9000, 12, 900)
        self.assertEqual(guildjobs.rotation_start(9900, 12, 900), first + 12)

    def test_a_cycle_of_nothing_starts_at_the_front(self):
        self.assertEqual(guildjobs.rotation_start(9000, 12, 0), 0)


class TheBridgeStartsFromTheClock(unittest.IsolatedAsyncioTestCase):
    async def first_offset(self, now):
        seen = []

        def reads(names, looped, offset, limit, healers=()):
            seen.append(offset)
            return [], offset + limit

        me = types.SimpleNamespace()
        with (
            mock.patch.object(bridge.time, "time", return_value=now),
            mock.patch.object(bridge.guildjobs, "supply_reads", reads),
        ):
            offers = bridge.Bridge._job_supply_offers
            await offers(me, [], ())
            await offers(me, [], ())
        return seen

    async def test_a_fresh_bridge_takes_the_clock_and_then_its_own_place(self):
        cycle = bridge.nowstatus.GUILD_JOBS_DEFAULT_CYCLE_SECONDS
        with mock.patch.dict(bridge.os.environ, {}, clear=False):
            bridge.os.environ.pop("GUILD_JOBS_CYCLE_SECONDS", None)
            seen = await self.first_offset(cycle * 7)
        self.assertEqual(seen, [7 * LIMIT, 8 * LIMIT])


if __name__ == "__main__":
    unittest.main()
