"""The bridge's reads behind townerrand.sale_waits (#4485).

A family held for bag room may go to town after the short cooldown when its
writer would sell a stack, but not again for the stacks its last trip kept.
"""

from __future__ import annotations

import sqlite3
import types
import unittest
from unittest import mock

import townerrand
from _stub_modules import PYMYSQL, fresh_import

NAMES = ["Zug", "Oz"]


class Cursor:
    """The driver's cursor over SQLite, with MySQL's clock words translated."""

    def __init__(self, db):
        self.db, self.row = db, None

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def cursor(self):
        return self

    def execute(self, sql, params=()):
        sql = sql.replace("NOW() - INTERVAL %s SECOND", "10000 - %s")
        self.row = self.db.execute(sql.replace("%s", "?"), params).fetchone()

    def fetchone(self):
        return dict(self.row)


class TheErrandsSales(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        discord = types.ModuleType("discord")
        discord.Client = object
        cls.bridge = fresh_import("bridge", discord=discord, pymysql=PYMYSQL)

    def setUp(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.execute(
            "CREATE TABLE overseer_command (target_name, created_at, kind, status)"
        )
        self.db = db
        self.connect = mock.Mock(return_value=Cursor(db))
        for name, value in (
            ("_connect", self.connect),
            ("_VENDOR_SELLABLE", {}),
            ("_ERRAND_SET_OFF", {}),
        ):
            patcher = mock.patch.object(self.bridge, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def sellable(self, **counts):
        self.bridge._VENDOR_SELLABLE.clear()
        self.bridge._VENDOR_SELLABLE.update(counts)

    def set_off(self, at=1000.0, why=townerrand.BAG_PRESSURE_WHY):
        self.bridge._note_errand_set_off(NAMES, why, at)

    def row(self, at, name="Zug", kind="sell", status="delivered"):
        self.db.execute(
            "INSERT INTO overseer_command VALUES (?, ?, ?, ?)", (name, at, kind, status)
        )

    def waits(self, now=3000.0):
        return self.bridge._errand_sale_waits(NAMES, now)

    def test_one_stack_and_no_known_trip(self):
        self.sellable(Zug=1)
        self.assertTrue(self.waits())
        self.connect.assert_not_called()

    def test_members_not_read_yet_have_nothing_to_sell(self):
        self.assertFalse(self.waits())

    def test_a_trip_that_sold_nothing_waits_until_the_count_grows(self):
        self.sellable(Zug=13)
        self.set_off()
        # Rows that are no sale of this trip: refused, before it, another kind,
        # another family. The trip was 2000 seconds ago on a clock at 10000.
        self.row(9000, status="error")
        self.row(7000)
        self.row(9000, kind="give")
        self.row(9000, name="Grog")
        self.assertFalse(self.waits())
        self.sellable(Zug=13, Oz=1)
        self.assertTrue(self.waits())

    def test_a_trip_that_sold_may_go_again_for_the_rest(self):
        self.sellable(Zug=13)
        self.set_off()
        self.sellable(Zug=5)
        self.row(9000)
        self.assertTrue(self.waits())

    def test_another_errand_leaves_the_last_bag_room_trip_standing(self):
        self.sellable(Zug=13)
        self.set_off()
        self.sellable(Zug=14)
        self.set_off(why="bought gear waits in the mailbox for Zug")
        self.assertEqual(self.bridge._ERRAND_SET_OFF[("Oz", "Zug")], (1000.0, 13))

    def test_a_failed_read_keeps_the_long_cooldown(self):
        self.sellable(Zug=13)
        self.set_off()
        self.connect.side_effect = OSError("down")
        with self.assertLogs(level="ERROR"):
            self.assertFalse(self.waits())


if __name__ == "__main__":
    unittest.main()
