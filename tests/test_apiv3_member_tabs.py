"""Lazy v3 member tabs: one bounded tab per request, roster names only.

Synthetic current-shaped tab payloads go in at the map server and v2
activity seams; the v3 envelope comes out with the same facts.
"""

import logging
import pathlib
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import apiv3
    from apiv3 import membertabs

NOW = 1_700_000_000
GEAR = {
    "member": {"name": "Alpha", "present": True, "level": 60},
    "doll": {"left": ["head"], "right": ["hands"]},
    "origin": {"15": "A test drop"},
}
QUESTS = {
    "member": {
        "name": "Alpha",
        "present": True,
        "used": 1,
        "slots": 25,
        "quests": [{"id": 7, "title": "A test quest"}],
    }
}
BAGS = {
    "where": "bags",
    "containers": [{"cells": [None, {"entry": 5}]}],
    "total": 2,
    "used": 1,
    "free": 1,
    "money": None,
    "note": None,
}
BANK = {
    "where": "bank",
    "containers": [{"cells": [None]}],
    "total": 1,
    "used": 0,
    "free": 1,
    "money": None,
    "note": "nothing saved",
}
ACTIVITY = {
    "name": "Alpha",
    "commands": [{"id": 3, "answer": "done"}],
    "levels": [[NOW - 10, 60]],
    "level": 60,
    "days": 7,
    "checked_at": NOW,
}


def setUpModule():
    logging.getLogger("apiv3.membertabs").disabled = True


def tearDownModule():
    logging.getLogger("apiv3.membertabs").disabled = False


def context(**server_over):
    server = SimpleNamespace(
        member_gear_payload=lambda name: (dict(GEAR), True),
        member_quests_payload=lambda name: dict(QUESTS),
        member_inventory_payload=lambda name, where: dict(
            BAGS if where == "bags" else BANK
        ),
    )
    for key, value in server_over.items():
        setattr(server, key, value)
    return SimpleNamespace(server=server, read=None, families=None, shared=None)


def roster(*_args):
    return 200, {
        "generated_at": NOW,
        "data": {"members": [{"name": "Alpha"}], "shared_blockers": []},
    }


def call(path, ctx=None, activity=None):
    with (
        mock.patch.object(membertabs.members_read, "members", roster),
        mock.patch.object(
            membertabs.activity_read,
            "activity",
            activity or (lambda query, c: (200, dict(ACTIVITY))),
        ),
        mock.patch.object(membertabs.time, "time", return_value=NOW),
    ):
        return apiv3.handle(path, {}, ctx or context())


class Tabs(unittest.TestCase):
    def test_each_tab_is_a_separate_route_with_current_facts(self):
        cases = [
            ("member-gear", "gear", GEAR),
            ("member-quests", "quests", QUESTS),
            ("member-bags", "bags", BAGS),
            ("member-bank", "bank", BANK),
            ("member-activity", "activity", ACTIVITY),
        ]
        for route, tab, current in cases:
            with self.subTest(tab):
                self.assertIn(f"/api/v3/{route}/{{id}}", apiv3.ROUTES)
                code, got = call(f"/api/v3/{route}/alpha")
                self.assertEqual(code, 200)
                self.assertEqual(got["generated_at"], NOW)
                self.assertFalse(got["partial"])
                self.assertEqual(got["data"]["name"], "Alpha")
                self.assertEqual(got["data"]["tab"], tab)
                self.assertEqual(got["data"][tab], current)
                self.assertTrue(got["data"]["bounds"])
                for other in ("gear", "quests", "bags", "bank", "activity"):
                    if other != tab:
                        self.assertNotIn(other, got["data"])

    def test_bounds_are_explicit_where_a_source_can_grow(self):
        _code, activity = call("/api/v3/member-activity/Alpha")
        self.assertEqual(activity["data"]["bounds"], {"commands": 60, "level_days": 7})
        _code, quests = call("/api/v3/member-quests/Alpha")
        self.assertEqual(quests["data"]["bounds"], {"log_slots": 25})
        _code, bags = call("/api/v3/member-bags/Alpha")
        self.assertEqual(bags["data"]["bounds"]["max_containers"], 5)
        _code, bank = call("/api/v3/member-bank/Alpha")
        self.assertEqual(bank["data"]["bounds"]["max_containers"], 8)

    def test_only_a_roster_name_answers_and_no_tab_read_runs(self):
        calls = []
        ctx = context(member_gear_payload=lambda name: calls.append(name))
        code, _got = call("/api/v3/member-gear/Stranger", ctx)
        self.assertEqual(code, 404)
        code, _got = call("/api/v3/member-gear/Alpha1", ctx)
        self.assertEqual(code, 400)
        self.assertEqual(calls, [])

    def test_a_failed_tab_is_null_and_partial_never_empty(self):
        def boom(name):
            raise OSError("synthetic source failure with private words")

        code, got = call(
            "/api/v3/member-quests/Alpha", context(member_quests_payload=boom)
        )
        self.assertEqual(code, 200)
        self.assertTrue(got["partial"])
        self.assertIsNone(got["data"]["quests"])
        self.assertIn("quests", got["unknowns"])
        self.assertEqual(got["sources"]["quests"]["state"], "failed")
        self.assertNotIn("private words", str(got))

    def test_unmeasured_origin_and_level_stay_null(self):
        ctx = context(member_gear_payload=lambda name: ({**GEAR, "origin": {}}, False))
        _code, gear = call("/api/v3/member-gear/Alpha", ctx)
        self.assertTrue(gear["partial"])
        self.assertIsNone(gear["data"]["gear"]["origin"])
        self.assertIn("gear.origin", gear["unknowns"])
        _code, activity = call(
            "/api/v3/member-activity/Alpha",
            activity=lambda q, c: (200, {**ACTIVITY, "level": None}),
        )
        self.assertIsNone(activity["data"]["activity"]["level"])
        self.assertIn("activity.level", activity["unknowns"])

    def test_bank_money_null_is_an_unknown_but_no_note_is_not(self):
        # The current bank frame carries no purse, so money is null in
        # every bank answer; its note is null only when the bank holds
        # something and no empty-bank sentence is owed.
        ctx = context(
            member_inventory_payload=lambda name, where: {
                **BANK,
                "used": 1,
                "free": 0,
                "note": None,
            }
        )
        code, got = call("/api/v3/member-bank/Alpha", ctx)
        self.assertEqual(code, 200)
        self.assertIsNone(got["data"]["bank"]["money"])
        self.assertEqual(got["unknowns"], ["bank.money"])

    def test_opening_one_tab_reads_no_other_tab(self):
        calls = []
        ctx = context(
            member_gear_payload=lambda name: calls.append("gear"),
            member_quests_payload=lambda name: calls.append("quests") or dict(QUESTS),
            member_inventory_payload=lambda name, where: calls.append(where),
        )
        code, _got = call("/api/v3/member-quests/Alpha", ctx)
        self.assertEqual(code, 200)
        self.assertEqual(calls, ["quests"])

    def test_roster_and_overview_carry_no_tab_payload(self):
        source = (HERE / "apiv3/members.py").read_text()
        self.assertNotIn("membertabs", source)
        self.assertNotIn("member_gear_payload", source)


if __name__ == "__main__":
    unittest.main()
