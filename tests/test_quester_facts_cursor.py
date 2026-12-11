"""The questers' facts read stays inside its own connection.

Measured on the dev realm on 2026-12-09: from the deploy at about 19:50Z every
questers pass failed with `pymysql.err.ProgrammingError: Cursor closed` at the
"quester bag items" read in bridge._fetch_quester_facts, 19 times in the first
50 minutes of one process, and no quester got a walk, a sale or a take after
19:00Z. The read ran after the `with _connect() as conn, conn.cursor() as cur:`
block had closed its cursor, and it handed the driver parameters for a query
with no placeholder, which the driver refuses as well.

The fake cursor here behaves as the driver does on both counts: it refuses an
execute once it is closed, and it formats the query with its parameters.
"""

import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, fresh_import


def _import_bridge():
    stub = types.ModuleType("discord")

    class Client:
        def __init__(self, *args, **kwargs):
            pass

    stub.Client = Client
    return fresh_import("bridge", discord=stub, pymysql=PYMYSQL)


BAG_READ = "SELECT DISTINCT ci.guid, ii.itemEntry AS item"


class _ClosedCursor(Exception):
    pass


class _Cursor:
    """Answers the questers' reads; refuses work once closed, like the driver."""

    def __init__(self):
        self.closed = False
        self.last = ""
        self.reads = []

    def execute(self, sql, args=None):
        if self.closed:
            raise _ClosedCursor("Cursor closed")
        if args:
            # The driver formats the query with its escaped arguments; a query
            # with no placeholder and a non-empty argument list is refused.
            sql = sql % tuple("'%s'" % a for a in args)
        self.last = sql
        self.reads.append(sql)

    def fetchall(self):
        if self.closed:
            raise _ClosedCursor("Cursor closed")
        if self.last.startswith("SELECT c.guid, c.name"):
            return [
                {
                    "guid": 7,
                    "name": "Kellan",
                    "class_id": 1,
                    "race": 1,
                    "level": 60,
                    "online": 1,
                    "map_id": 0,
                    "saved_zone": 139,
                    "taximask": "",
                    "pos_x": 1.0,
                    "pos_y": 2.0,
                    "zone_id": 139,
                    "health": 100,
                    "in_combat": 0,
                    "home_map": 0,
                    "home_zone": 1519,
                    "home_x": 0.0,
                    "home_y": 0.0,
                    "has_corpse": 0,
                }
            ]
        if self.last.startswith(BAG_READ):
            return [{"guid": 7, "item": 4702}]
        return []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True
        return False


class _Conn:
    def __init__(self, cursor):
        self._cursor = cursor

    def cursor(self):
        return self._cursor

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class TheQuesterFactsRead(unittest.TestCase):
    def setUp(self):
        self.bridge = _import_bridge()

    def read(self):
        cursor = _Cursor()
        with (
            mock.patch.object(self.bridge, "_connect", lambda: _Conn(cursor)),
            mock.patch.object(
                self.bridge, "_fetch_free_slots", lambda names: {"Kellan": 0}
            ),
        ):
            facts = self.bridge._fetch_quester_facts(["Kellan"])
        return facts, cursor

    def test_the_bag_items_read_runs_on_an_open_cursor(self):
        facts, cursor = self.read()
        members = facts[0]
        self.assertEqual([m.name for m in members], ["Kellan"])
        self.assertIn(4702, members[0].carried)
        self.assertTrue(any(sql.startswith(BAG_READ) for sql in cursor.reads))

    def test_the_bag_items_read_names_the_questers_by_guid_only(self):
        _facts, cursor = self.read()
        bag = [sql for sql in cursor.reads if sql.startswith(BAG_READ)]
        self.assertEqual(len(bag), 1)
        self.assertIn("ci.guid IN (7)", bag[0])
        self.assertNotIn("Kellan", bag[0])


if __name__ == "__main__":
    unittest.main()
