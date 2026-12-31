"""GET /api/v3/test-raids: the rehearsal raids, read from their own records (#5041)."""

import json
import pathlib
import re
import unittest
from unittest import mock

from apiv2._context import Context
from apiv3 import testraids
from ephemeral import raidrecord

ROOT = pathlib.Path(__file__).resolve().parent.parent


def record(run="abc123-t1", started="2026-01-01T00:01:00Z", **over):
    row = {
        "schema": 1,
        "run": run,
        "place": "Molten Core",
        "guild": "The Testers",
        "started_at": started,
        "members": [{"name": "Aldo", "class": "Warrior", "duty": "tank"}],
        "bosses": [{"name": "Lucifron", "at": "2026-01-01T00:10:00Z", "deaths": 0}],
        "deaths": 3,
        "end": {
            "kind": "wiped",
            "at": "2026-01-01T00:30:00Z",
            "boss": "Gehennas",
            "deaths": 3,
            "why": "The raid wiped at Gehennas.",
        },
    }
    row.update(over)
    return row


def answer(*records, error=None):
    data = {
        f"k{n}": raidrecord.configmap(r, "ns")["data"][raidrecord.KEY]
        if isinstance(r, dict)
        else r
        for n, r in enumerate(records)
    }
    # The context the server hands every read: a stand-in with a field more hid
    # that this read asked for one the real context does not have.
    ctx = Context(read=None, server=None)
    fetch = mock.Mock(return_value={"data": data}, side_effect=error)
    with mock.patch.object(testraids, "_fetch", fetch):
        return testraids.test_raids({}, ctx)


class ReadTest(unittest.TestCase):
    def test_newest_first_and_every_row_says_test_server(self):
        status, got = answer(
            record("old111-t1"), record("new222-t1", "2026-01-02T00:01:00Z")
        )
        self.assertEqual(200, status)
        raids = got["data"]["raids"]
        self.assertEqual(["new222-t1", "old111-t1"], [r["id"] for r in raids])
        self.assertTrue(all(r["test_server"] is True for r in raids))
        self.assertFalse(got["partial"])

    def test_a_missing_fact_is_null_and_named(self):
        _, got = answer(record(guild=None, members=None))
        row = got["data"]["raids"][0]
        self.assertIsNone(row["guild"])
        self.assertIsNone(row["members"])
        self.assertIn("raids.abc123-t1.guild", got["unknowns"])
        self.assertIn("raids.abc123-t1.members", got["unknowns"])

    def test_one_broken_record_does_not_hide_the_others(self):
        for broken in ("{not json", "[]", "null", '{"schema": 1}'):
            _, got = answer(record(), broken)
            self.assertEqual(1, len(got["data"]["raids"]), broken)
            self.assertTrue(got["partial"])

    def test_a_field_of_the_wrong_shape_is_not_recorded(self):
        _, got = answer(record(bosses="many", end=7, members=[1, {"name": "Aldo"}]))
        row = got["data"]["raids"][0]
        self.assertIsNone(row["bosses"])
        self.assertIsNone(row["end"])
        self.assertEqual(["Aldo"], [m["name"] for m in row["members"]])

    def test_records_that_cannot_be_read_are_not_an_empty_page(self):
        status, got = answer(error=OSError("refused"))
        self.assertEqual(200, status)
        self.assertIsNone(got["data"]["raids"])
        self.assertTrue(got["partial"])
        self.assertNotIn("refused", json.dumps(got))

    def test_it_reads_the_one_map_by_its_name(self):
        with mock.patch.object(testraids.realm_status, "_get") as get:
            testraids._fetch()
        self.assertEqual(
            "/api/v1/namespaces/wow-ephemeral/configmaps/" + raidrecord.ALL,
            get.call_args[0][0],
        )


class KeptApartTest(unittest.TestCase):
    """A rehearsal is never history of the live realm."""

    ALLOWED = {
        "apiv3/testraids.py",
        "ephemeral/raidrecord.py",
        "ephemeral/judge.py",
        "ephemeral/collect.py",
        "app/router.js",
        "app/views/testraids.js",
        "app/views/raid.js",
    }
    NAMES = re.compile(r"testraids|test-raids|raidrecord|eph-raids|eph/raid")

    def test_no_other_module_can_reach_a_test_raid(self):
        found = set()
        for pattern in (
            "*.py",
            "apiv2/*.py",
            "apiv3/*.py",
            "ephemeral/*.py",
            "app/**/*.js",
        ):
            for path in ROOT.glob(pattern):
                if self.NAMES.search(path.read_text(encoding="utf-8")):
                    found.add(path.relative_to(ROOT).as_posix())
        self.assertLessEqual(found, self.ALLOWED)
        self.assertIn("apiv3/testraids.py", found)


if __name__ == "__main__":
    unittest.main()
