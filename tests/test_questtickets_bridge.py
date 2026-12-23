"""The bridge side of the quest filing loop's first wait (#1720)."""

import time
import types
import unittest
from unittest import mock

from test_guildsocial_bridge import bridge

DAY = 86400.0


class DatabaseError(Exception):
    pass


class TheFirstPassWait(unittest.TestCase):
    def patched(self, read):
        return (
            mock.patch.object(
                bridge.pymysql,
                "err",
                types.SimpleNamespace(MySQLError=DatabaseError),
                create=True,
            ),
            mock.patch.object(bridge, "_read_last_quest_tickets_pass", read),
        )

    def test_an_unreadable_pass_time_holds_the_first_pass_a_full_cycle(self):
        # Elder on #1726: a sick database is no proof that no pass ran today.
        def read():
            raise DatabaseError("database unavailable")

        err, reader = self.patched(read)
        with err, reader, self.assertLogs(bridge.log, "ERROR"):
            self.assertEqual(bridge._quest_tickets_first_delay(DAY), DAY)

    def test_no_pass_recorded_waits_only_the_startup(self):
        err, reader = self.patched(lambda: None)
        with err, reader:
            self.assertEqual(bridge._quest_tickets_first_delay(DAY), 300.0)

    def test_a_pass_an_hour_ago_waits_the_rest_of_the_day(self):
        err, reader = self.patched(lambda: time.time() - 3600.0)
        with err, reader:
            delay = bridge._quest_tickets_first_delay(DAY)
        self.assertAlmostEqual(delay, DAY - 3600.0, delta=5.0)


class TheLiftsNamesAreTheBridges(unittest.TestCase):
    """The free's lift reaches into the questers' own memo (#4540): its kind
    and its clock key must be the bridge's own constants, read through the
    bridge's module object, so a rename on either side fails here and not in
    the realm at 02:00."""

    def test_the_lifts_kind_and_clock_key_are_the_bridges(self):
        self.assertEqual(
            bridge.questtickets.QUESTER_MEMO_KIND, bridge.QUESTER_BROKEN_MEMO
        )
        self.assertEqual(
            bridge.questtickets.QUESTER_CLOCK_KEY, bridge.QUESTER_STALL_CLOCK_KEY
        )

    def test_the_freed_read_takes_only_freed_subjects_of_the_ticket_kind(self):
        # The pass-side reader of kind quest_tickets: one memo read, subjects
        # freed_<quest> only. last_pass (the kind's older subject) is no free.
        with mock.patch.object(
            bridge,
            "_memo_read",
            lambda kind: (
                {
                    "freed_4463": (None, 1.0),
                    "last_pass": ({}, 2.0),
                    "freed_banana": ({}, 3.0),
                }
                if kind == bridge.questtickets.MEMO_KIND
                else {}
            ),
        ):
            self.assertEqual(bridge._quester_freed_quests(), frozenset({4463}))


if __name__ == "__main__":
    unittest.main()
