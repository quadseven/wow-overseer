"""The fidelity suite's deriver and verifier (#2281).

Expected claims come from the credited record in the capture, derived by
fidelity/derive.py, which shares no code with the overseer. The verifier
re-derives from the same capture and refuses a fixture whose stored claims
differ. Scenarios are SYNTHETIC machinery tests, not realm captures.
"""

import ast
import copy
import pathlib
import sys
import unittest

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    from fidelity import derive, fixture, verify
    from test_fidelity_replay import (
        FULL_CLEAR,
        GOAL_TALLIES,
        GoalSource,
        goal_fixture,
        LOOT_CLAIMS,
        NOT_A_FULL_CLEAR,
        loot_fixture,
        run_row,
        scenario,
    )


class Derive(unittest.TestCase):
    def test_a_run_one_short_is_not_a_clear_whatever_its_outcome_says(self):
        claims = derive.claims(fixture.parse(NOT_A_FULL_CLEAR))
        self.assertEqual(
            claims, {"runs": [{"run": 41, "credited": 18, "of": 19, "clear": False}]}
        )

    def test_a_run_with_a_zero_credited_tally_is_a_valid_no_clear(self):
        doc = scenario([run_row(40, "cleared", 0, 19)], [])
        self.assertEqual(
            derive.claims(fixture.parse(doc)),
            {"runs": [{"run": 40, "credited": 0, "of": 19, "clear": False}]},
        )

    def test_every_encounter_credited_on_a_cleared_run_is_a_clear(self):
        claims = derive.claims(fixture.parse(FULL_CLEAR))
        self.assertEqual(
            claims, {"runs": [{"run": 42, "credited": 19, "of": 19, "clear": True}]}
        )

    def test_a_wipe_with_every_encounter_credited_is_no_clear(self):
        doc = scenario([run_row(43, "wiped", 19, 19)], [])
        claims = derive.claims(fixture.parse(doc))
        self.assertFalse(claims["runs"][0]["clear"])

    def test_a_run_with_no_tally_cannot_be_derived(self):
        doc = scenario([run_row(44, "cleared", 0, 0)], [])
        with self.assertRaises(derive.NoCreditedRecord) as caught:
            derive.claims(fixture.parse(doc))
        self.assertIn("run 44", str(caught.exception))

    def test_a_run_without_a_tally_does_not_hide_a_credited_run(self):
        doc = scenario(
            [run_row(44, "stalled", 0, 0), run_row(45, "cleared", 19, 19)], []
        )
        self.assertEqual(
            derive.claims(fixture.parse(doc)),
            {"runs": [{"run": 45, "credited": 19, "of": 19, "clear": True}]},
        )

    def test_the_deriver_imports_nothing_from_the_overseer(self):
        tree = ast.parse((HERE / "fidelity" / "derive.py").read_text())
        stdlib = set(sys.stdlib_module_names)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add((node.module or "").split(".")[0])
        imported.discard("__future__")
        self.assertEqual(imported - stdlib, set())


class Verify(unittest.TestCase):
    def test_a_fixture_whose_claims_match_its_capture_is_accepted(self):
        self.assertEqual(verify.problems(fixture.parse(NOT_A_FULL_CLEAR)), [])

    def test_a_claim_changed_after_capture_is_refused(self):
        doc = copy.deepcopy(NOT_A_FULL_CLEAR)
        doc["expect"]["runs"][0]["clear"] = True
        problems = verify.problems(fixture.parse(doc))
        self.assertEqual(len(problems), 1)
        self.assertIn("run 41", problems[0])

    def test_a_claim_for_a_run_the_capture_lacks_is_refused(self):
        doc = copy.deepcopy(NOT_A_FULL_CLEAR)
        doc["expect"]["runs"].append(
            {"run": 99, "credited": 19, "of": 19, "clear": True}
        )
        self.assertTrue(verify.problems(fixture.parse(doc)))

    def test_a_capture_with_no_tally_is_refused_not_crashed(self):
        doc = scenario([run_row(44, "cleared", 0, 0)], [])
        problems = verify.problems(fixture.parse(doc))
        self.assertIn("run 44", problems[0])


class RunLootDerive(unittest.TestCase):
    def test_loot_claims_come_from_the_captured_gear_rows_alone(self):
        self.assertEqual(
            derive.claims(fixture.parse(loot_fixture())), {"items": LOOT_CLAIMS}
        )

    def test_a_loot_claim_edited_after_capture_is_refused(self):
        doc = loot_fixture()
        doc["expect"]["items"][0]["member"] = "Bravo"
        self.assertTrue(verify.problems(fixture.parse(doc)))

    def test_a_run_capture_with_no_gear_rows_cannot_be_derived(self):
        doc = loot_fixture()
        for read in doc["reads"]:
            if (
                "overseer_event" in read["sql"]
                or "overseer_loot_council" in read["sql"]
            ):
                read["rows"] = []
        with self.assertRaises(derive.NoCreditedRecord):
            derive.claims(fixture.parse(doc))
        self.assertTrue(verify.problems(fixture.parse(doc)))


class GoalDerive(unittest.TestCase):
    def test_tallies_come_from_the_captured_run_rows_alone(self):
        self.assertEqual(
            derive.claims(fixture.parse(goal_fixture())), {"runs": GOAL_TALLIES}
        )

    def test_a_tally_edited_after_capture_is_refused(self):
        doc = goal_fixture()
        doc["expect"]["runs"]["entered"] = 4
        problems = verify.problems(fixture.parse(doc))
        self.assertTrue(problems)
        self.assertIn("runs.entered", " ".join(problems))

    def test_an_empty_window_tallies_zero_and_no_run_read_is_refused(self):
        doc = goal_fixture(GoalSource(rows=[]))
        self.assertEqual(doc["expect"]["runs"]["formed"], 0)
        self.assertIsNone(doc["expect"]["runs"]["clears_per_attempt"])
        doc["reads"] = [r for r in doc["reads"] if "overseer_guild_run" not in r["sql"]]
        with self.assertRaises(derive.NoCreditedRecord):
            derive.claims(fixture.parse(doc))


if __name__ == "__main__":
    unittest.main()
