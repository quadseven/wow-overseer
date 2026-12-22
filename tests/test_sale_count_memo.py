"""What a vendor would buy from each member outlives a bridge restart (#4485).

The count lived in the process alone, so after every deploy a stuck hold kept
a member nobody had counted until its family's next vendor pass ended. The
rules below are the ticket's: the count is kept in the memo store with its
time, an old one does not decide, and a fresh reading replaces it.
"""

from __future__ import annotations

import sqlite3
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, fresh_import

NAMES = ["Morwick", "Gorrk"]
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
        self.rows = self.db.execute(sql.replace("%s", "?"), params).fetchall()

    def fetchall(self):
        return [dict(row) for row in self.rows]


class Now:
    """The memo writer without its thread: a job runs when it is handed in."""

    @staticmethod
    def submit(job, *args):
        job(*args)


class ASaleCountOutlivesARestart(unittest.TestCase):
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
            ("_VENDOR_SELLABLE", {}),
            ("_VENDOR_COUNT_STORED", {}),
        ):
            patcher = mock.patch.object(self.bridge, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def count(self, **counts):
        self.bridge._note_vendor_sellable(list(counts), counts)

    def restart(self, after=0.0):
        """The process's memory is gone; the store stays."""
        self.wall += after
        self.bridge._VENDOR_SELLABLE.clear()
        self.bridge._VENDOR_COUNT_STORED.clear()
        self.bridge._restore_vendor_counts()
        return dict(self.bridge._VENDOR_SELLABLE)

    def test_the_counts_come_back_and_none_is_a_count(self):
        self.count(Morwick=0, Gorrk=3)
        self.assertEqual({"Morwick": 0, "Gorrk": 3}, self.restart(after=2 * MINUTE))

    def test_a_member_with_nothing_to_sell_is_let_go_right_after_the_restart(self):
        full = {"Morwick": 0, "Gorrk": 12}
        self.count(Morwick=0, Gorrk=3)
        self.restart(after=2 * MINUTE)
        self.assertEqual(
            frozenset({"Morwick"}), self.bridge._vendor_cannot_relieve(NAMES, full)
        )

    def test_a_count_older_than_an_hour_does_not_come_back(self):
        """The hour is the change's own bound; the store's read enforces it by
        the row's `expires`, which is why the bridge's own SQL runs here."""
        self.count(Morwick=0)
        self.assertEqual({}, self.restart(after=61 * MINUTE))

    def test_the_next_reading_replaces_the_stored_one(self):
        self.count(Morwick=0)
        self.wall += MINUTE
        self.count(Morwick=4)
        self.assertEqual({"Morwick": 4}, self.restart())

    def test_an_unchanged_count_is_stored_again_only_after_ten_minutes(self):
        self.count(Morwick=0)
        self.wall += 5 * MINUTE
        self.count(Morwick=0)
        self.assertEqual(1, self.store.writes)
        self.wall += 5 * MINUTE
        self.count(Morwick=0)
        self.assertEqual(2, self.store.writes)
        # 55 minutes after the second write, 65 after the first.
        self.assertEqual({"Morwick": 0}, self.restart(after=55 * MINUTE))

    def test_a_restored_count_keeps_its_own_time(self):
        """A chain of restarts does not make an old count young again."""
        self.count(Morwick=0)
        self.restart(after=40 * MINUTE)
        self.assertEqual({}, self.restart(after=40 * MINUTE))

    def test_a_reconnect_does_not_undo_a_newer_reading(self):
        """on_ready runs the restore again in a live process."""
        self.count(Morwick=0)
        self.bridge._VENDOR_SELLABLE["Morwick"] = 7
        self.bridge._restore_vendor_counts()
        self.assertEqual({"Morwick": 7}, self.bridge._VENDOR_SELLABLE)

    def test_a_store_that_cannot_be_read_is_said_and_the_start_goes_on(self):
        self.count(Morwick=0)
        gone = PYMYSQL.err.ProgrammingError(1146, "Table doesn't exist")
        with (
            mock.patch.object(self.bridge, "_connect", side_effect=gone),
            self.assertLogs(self.bridge.log, "ERROR"),
        ):
            self.assertEqual({}, self.restart())

    def test_a_row_that_is_no_count_is_said_and_deleted(self):
        for value in ("true", '"2"', "-1", "null", "1.5"):
            with self.subTest(value=value):
                self.store.db.execute(
                    "INSERT OR REPLACE INTO overseer_bridge_memo VALUES "
                    "('vendor_sellable', 'Morwick', ?, ?, ?)",
                    (value, self.wall, self.wall + MINUTE),
                )
                with self.assertLogs(self.bridge.log, "ERROR"):
                    self.assertEqual({}, self.restart())
                self.assertEqual({}, self.bridge._memo_read("vendor_sellable"))


if __name__ == "__main__":
    unittest.main()
