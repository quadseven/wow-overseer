"""A raid order's wait for bag room outlives a bridge restart (#2571).

The bridge's own raid order waits up to 45 minutes for a member at the bag
floor. The clock lived in the process alone, so a restart inside the wait
began the 45 minutes again.
"""

from __future__ import annotations

import types
import unittest
from unittest import mock

import bag_pressure
import spirerun
from _stub_modules import PYMYSQL, fresh_import
from test_bag_floor_why_memo import MINUTE, NOW, Now, Store

NAMES = ["Oak", "Ash", "Elm"]
FULL = {"Oak": 1, "Ash": 10, "Elm": 10}
ROOM = {"Oak": 9, "Ash": 10, "Elm": 10}
CEILING = bag_pressure.CAMPAIGN_RESUME_CEILING_SECONDS


class TheRaidBagWaitOutlivesARestart(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        discord = types.ModuleType("discord")
        discord.Client = object
        cls.bridge = fresh_import("bridge", discord=discord, pymysql=PYMYSQL)

    def setUp(self):
        self.store = Store()
        self.addCleanup(self.store.db.close)
        self.wall, self.mono, self.free = NOW, 50_000.0, FULL
        clock = types.SimpleNamespace(
            time=lambda: self.wall, monotonic=lambda: self.mono
        )
        for name, value in (
            ("_connect", lambda: self.store),
            ("_MEMO_WRITER", Now),
            ("time", clock),
            ("_fetch_free_slots", lambda names: self.free),
            ("_campaign_bags", lambda names, free, stuck_of: (free, ())),
        ):
            patcher = mock.patch.object(self.bridge, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.forget()

    def forget(self):
        dict.clear(self.bridge._RAID_BAG_WAIT_SINCE)

    def later(self, seconds):
        self.wall += seconds
        self.mono += seconds

    def waits(self, names=NAMES):
        return bool(self.bridge._raid_bag_wait(names, "raid:ubrs", spirerun.SOURCE))

    def restart(self, after=0.0):
        """The process's memory and its monotonic clock are gone; the store stays."""
        self.wall += after
        self.mono = 7.0
        self.forget()
        self.bridge._RAID_BAG_WAIT_SINCE.restore()

    def test_the_order_starts_45_minutes_after_the_first_wait(self):
        self.assertTrue(self.waits())
        self.later(30 * MINUTE)
        self.assertTrue(self.waits())
        self.restart(after=MINUTE)
        self.later(CEILING - 32 * MINUTE)
        self.assertTrue(self.waits())
        self.later(MINUTE)
        self.assertFalse(self.waits())

    def test_a_restart_as_the_wait_ends_does_not_begin_it_again(self):
        self.assertTrue(self.waits())
        self.later(CEILING - MINUTE)
        self.restart(after=2 * MINUTE)
        self.assertFalse(self.waits())

    def test_the_order_that_went_leaves_no_clock_behind(self):
        self.waits()
        self.later(CEILING)
        self.assertFalse(self.waits())
        self.restart()
        self.assertEqual({}, dict(self.bridge._RAID_BAG_WAIT_SINCE))

    def test_bag_room_ends_the_wait_in_the_store_too(self):
        self.waits()
        self.free = ROOM
        self.assertFalse(self.waits())
        self.restart()
        self.assertEqual({}, dict(self.bridge._RAID_BAG_WAIT_SINCE))

    def test_one_wait_is_written_once(self):
        for _pass in range(3):
            self.waits()
            self.later(MINUTE)
        self.assertEqual(1, self.store.writes)

    def test_the_order_of_the_names_does_not_matter(self):
        self.waits()
        self.restart(after=CEILING)
        self.assertFalse(self.waits(names=NAMES[::-1]))


if __name__ == "__main__":
    unittest.main()
