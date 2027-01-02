"""The Molten Core trial with five guild seats that the module does not steer.

A proving world names its cast in the module's headless setting, and the module steers whom that
setting names. This file pins what makes the five guild seats of the decree unsteered: each is off the
roster and is renamed before the raid is ordered, its new name is nobody's name in the cast, and the
end check asks for exactly the new names.

The names the seats get are invented. The decree itself carries the realm's own names.
"""

import contextlib
import pathlib
import re
import sqlite3
import unittest

from ephemeral import anchors as anchors_mod
from ephemeral import dbschema, judge, lint, submit
from ephemeral.miniyaml import loads

ROOT = pathlib.Path(__file__).resolve().parent.parent
DECREE = (
    ROOT / "data" / "decrees" / "molten-core-five-guild-seats-nobody-steers-cross.yaml"
)


class UnsteeredSeats(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.decree = loads(DECREE.read_text(encoding="utf-8"))
        cls.observe = {o["name"]: o for o in cls.decree["observe"]}
        cls.renames = {
            step["command"]["who"]: step["command"]["text"].split()[1]
            for step in cls.decree["act"]
            if "command" in step
        }

    def test_it_lints_without_findings(self):
        self.assertEqual(
            lint.lint_path(DECREE, anchors_mod.Anchors.load(), dbschema.Schema.load()),
            [],
        )

    def test_every_named_seat_is_off_the_roster_and_renamed(self):
        named = submit.named_cast(self.decree)
        self.assertEqual(len(named), 5)
        self.assertEqual(sorted(self.renames), sorted(named))
        for entry in self.decree["cast"]:
            if entry["who"] in named:
                with self.subTest(seat=entry["who"]):
                    self.assertIs(entry.get("off_roster"), True)

    def test_the_world_steers_only_whom_the_setting_names(self):
        self.assertEqual(self.decree["world"]["config"]["Overseer.RequireClient"], 1)

    def test_the_step_is_asked_of_the_new_names_only(self):
        pattern = self.observe["the-five-guild-seats-took-the-last-step"]["log"][
            "pattern"
        ]
        line = "steps '{}' from the staging point onto areatrigger 3529"
        for old, new in self.renames.items():
            with self.subTest(seat=new):
                self.assertRegex(line.format(new), pattern)
                self.assertNotRegex(line.format(old), pattern)

    def test_no_new_name_is_one_the_headless_setting_gets(self):
        new = list(self.renames.values())
        self.assertEqual(len(set(new)), 5)
        self.assertFalse(set(new) & set(submit.named_cast(self.decree)))

    def test_the_raid_is_ordered_a_minute_or_more_after_the_renames(self):
        at = {
            kind: {
                lint.duration_seconds(step["at"])
                for step in self.decree["act"]
                if kind in step
            }
            for kind in ("command", "roster")
        }
        self.assertEqual(at["command"], {0})
        self.assertGreaterEqual(min(at["roster"]), 60)

    def test_the_end_check_asks_for_the_new_names(self):
        sql = self.observe["five-guild-seats-were-steered-by-nobody"]["sql"]
        listed = re.search(r"c\.name IN \(([^)]*)\)", sql).group(1)
        self.assertEqual(
            sorted(re.findall(r"'([^']*)'", listed)), sorted(self.renames.values())
        )

    def cleared(self, *details):
        """What the clear check counts when the raid cleared with these reasons, in order."""
        sql = judge.render_sql(
            self.observe["the-raid-first-cleared-with-everybody-in"]["sql"],
            {"t0": "2000-01-01 00:00:00"},
        )
        family = re.search(r"e\.family = '([^']*)'", sql).group(1)
        with contextlib.closing(sqlite3.connect(":memory:")) as db:
            db.execute(
                "CREATE TABLE overseer_dungeon_run_event (id INTEGER, family TEXT, portal TEXT, "
                "kind TEXT, phase TEXT, detail TEXT, created_at TEXT)"
            )
            for index, detail in enumerate(details, 1):
                db.execute(
                    "INSERT INTO overseer_dungeon_run_event VALUES "
                    "(?, ?, 'moltencore', 'phase', 'CLEAR', ?, '2000-01-01 00:10:00')",
                    (index, family, f"HOLD -> CLEAR: {detail}"),
                )
            (count,) = db.execute(sql).fetchone()
            return count

    def test_only_the_first_clear_counts(self):
        everybody = "the raid is in, alive and rested; the dungeon brain clears"
        waited = (
            "the wait at the entrance is over; the raid clears with whoever is ready"
        )
        self.assertEqual(self.cleared(everybody), 1)
        self.assertEqual(self.cleared(everybody, waited), 1)
        self.assertEqual(self.cleared(everybody, everybody), 1)
        self.assertEqual(self.cleared(waited), 0)
        self.assertEqual(self.cleared(waited, everybody), 0)
        self.assertEqual(self.cleared(), 0)


if __name__ == "__main__":
    unittest.main()
