"""When the queue last sent a family into a dungeon that has not opened (#4500).

The bridge's own query runs over SQLite; only MySQL's clock arithmetic is
translated, to a table that holds seconds.
"""

import sqlite3
import types
import unittest

import campaignqueue
from _stub_modules import PYMYSQL, fresh_import

discord = types.ModuleType("discord")
discord.Client = object
b = fresh_import("bridge", discord=discord, pymysql=PYMYSQL)

NOW = 10_000


class Cursor:
    def __init__(self, db):
        self.cur = db.cursor()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, args=()):
        clock = "TIMESTAMPDIFF(SECOND, oc.created_at, NOW())"
        assert clock in sql, sql
        self.cur.execute(
            sql.replace(clock, "%d - oc.created_at" % NOW).replace("%s", "?"), args
        )

    def fetchone(self):
        row = self.cur.fetchone()
        return dict(row) if row else None


class Connection:
    def __init__(self, db):
        self.db = db

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return Cursor(self.db)


class TheOrderIsReadFromTheJobRow(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.db.executescript(
            "CREATE TABLE overseer_command (id INTEGER PRIMARY KEY, target_name, "
            "kind, command, source, status, created_at);"
            "CREATE TABLE overseer_dungeon_run (leader_name, started_at);"
        )
        connect = b._connect
        b._connect = lambda: Connection(self.db)
        self.addCleanup(setattr, b, "_connect", connect)

    def order(self, ago, command="dungeon:deep-hall", **kw):
        row = dict(target="Zug", kind="job", source="overseer:queue", status="applied")
        row.update(kw)
        self.db.execute(
            "INSERT INTO overseer_command (target_name, kind, command, source, "
            "status, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                row["target"],
                row["kind"],
                command,
                row["source"],
                row["status"],
                NOW - ago,
            ),
        )

    def ordered(self):
        # The caller's clock is its own, not the database's.
        return b._run_ordered_at("Zug", 500.0)

    def test_the_queue_writes_its_orders_under_the_source_read_here(self):
        self.assertEqual("overseer:queue", campaignqueue.SOURCE)

    def test_an_order_whose_run_has_not_opened(self):
        self.order(120)
        self.assertEqual(380.0, self.ordered())

    def test_a_run_since_the_order_ends_it_and_an_older_run_does_not(self):
        self.order(120)
        self.db.execute(
            "INSERT INTO overseer_dungeon_run VALUES ('Zug', ?)", (NOW - 900,)
        )
        self.assertEqual(380.0, self.ordered())
        self.db.execute(
            "INSERT INTO overseer_dungeon_run VALUES ('Zug', ?)", (NOW - 60,)
        )
        self.assertEqual(0.0, self.ordered())

    def test_a_later_job_of_any_kind_ends_it(self):
        self.order(120)
        self.order(60, command="quest", source="overseer:town-first")
        self.assertEqual(0.0, self.ordered())

    def test_a_refused_later_order_does_not(self):
        self.order(120)
        self.order(60, command="quest", status="error")
        self.assertEqual(380.0, self.ordered())

    def test_other_orders_do_not_count(self):
        self.assertEqual(0.0, self.ordered())
        self.order(50, target="Oz")
        self.order(40, kind="bank")
        self.assertEqual(0.0, self.ordered())
        self.order(30, source="somebody-else")
        self.assertEqual(0.0, self.ordered())


if __name__ == "__main__":
    unittest.main()
