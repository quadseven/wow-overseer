"""The decree console's newest-job-per-character read is index-backed (#2051).

`SELECT target_name, MAX(id) FROM overseer_command WHERE kind = 'job' GROUP BY
target_name` took 7.0 s on a realm with 877k command rows, because the only
index that leads with kind (idx_kind_status_updated) covers neither
target_name nor id: a scan with row lookups and a temp table, past the 10 s
read timeout, so GET /api/decree answered 503. The bridge now ensures
(kind, target_name, id), which answers the statement as a loose index scan.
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
        bridge._ensure_command_store()
    return altered


class TheJobReadIsIndexBacked(unittest.TestCase):
    def test_the_bridge_ensures_the_covering_index(self):
        self.assertEqual(
            _run_ensure(),
            [
                "ALTER TABLE overseer_command ADD KEY idx_kind_target_id "
                "(kind, target_name, id)"
            ],
        )

    def test_an_existing_index_or_missing_table_alters_nothing(self):
        self.assertEqual(_run_ensure(index_exists=1), [])
        self.assertEqual(_run_ensure(table_exists=0), [])

    def test_the_index_matches_the_decree_statement(self):
        src = source_utils.function_source(map_server._fetch_decree)
        flat = re.sub(r'"\s*"', "", src)
        self.assertIn(
            "SELECT target_name, MAX(id) AS id FROM overseer_command "
            "WHERE kind = 'job' AND target_name IN ({holes}) AND id >= %s "
            "GROUP BY kind, target_name",
            flat,
        )
        index = re.search(r"\(([^)]*)\)$", _run_ensure()[0]).group(1)
        self.assertEqual(
            [c.strip() for c in index.split(",")], ["kind", "target_name", "id"]
        )

    def test_fetch_decree_scopes_newest_job_query_to_active_targets_and_min_id(self):
        asked = []

        class FakeReader:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def rows(self, sql, params=(), fallback=None, what=""):
                asked.append((sql, params))
                if "WHERE source = %s" in sql:
                    return [
                        {"id": 500, "target_name": "Zug", "kind": "job"},
                        {"id": 420, "target_name": "Grug", "kind": "job"},
                        {"id": 480, "target_name": "Zug", "kind": "job"},
                        {"id": 100, "target_name": "Og", "kind": "chat"},
                    ]
                if "MAX(id) AS id FROM overseer_command" in sql:
                    return [
                        {"target_name": "Grug", "id": 420},
                        {"target_name": "Zug", "id": 510},
                    ]
                return []

            def db_now(self):
                return None

        with (
            mock.patch.object(
                map_server.realmread, "Session", return_value=FakeReader()
            ),
            mock.patch.object(map_server, "_with_family", lambda rd, rows: rows),
        ):
            data = map_server._fetch_decree()

        job_reads = [
            (sql, params)
            for sql, params in asked
            if "MAX(id) AS id FROM overseer_command" in sql
        ]
        self.assertEqual(len(job_reads), 1)
        sql, params = job_reads[0]
        self.assertIn("target_name IN (%s, %s)", sql)
        self.assertIn("AND id >= %s", sql)
        self.assertIn("GROUP BY kind, target_name", sql)
        self.assertEqual(params, ("Grug", "Zug", 420))
        self.assertEqual(
            data["newest_job_rows"],
            [
                {"target_name": "Grug", "id": 420},
                {"target_name": "Zug", "id": 510},
            ],
        )

    def test_fetch_decree_skips_newest_job_query_when_no_job_rows(self):
        class FakeReader:
            def __init__(self, command_rows, asked):
                self._command_rows = command_rows
                self._asked = asked

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def rows(self, sql, params=(), fallback=None, what=""):
                self._asked.append((sql, params))
                if "WHERE source = %s" in sql:
                    return list(self._command_rows)
                return []

            def db_now(self):
                return None

        for command_rows in (
            [],
            [{"id": 100, "target_name": "Og", "kind": "chat"}],
        ):
            asked = []
            with (
                mock.patch.object(
                    map_server.realmread,
                    "Session",
                    return_value=FakeReader(command_rows, asked),
                ),
                mock.patch.object(map_server, "_with_family", lambda rd, rows: rows),
            ):
                data = map_server._fetch_decree()

            job_reads = [
                sql for sql, _ in asked if "MAX(id) AS id FROM overseer_command" in sql
            ]
            self.assertEqual(job_reads, [])
            self.assertEqual(data["newest_job_rows"], [])

    def test_the_index_is_ensured_at_start_up_and_never_stops_it(self):
        src = source_utils.function_source(bridge.Bridge._ensure_stores)
        self.assertRegex(src, r"_ensure_event_store,\s+_ensure_command_store,")
        self.assertRegex(
            src,
            r"_ensure_event_store,\s+_ensure_command_store,\s+"
            r"_ensure_command_source_index,\s+_ensure_jev_agree_index,\s+\):",
        )


if __name__ == "__main__":
    unittest.main()
