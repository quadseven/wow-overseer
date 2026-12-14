"""The decree console's outcome read is index-backed on every realm (#3624).

`map_server._fetch_decree` reads the console's own orders back with:

    SELECT id, target_name, command, kind, status, detail, source, created_at
    FROM overseer_command WHERE source = %s ORDER BY id DESC LIMIT 40

No index on the table leads with `source`, so when the newest 40 rows of
that source sit deeper than the table's tail, MySQL walks the primary key
backwards past every row. The pinned module's
2026_10_10_00_overseer_command_source_index.sql migration measured that walk
at 13.5 s on a realm with about 894,000 command rows, past the site's 10 s
read timeout, and ships `idx_source_id (source, id)` through dbimport. But
the realms are rolled one at a time, so the bridge now ensures the same
index itself, the way #2054 ensured (kind, target_name, id) for the
newest-job read: a realm that already has the migration's index skips the
ALTER, and one that does not gets the read answered as a backward scan of
its own entries, newest first.
"""

import re
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, fresh_import, stub_modules
import source_utils


def _import_bridge():
    stub = types.ModuleType("discord")

    class Client:
        def __init__(self, *args, **kwargs):
            pass

    stub.Client = Client
    return fresh_import("bridge", discord=stub, pymysql=PYMYSQL)


bridge = _import_bridge()

with stub_modules(pymysql=PYMYSQL):
    import map_server


def _run_ensure(table_exists=1, index_exists=0):
    altered = []

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, args=()):
            if "information_schema.TABLES" in sql:
                self.row = {"n": table_exists}
            elif "information_schema.STATISTICS" in sql:
                self.row = {"n": index_exists}
            elif sql.startswith("ALTER TABLE"):
                altered.append(sql)

        def fetchone(self):
            return getattr(self, "row", None)

    class Conn:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def cursor(self):
            return Cursor()

    with mock.patch.object(bridge, "_connect", return_value=Conn()):
        bridge._ensure_command_source_index()
    return altered


class TheOutcomeReadIsIndexBacked(unittest.TestCase):
    def test_the_bridge_ensures_the_source_index(self):
        self.assertEqual(
            _run_ensure(),
            ["ALTER TABLE overseer_command ADD KEY idx_source_id (source, id)"],
        )

    def test_an_existing_index_or_missing_table_alters_nothing(self):
        self.assertEqual(_run_ensure(index_exists=1), [])
        self.assertEqual(_run_ensure(table_exists=0), [])

    def test_the_index_matches_the_decree_statement(self):
        src = source_utils.function_source(map_server._fetch_decree)
        flat = re.sub(r'"\s*"', "", src)
        self.assertIn("WHERE source = %s ORDER BY id DESC LIMIT", flat)
        self.assertIn("(WEB_SOURCE, decree.OUTCOME_ROWS)", flat)
        index = re.search(r"\(([^)]*)\)$", _run_ensure()[0]).group(1)
        columns = [c.strip() for c in index.split(",")]
        self.assertEqual(columns, ["source", "id"])
        for column in columns:
            self.assertIn(column, flat)

    def test_the_index_is_ensured_at_start_up_and_never_stops_it(self):
        src = source_utils.function_source(bridge.Bridge._ensure_stores)
        self.assertRegex(src, r"_ensure_command_store,\s+_ensure_command_source_index,")
        self.assertRegex(
            src,
            r"if ensure in \(\s+_ensure_dungeon_run_event_store,\s+"
            r"_ensure_event_store,\s+_ensure_command_store,\s+"
            r"_ensure_command_source_index,\s+_ensure_jev_agree_index,\s+\):",
        )


if __name__ == "__main__":
    unittest.main()
