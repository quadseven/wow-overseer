"""GET /api/v3/council: one family sitting, with recorded identity.

The seams are council.py's family sitting over synthetic rows, the map
server's public council read, and the route over that read. No council
decision, goal or prospect behavior is here.
"""

import json
import logging
import pathlib
import sys
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import apiv3
    import council
    import map_server
    from apiv2._context import Context

T0 = datetime(2026, 12, 1, 12, 0, 0)
ALLIANCE = ("Grug", "Ugga", "Og", "Grog", "Bork")
HORDE = ("Zug", "Oz", "Uzza", "Zork", "Zrog")


def setUpModule():
    logging.getLogger("apiv3.council").disabled = True


def tearDownModule():
    logging.getLogger("apiv3.council").disabled = False


def said(ident, who, text="we go", minutes=0):
    return {
        "id": ident,
        "character_name": who,
        "text": text,
        "created_at": T0 + timedelta(minutes=minutes),
    }


def roster():
    rows = []
    for fam, names in (("Grug", ALLIANCE), ("Zug", HORDE)):
        rows += [
            {
                "name": name,
                "family": fam,
                "enabled": 1,
                "lead": int(name == fam),
                "job": "quest",
                "dungeon_runs_wanted": 25,
                "dungeon_runs_done": 0,
            }
            for name in names
        ]
    return rows


def levels():
    return [{"name": n, "level": 60, "race": 1} for n in ALLIANCE] + [
        {"name": n, "level": 60, "race": 2} for n in HORDE
    ]


def fetched(thoughts, goals=()):
    return {
        "thought_rows": list(thoughts),
        "goal_rows": list(goals),
        "level_rows": levels(),
        "quest_titles": {},
        "roster_rows": roster(),
        "now": T0 + timedelta(hours=2),
        "thought_limit": 60,
    }


def payload(thoughts=None, goals=()):
    rows = fetched(thoughts if thoughts is not None else [said(41, "Grug")], goals)
    with mock.patch.object(map_server, "_fetch_council", return_value=rows):
        return map_server.council_read()


def context(got=None, error=None):
    def read():
        if error is not None:
            raise error
        return got

    return Context(read=None, server=SimpleNamespace(council_read=read))


def answer(query=None, got=None, error=None):
    return apiv3.handle(
        "/api/v3/council",
        query or {},
        context(payload() if got is None else got, error),
    )


class TheHonestSeam(unittest.TestCase):
    def test_every_line_carries_its_recorded_thought_id(self):
        lines = council.transcript([said(42, "Bork", minutes=1), said(41, "Grug")])
        self.assertEqual([41, 42], [line["thought_id"] for line in lines])

    def test_a_row_without_a_recorded_id_says_null_not_a_made_up_one(self):
        row = said(41, "Grug")
        del row["id"]
        self.assertIsNone(council.transcript([row])[0]["thought_id"])

    def test_the_fetch_selects_the_id_it_orders_by(self):
        server = (HERE / "map_server.py").read_text(encoding="utf-8")
        fetch = server[server.index("def _fetch_council") :]
        fetch = fetch[: fetch.index("def _fetch_eye")]
        self.assertIn("SELECT id, character_name, text, created_at", fetch)

    def test_a_sitting_filling_the_source_cap_may_be_cut(self):
        thoughts = [said(100 + n, "Grug", minutes=n) for n in range(60)]
        got = payload(thoughts)
        self.assertTrue(got["source_at_limit"])
        self.assertTrue(got["families"][0]["sitting_may_be_cut"])

    def test_a_visible_gap_proves_the_last_sitting_whole_at_the_cap(self):
        thoughts = [said(100 + n, "Grug", minutes=n) for n in range(59)]
        thoughts.append(said(200, "Ugga", minutes=300))
        got = payload(thoughts)
        self.assertTrue(got["source_at_limit"])
        self.assertFalse(got["families"][0]["sitting_may_be_cut"])

    def test_the_public_read_builds_no_prospects_and_no_cards(self):
        with (
            mock.patch.object(council, "prospects", side_effect=AssertionError),
            mock.patch.object(
                map_server, "_cards_for_council", side_effect=AssertionError
            ),
        ):
            got = payload()
        self.assertNotIn("prospects", got["families"][0])


class OneFamilyPerAnswer(unittest.TestCase):
    def test_one_envelope_names_one_family_and_its_sitting(self):
        status, got = answer()
        self.assertEqual(200, status)
        self.assertEqual(
            {"generated_at", "version", "partial", "sources", "unknowns", "data"},
            set(got),
        )
        data = got["data"]
        self.assertEqual("Grug", data["family"])
        self.assertEqual(["Grug", "Zug"], data["families"])
        self.assertEqual("sitting", data["state"])
        self.assertEqual(41, data["sitting"]["lines"][0]["thought_id"])
        self.assertEqual(41, data["sitting"]["first_thought_id"])
        self.assertEqual(41, data["sitting"]["last_thought_id"])
        self.assertNotIn("prospects", data)
        self.assertNotIn("Zug", data["members"])

    def test_a_named_family_is_the_only_family_drawn(self):
        status, got = answer({"family": ["Zug"]})
        self.assertEqual(200, status)
        data = got["data"]
        self.assertEqual("Zug", data["family"])
        self.assertEqual("no_council", data["state"])
        self.assertFalse(data["holds_council"])
        self.assertIn("does not hold councils", data["note"])
        self.assertEqual([], data["sitting"]["lines"])
        self.assertIsNone(data["consensus"])

    def test_an_unknown_family_is_refused_with_the_real_names(self):
        status, got = answer({"family": ["Nobody"]})
        self.assertEqual(404, status)
        self.assertEqual(["Grug", "Zug"], got["families"])

    def test_a_bad_family_parameter_never_reaches_the_source(self):
        status, _got = answer({"family": ["x" * 65]}, error=AssertionError("read"))
        self.assertEqual(400, status)

    def test_a_repeated_or_empty_family_never_reaches_the_source(self):
        for query in (
            {"family": ["Grug", "Zug"]},
            {"family": [""]},
            {"family": []},
        ):
            with self.subTest(query=query):
                status, _got = answer(query, error=AssertionError("read"))
                self.assertEqual(400, status)

    def test_empty_family_on_the_wire_is_refused_before_the_source(self):
        from test_apiv3_now import FakeHandler

        with mock.patch.object(map_server, "council_read") as source:
            handler = FakeHandler("/api/v3/council?family=")
            handler.do_GET()
        self.assertEqual(handler.codes, [400])
        source.assert_not_called()

    def test_the_consensus_rides_with_recorded_line_identity(self):
        goal = {
            "character_name": "Bork",
            "kind": "level",
            "skill_name": "",
            "target": 61,
            "status": "active",
            "quest_id": 0,
            "created_at": T0 + timedelta(minutes=2),
        }
        got = payload([said(41, "Grug"), said(42, "Bork", minutes=1)], [goal])
        _status, body = answer(got=got)
        agreed = body["data"]["consensus"]
        self.assertIsNotNone(agreed)
        self.assertEqual([41, 42], [x["thought_id"] for x in agreed["sitting"]])


class CapsQuietAndFailure(unittest.TestCase):
    def test_at_the_cap_earlier_lines_are_unknown_rather_than_absent(self):
        thoughts = [said(100 + n, "Grug", minutes=n) for n in range(60)]
        _status, got = answer(got=payload(thoughts))
        self.assertTrue(got["data"]["sitting"]["may_be_cut"])
        self.assertTrue(got["data"]["source"]["at_limit"])
        self.assertIn("sitting.earlier_lines", got["unknowns"])

    def test_a_quiet_council_is_not_no_council_and_not_a_failure(self):
        _status, got = answer(got=payload([]))
        self.assertEqual("quiet", got["data"]["state"])
        self.assertTrue(got["data"]["holds_council"])
        self.assertTrue(got["data"]["quiet"])
        self.assertEqual([], got["data"]["sitting"]["lines"])
        self.assertFalse(got["partial"])

    def test_a_failed_source_is_null_with_named_unknowns(self):
        status, got = answer(got={}, error=OSError("synthetic secret words"))
        self.assertEqual(200, status)
        self.assertTrue(got["partial"])
        self.assertIsNone(got["data"]["sitting"])
        self.assertIsNone(got["data"]["state"])
        self.assertIn("sitting", got["unknowns"])
        self.assertNotIn("secret words", json.dumps(got))

    def test_a_malformed_source_is_a_failure_not_an_empty_council(self):
        _status, got = answer(got={"families": "nope"})
        self.assertTrue(got["partial"])
        self.assertIsNone(got["data"]["sitting"])

    def test_a_measured_synthetic_sitting_is_smaller_than_the_old_payload(self):
        thoughts = [
            said(
                100 + n,
                ALLIANCE[n % len(ALLIANCE)],
                text="line %d about the next door" % n,
                minutes=n,
            )
            for n in range(60)
        ]
        rows = fetched(thoughts)
        old = council.build_council(
            rows["thought_rows"],
            rows["goal_rows"],
            rows["level_rows"],
            [],
            quest_titles=rows["quest_titles"],
            now=rows["now"],
            roster_rows=rows["roster_rows"],
            thought_limit=rows["thought_limit"],
        )
        with mock.patch.object(map_server, "_fetch_council", return_value=rows):
            got = map_server.council_read()
        _status, body = answer(got=got)
        old_bytes = len(json.dumps(old, separators=(",", ":")).encode())
        new_bytes = len(json.dumps(body, separators=(",", ":")).encode())
        print(
            "council fixture: 60 lines old %d json bytes, v3 %d json bytes"
            % (old_bytes, new_bytes)
        )
        self.assertLess(new_bytes, old_bytes)

    def test_the_route_is_in_the_generated_api_document(self):
        self.assertIn("/api/v3/council", (HERE / "docs" / "API.md").read_text())


if __name__ == "__main__":
    unittest.main()
