"""Why a member at the bag floor stands there outlives a bridge restart (#4485).

The reason lived in the process alone, so after every deploy a hold with
hours behind it was explained as unread by a vendor pass until its family's
next vendor pass ended. The reason is kept in the memo store the way the
sale counts already are: a write only when the sentence changes, a delete
when the member leaves the floor, one read at the start.
"""

from __future__ import annotations

import sqlite3
import types
import unittest
from unittest import mock

import bag_pressure
from _stub_modules import PYMYSQL, fresh_import

GROG = "Grog"
# bag_pressure.floor_reason's sentence for a member with something to sell,
# spelled out so this test does not pass by building the sentence the same
# way twice: the vendor pass below counts 13 stacks for Grog.
THE_REASON = "Grog carries 13 stack(s) a vendor will buy"
NOTHING = "Grog carries nothing a vendor will buy, and no carried item was read"
# Any wall time will do; the ages below are measured from it.
NOW = 1_000_000.0
MINUTE = 60.0


class Store:
    """The memo table over SQLite, with MySQL's upsert translated."""

    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.execute(
            "CREATE TABLE overseer_bridge_memo (kind, subject, value, since, "
            "expires, PRIMARY KEY (kind, subject))"
        )
        self.writes = 0
        self.deletes = 0
        self.rows = []

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def cursor(self):
        return self

    def execute(self, sql, params=()):
        if sql.startswith("INSERT INTO"):
            self.writes += 1
            sql = sql.split(" ON DUPLICATE KEY")[0].replace(
                "INSERT INTO", "INSERT OR REPLACE INTO"
            )
        elif sql.startswith("DELETE FROM overseer_bridge_memo WHERE kind"):
            self.deletes += 1
        self.rows = self.db.execute(sql.replace("%s", "?"), params).fetchall()

    def fetchall(self):
        return [dict(row) for row in self.rows]


class Now:
    """The memo writer without its thread: a job runs when it is handed in."""

    @staticmethod
    def submit(job, *args):
        job(*args)


class TheFloorReasonOutlivesARestart(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        discord = types.ModuleType("discord")
        discord.Client = object
        cls.bridge = fresh_import("bridge", discord=discord, pymysql=PYMYSQL)

    def setUp(self):
        self.store = Store()
        self.addCleanup(self.store.db.close)
        self.wall = NOW
        clock = types.SimpleNamespace(time=lambda: self.wall, monotonic=lambda: 50.0)
        for name, value in (
            ("_connect", lambda: self.store),
            ("_MEMO_WRITER", Now),
            ("time", clock),
            ("_BAG_FLOOR_WHY", {}),
            ("_FLOOR_WHY_STORED", {}),
        ):
            patcher = mock.patch.object(self.bridge, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def hold_grog(self):
        """A hold at the floor, ten seconds old on the patched clock."""
        self.bridge._BAG_HOLD[(GROG,)] = bag_pressure.BagHoldProgress(
            best=((GROG, 0),), since=40.0, seen=50.0, released=False
        )

    def note(self, sellable=13):
        """The vendor pass reads Grog at the floor with `sellable` stacks."""
        self.bridge._note_bag_floor([GROG], {GROG: 0}, [], {GROG: sellable})

    def restart(self, after=0.0):
        """The process's memory is gone; the store stays."""
        self.wall += after
        self.bridge._BAG_FLOOR_WHY.clear()
        self.bridge._FLOOR_WHY_STORED.clear()
        self.bridge._restore_floor_whys()
        return dict(self.bridge._BAG_FLOOR_WHY)

    def test_the_true_reason_comes_back_and_is_the_one_shown(self):
        self.hold_grog()
        self.note()
        self.assertEqual({GROG: THE_REASON}, self.restart(after=2 * MINUTE))
        shown = self.bridge._bag_hold_why([GROG])
        self.assertIn(THE_REASON, shown)
        self.assertNotIn("have not been read by a vendor pass", shown)

    def test_a_member_with_nothing_to_sell_keeps_that_reason(self):
        self.hold_grog()
        self.note(sellable=0)
        self.assertEqual({GROG: NOTHING}, self.restart(after=2 * MINUTE))
        self.assertIn(NOTHING, self.bridge._bag_hold_why([GROG]))

    def test_the_reason_of_a_member_who_left_the_floor_is_gone(self):
        self.note()
        self.wall += MINUTE
        self.bridge._note_bag_floor([GROG], {GROG: 8}, [], {GROG: 0})
        self.assertEqual({}, self.bridge._BAG_FLOOR_WHY)
        self.assertEqual({}, self.bridge._FLOOR_WHY_STORED)
        self.assertEqual({}, self.bridge._memo_read("bag_floor_why"))
        self.assertEqual(1, self.store.writes)
        self.assertEqual(1, self.store.deletes)

    def test_a_member_who_was_never_at_the_floor_writes_nothing(self):
        """A pass over members with room touches the store for none of them,
        however many passes read them: a delete for a member the store never
        gave back is a write for nothing."""
        for _ in range(2):
            self.bridge._note_bag_floor([GROG], {GROG: 8}, [], {GROG: 0})
        self.assertEqual({}, self.bridge._BAG_FLOOR_WHY)
        self.assertEqual({}, self.bridge._FLOOR_WHY_STORED)
        self.assertEqual(0, self.store.writes)
        self.assertEqual(0, self.store.deletes)

    def test_a_second_pass_over_a_left_member_sends_no_second_delete(self):
        self.note()
        self.wall += MINUTE
        self.bridge._note_bag_floor([GROG], {GROG: 8}, [], {GROG: 0})
        self.bridge._note_bag_floor([GROG], {GROG: 8}, [], {GROG: 0})
        self.assertEqual(1, self.store.deletes)

    def test_a_reason_deleted_before_the_restart_stays_gone(self):
        self.note()
        self.wall += MINUTE
        self.bridge._note_bag_floor([GROG], {GROG: 8}, [], {GROG: 0})
        self.assertEqual({}, self.restart())

    def test_an_unchanged_reason_is_stored_again_only_after_ten_minutes(self):
        self.note()
        self.wall += 5 * MINUTE
        self.note()
        self.assertEqual(1, self.store.writes)
        self.wall += 5 * MINUTE
        self.note()
        self.assertEqual(2, self.store.writes)
        # 55 minutes after the second write, 65 after the first.
        self.assertEqual({GROG: THE_REASON}, self.restart(after=55 * MINUTE))

    def test_a_reason_older_than_an_hour_does_not_come_back(self):
        """The hour is the change's own bound; the store's read enforces it by
        the row's `expires`, which is why the bridge's own SQL runs here."""
        self.note()
        self.assertEqual({}, self.restart(after=61 * MINUTE))

    def test_a_restored_reason_keeps_its_own_time(self):
        """A chain of restarts does not make an old reason young again."""
        self.note()
        self.restart(after=40 * MINUTE)
        self.assertEqual({}, self.restart(after=40 * MINUTE))

    def test_a_reconnect_does_not_undo_a_newer_reading(self):
        """on_ready runs the restore again in a live process."""
        self.note()
        self.wall += MINUTE
        self.note(sellable=5)
        self.assertEqual(2, self.store.writes)
        self.bridge._restore_floor_whys()
        self.assertEqual(
            {GROG: "Grog carries 5 stack(s) a vendor will buy"},
            self.bridge._BAG_FLOOR_WHY,
        )

    def test_a_store_that_cannot_be_read_is_said_and_the_start_goes_on(self):
        self.note()
        gone = PYMYSQL.err.ProgrammingError(1146, "Table doesn't exist")
        with (
            mock.patch.object(self.bridge, "_connect", side_effect=gone),
            self.assertLogs(self.bridge.log, "ERROR"),
        ):
            self.assertEqual({}, self.restart())

    def test_a_row_that_is_no_reason_is_said_and_deleted(self):
        for value in ("true", "123", "-1", "null", "1.5", '""'):
            with self.subTest(value=value):
                self.store.db.execute(
                    "INSERT OR REPLACE INTO overseer_bridge_memo VALUES "
                    "('bag_floor_why', 'Grog', ?, ?, ?)",
                    (value, self.wall, self.wall + MINUTE),
                )
                with self.assertLogs(self.bridge.log, "ERROR"):
                    self.assertEqual({}, self.restart())
                self.assertEqual({}, self.bridge._memo_read("bag_floor_why"))


if __name__ == "__main__":
    unittest.main()
