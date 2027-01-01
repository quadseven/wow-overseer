"""How long a piece has waited at the bag floor outlives a bridge restart (#4485).

A guildmate's upgrade on a member at the floor goes to a vendor after thirty
minutes. The clock lived in the process alone, and a bridge that restarts
about once an hour started it again each time: on 2026-12-31 two members of
one family held 110 such pieces at no free slot, and the wait was over for
half of an hour at best. The clock is kept in the memo store the way the
floor's reason already is.
"""

from __future__ import annotations

import types
import unittest
from unittest import mock

import lootpolicy
from _stub_modules import PYMYSQL, fresh_import
from test_bag_floor_why_memo import MINUTE, NOW, Now, Store

MULE = "Mule"
OG = "Og"
WAIT = lootpolicy.GUILDMATE_UPGRADE_WAIT_SECONDS


class TheFloorWaitOutlivesARestart(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        discord = types.ModuleType("discord")
        discord.Client = object
        cls.bridge = fresh_import("bridge", discord=discord, pymysql=PYMYSQL)

    def setUp(self):
        self.store = Store()
        self.addCleanup(self.store.db.close)
        self.wall, self.mono = NOW, 50_000.0
        clock = types.SimpleNamespace(
            time=lambda: self.wall, monotonic=lambda: self.mono
        )
        for name, value in (
            ("_connect", lambda: self.store),
            ("_MEMO_WRITER", Now),
            ("time", clock),
            ("_FLOOR_WAIT_SINCE", {}),
            ("_FLOOR_WAIT_STORED", {}),
        ):
            patcher = mock.patch.object(self.bridge, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def later(self, seconds):
        self.wall += seconds
        self.mono += seconds

    def waited(self, guids=(101, 102), holder=MULE, at_floor=True):
        rows = [{"holder": holder, "item_guid": guid} for guid in guids]
        return self.bridge._floor_waited([holder], [holder] if at_floor else [], rows)

    def restart(self, after=0.0):
        """The process's memory and its monotonic clock are gone; the store stays."""
        self.wall += after
        self.mono = 7.0
        self.bridge._FLOOR_WAIT_SINCE.clear()
        self.bridge._FLOOR_WAIT_STORED.clear()
        self.bridge._restore_floor_waits()

    def test_the_wait_goes_on_after_a_restart(self):
        self.waited()
        self.later(20 * MINUTE)
        self.waited()
        self.restart(after=MINUTE)
        self.later(9 * MINUTE)
        self.assertEqual({101: WAIT, 102: WAIT}, self.waited())

    def test_two_restarts_do_not_lose_it_either(self):
        self.waited()
        for _restart in range(2):
            self.later(14 * MINUTE)
            self.waited()
            self.restart(after=MINUTE)
        self.assertEqual({101: WAIT, 102: WAIT}, self.waited())

    def test_a_piece_new_after_the_restart_starts_at_nothing(self):
        self.waited(guids=(101,))
        self.later(20 * MINUTE)
        self.restart()
        self.assertEqual({101: 20 * MINUTE, 102: 0.0}, self.waited())

    def test_a_piece_that_left_the_bags_does_not_come_back(self):
        self.waited()
        self.later(5 * MINUTE)
        self.waited(guids=(101,))
        self.restart()
        self.assertEqual({(MULE, 101)}, set(self.bridge._FLOOR_WAIT_SINCE))

    def test_a_member_that_left_the_floor_has_no_wait_to_restore(self):
        self.waited()
        self.later(5 * MINUTE)
        self.waited(at_floor=False)
        self.assertEqual(1, self.store.deletes)
        self.restart()
        self.assertEqual({}, self.bridge._FLOOR_WAIT_SINCE)

    def test_a_member_with_room_writes_nothing(self):
        self.waited(at_floor=False)
        self.assertEqual((0, 0), (self.store.writes, self.store.deletes))

    def test_unchanged_pieces_are_written_again_only_after_ten_minutes(self):
        self.waited()
        self.later(9 * MINUTE)
        self.waited()
        self.assertEqual(1, self.store.writes)
        self.later(MINUTE)
        self.waited()
        self.assertEqual(2, self.store.writes)

    def test_a_bridge_down_for_over_an_hour_starts_the_wait_again(self):
        self.waited()
        self.restart(after=61 * MINUTE)
        self.assertEqual({}, self.bridge._FLOOR_WAIT_SINCE)

    def test_one_family_leaves_the_other_alone(self):
        self.waited()
        self.waited(guids=(201,), holder=OG)
        self.later(5 * MINUTE)
        self.waited(guids=(201,), holder=OG, at_floor=False)
        self.restart()
        self.assertEqual({(MULE, 101), (MULE, 102)}, set(self.bridge._FLOOR_WAIT_SINCE))

    def test_a_reconnect_keeps_the_clock_this_process_has(self):
        self.waited()
        held = dict(self.bridge._FLOOR_WAIT_SINCE)
        self.later(5 * MINUTE)
        self.bridge._restore_floor_waits()
        self.assertEqual(held, self.bridge._FLOOR_WAIT_SINCE)

    def test_a_row_that_is_no_clock_is_deleted_and_the_rest_come_back(self):
        self.waited()
        for bad in (["x"], {"101": "soon"}, {"x": NOW}, {"101": True}, {}):
            with self.subTest(bad=bad):
                self.bridge._memo_upsert("bag_floor_wait", OG, bad, NOW, NOW + 3600)
                with self.assertLogs("wow-overseer", "ERROR"):
                    self.restart()
                self.assertEqual(
                    {(MULE, 101), (MULE, 102)}, set(self.bridge._FLOOR_WAIT_SINCE)
                )
                self.assertEqual({MULE}, set(self.bridge._memo_read("bag_floor_wait")))

    def test_a_time_in_the_future_counts_as_now(self):
        self.bridge._memo_upsert(
            "bag_floor_wait", MULE, {"101": NOW + 500}, NOW, NOW + 3600
        )
        self.restart()
        self.assertEqual({101: 0.0}, self.waited(guids=(101,)))


if __name__ == "__main__":
    unittest.main()
