"""The Decree's Jev agreement read is index-backed (#3624, #2051).

`jev_openai.AGREE_SQL` asks overseer_jev_judgment for one backend's
agreements over two weeks, grouped by kind:

    SELECT kind, SUM(agree = 1), COUNT(agree) FROM overseer_jev_judgment
    WHERE backend = 'openai' AND agree IS NOT NULL
      AND created_at > NOW() - INTERVAL 14 DAY GROUP BY kind

With only idx_kind_time (kind, created_at) that walks every kind's index
entries and looks each row up for backend and agree: 18.4 s on average and
72 s at peak on the dev realm, past the site's read timeout, so GET
/api/decree answered without a response. The bridge now ensures
(backend, created_at, kind, agree), which answers the statement as one
covering index range.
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
    import jev_openai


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
        bridge._ensure_jev_agree_index()
    return altered


class TheAgreementReadIsIndexBacked(unittest.TestCase):
    def test_the_bridge_ensures_the_covering_index(self):
        self.assertEqual(
            _run_ensure(),
            [
                "ALTER TABLE overseer_jev_judgment ADD KEY "
                "idx_backend_time_kind_agree (backend, created_at, kind, agree)"
            ],
        )

    def test_an_existing_index_or_missing_table_alters_nothing(self):
        self.assertEqual(_run_ensure(index_exists=1), [])
        self.assertEqual(_run_ensure(table_exists=0), [])

    def test_the_index_matches_the_agreement_statement(self):
        statement = jev_openai.AGREE_SQL
        self.assertIn("FROM overseer_jev_judgment", statement)
        self.assertIn("backend = 'openai'", statement)
        self.assertIn("agree IS NOT NULL", statement)
        self.assertIn("created_at > NOW() - INTERVAL", statement)
        self.assertIn("GROUP BY kind", statement)
        index = re.search(r"\(([^)]*)\)$", _run_ensure()[0]).group(1)
        columns = [c.strip() for c in index.split(",")]
        self.assertEqual(columns, ["backend", "created_at", "kind", "agree"])
        for column in ("backend", "created_at", "kind", "agree"):
            self.assertIn(column, statement)

    def test_the_index_is_ensured_at_start_up_and_never_stops_it(self):
        src = source_utils.function_source(bridge.Bridge._ensure_stores)
        self.assertRegex(src, r"_ensure_jev_store,\s+_ensure_jev_agree_index,")
        self.assertRegex(
            src,
            r"_ensure_command_store,\s+_ensure_command_source_index,\s+"
            r"_ensure_jev_agree_index,\s+\):",
        )


if __name__ == "__main__":
    unittest.main()
