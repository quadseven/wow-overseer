"""The second Molten Core stone trial replaces three guild seats and refuses the lava ledge.

The first trial sent ten seats from the meeting stone, but the raid's bag step walked three named guild
seats without free backpack room to a vendor across the lava. They ended on the ledge north of the lava
and did not come down, so the raid ended short of quorum. This file pins the second decree beside the
first: the same checks, three level 60 guild seats in the place of those three, backpack room for every
named seat, and a start precondition that reads every seat's own place and refuses a seat that begins
within 150 yards of the ledge on map 0.

Character names in this file are invented. The two shipped decree files carry the realm's own names.
"""

import contextlib
import math
import pathlib
import sqlite3
import unittest

from ephemeral import anchors as anchors_mod
from ephemeral import dbschema, judge, lint
from ephemeral.miniyaml import loads

ROOT = pathlib.Path(__file__).resolve().parent.parent
DECREES = ROOT / "data" / "decrees"
FIRST = DECREES / "molten-core-ten-seats-walk-from-the-stone-and-cross.yaml"
SECOND = DECREES / "molten-core-ten-seats-walk-from-the-stone-and-cross-bonkers.yaml"
# The ledge point and the 150 yard bound are the trial's own: no seat may begin within 150 yards of
# (-7610, -845) on map 0.
LEDGE_X = -7610.0
LEDGE_Y = -845.0
WITHIN_YARDS = 150.0
INVENTED = ("Zorv", "Brix", "Quynn", "Vexil", "Drok", "Pell")


def load(path):
    return loads(path.read_text(encoding="utf-8"))


def named(cast):
    """The cast entries that name one character, not a family or guild selector."""
    return [
        entry for entry in cast if not entry["who"].startswith(("family:", "guild:"))
    ]


class SecondStoneDecree(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.first = load(FIRST)
        cls.second = load(SECOND)
        cls.anchors = anchors_mod.Anchors.load()
        cls.schema = dbschema.Schema.load()

    def test_the_decree_proves_the_wow_overseer_trial_ticket_and_the_module_issue(self):
        # The trial is queued from the wow-overseer ticket that carries the Proof line; the decree
        # still proves the module issue the walk answers.
        targets = {(p.get("repo"), p.get("issue")) for p in self.second["proves"]}
        self.assertIn(("quadseven/wow-overseer", 5125), targets)
        self.assertIn(("quadseven/mod-overseer", 2037), targets)

    def new_precondition(self):
        first_names = {o["name"] for o in self.first["observe"]}
        added = [o for o in self.second["observe"] if o["name"] not in first_names]
        self.assertEqual(len(added), 1, "the second decree adds one observation")
        return added[0]

    def test_the_second_decree_lints_without_findings(self):
        self.assertEqual(lint.lint_path(SECOND, self.anchors, self.schema), [])

    def test_every_observation_of_the_first_is_kept_unchanged(self):
        first = {o["name"]: o for o in self.first["observe"]}
        second = {o["name"]: o for o in self.second["observe"]}
        for name, observation in first.items():
            with self.subTest(observation=name):
                self.assertIn(name, second)
                self.assertEqual(second[name], observation)

    def test_the_only_addition_is_a_start_precondition_of_zero_seats_near_the_ledge(
        self,
    ):
        observation = self.new_precondition()
        self.assertEqual(observation["role"], "precondition")
        self.assertEqual(observation["when"], "start")
        self.assertEqual(observation["expect"], {"scalar": "= 0"})

    def test_three_named_seats_are_replaced_by_three_level_60_seats(self):
        first_named = {e["who"]: e for e in named(self.first["cast"])}
        second_named = {e["who"]: e for e in named(self.second["cast"])}
        removed = set(first_named) - set(second_named)
        added = set(second_named) - set(first_named)
        self.assertEqual(len(removed), 3, removed)
        self.assertEqual(len(added), 3, added)
        self.assertEqual(
            set(first_named) & set(second_named), set(first_named) - removed
        )
        for name in sorted(added):
            with self.subTest(seat=name):
                self.assertEqual(second_named[name]["set"].get("level"), 60)
                self.assertTrue(second_named[name].get("ceiling", "").strip())

    def test_every_named_seat_has_the_family_seats_backpack_room(self):
        # The first decree gave its family entry this many free backpack slots. The named seats carry
        # the same room here so the raid bag step does not send one to a vendor across the lava.
        family_entry = next(
            e for e in self.first["cast"] if e["who"].startswith("family:")
        )
        room = family_entry["set"]["free_backpack_slots"]
        for entry in named(self.second["cast"]):
            with self.subTest(seat=entry["who"]):
                self.assertGreaterEqual(
                    entry["set"].get("free_backpack_slots", 0), room
                )

    def test_every_cast_member_has_a_group_and_a_raid_seat(self):
        cast = [entry["who"] for entry in self.second["cast"]]
        arrange = {k: v for step in self.second["arrange"] for k, v in step.items()}
        self.assertEqual(sorted(arrange["group"]["members"]), sorted(cast))
        seats = [seat["who"] for seat in arrange["raid_seats"]["seats"]]
        self.assertEqual(sorted(seats), sorted(cast))

    def count_near_the_ledge(self, positions):
        observation = self.new_precondition()
        with contextlib.closing(sqlite3.connect(":memory:")) as db:
            db.create_function("POW", 2, math.pow)
            db.create_function("SQRT", 1, math.sqrt)
            db.execute(
                "CREATE TABLE characters (guid INTEGER, name TEXT, map INTEGER, "
                "position_x REAL, position_y REAL)"
            )
            guids = []
            for index, (map_id, x, y) in enumerate(positions, 1):
                db.execute(
                    "INSERT INTO characters VALUES (?, ?, ?, ?, ?)",
                    (index, INVENTED[index % len(INVENTED)], map_id, x, y),
                )
                guids.append(index)
            rendered = judge.render_sql(
                observation["sql"], {"cast": ", ".join(str(g) for g in guids)}
            )
            (count,) = db.execute(rendered).fetchone()
            return count

    def test_the_ledge_precondition_counts_a_seat_at_the_ledge_and_not_one_past_150_yards(
        self,
    ):
        # 150 is the criterion's own bound: a seat exactly on it is within it, one yard past is not.
        self.assertEqual(self.count_near_the_ledge([(0, LEDGE_X, LEDGE_Y)]), 1)
        self.assertEqual(
            self.count_near_the_ledge([(0, LEDGE_X + WITHIN_YARDS, LEDGE_Y)]), 1
        )
        self.assertEqual(
            self.count_near_the_ledge([(0, LEDGE_X + WITHIN_YARDS + 1, LEDGE_Y)]),
            0,
        )
        self.assertEqual(
            self.count_near_the_ledge([(0, LEDGE_X - WITHIN_YARDS, LEDGE_Y)]), 1
        )
        self.assertEqual(
            self.count_near_the_ledge([(0, LEDGE_X - WITHIN_YARDS - 1, LEDGE_Y)]),
            0,
        )

    def test_the_ledge_precondition_ignores_another_map_and_accepts_the_stone(self):
        self.assertEqual(self.count_near_the_ledge([(1, LEDGE_X, LEDGE_Y)]), 0)
        map_id, _zone, x, y, _z, _orientation = self.anchors.position(
            "brm-meeting-stone"
        )
        self.assertEqual(self.count_near_the_ledge([(map_id, x, y)]), 0)

    def test_the_ledge_precondition_passes_all_seats_at_the_stone(self):
        map_id, _zone, x, y, _z, _orientation = self.anchors.position(
            "brm-meeting-stone"
        )
        seats = [(map_id, x, y) for _ in INVENTED]
        self.assertEqual(self.count_near_the_ledge(seats), 0)


if __name__ == "__main__":
    unittest.main()
