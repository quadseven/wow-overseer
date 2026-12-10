"""A quester on the roster is in no family (#3839).

Live, a quester is a random bot with no `overseer_roster` row. A proving world
logs a quester cast in through a roster row of its own, a family of one
(ephemeral/sqlgen.py `roster_login`). Read as a family, that row got the
family passes (town errand, guild jobs, campaign queue), and their town errand
held every questers' step, so no quest decree could pass. Measured in a quest
498 proving world on 2026-12-06: "guild class quest: Saelis held: the member
is on a town errand", then "family Saelis: The family is on job='town run'".
"""

import pathlib
import re
import unittest

import raidteams
import townslot

BRIDGE = (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text()


def roster(*rows):
    return [dict(name=n, family=f, lead=lead) for n, f, lead in rows]


# What the proving world's seed writes for a quester cast (family = its own
# name, not a lead), beside a real second family.
PROVING_ROSTER = roster(
    ("Saelis", "Saelis", 0),
    ("Oz", "Zug", 0),
    ("Zug", "Zug", 1),
)


class QuesterIsInNoFamily(unittest.TestCase):
    def test_saelis_is_a_quester(self):
        # The fixture's premise: Saelis is one of the approved questers.
        self.assertIn("Saelis", raidteams.quester_names())

    def test_a_quester_cast_row_is_no_family(self):
        got = townslot.other_cohorts(PROVING_ROSTER, (), ("Saelis",))
        self.assertEqual(
            [(c.key, c.leader, c.names) for c in got], [("Zug", "Zug", ("Oz", "Zug"))]
        )

    def test_without_questers_the_cast_row_is_still_a_family(self):
        # The old reading, kept for callers that pass no questers.
        got = townslot.other_cohorts(PROVING_ROSTER, ())
        self.assertEqual([c.key for c in got], ["Saelis", "Zug"])

    def test_a_quester_inside_a_real_family_leaves_the_rest_of_it(self):
        rows = roster(("Zug", "Zug", 1), ("Saelis", "Zug", 0))
        got = townslot.other_cohorts(rows, (), ("Saelis",))
        self.assertEqual([(c.key, c.names) for c in got], [("Zug", ("Zug",))])

    def test_every_bridge_caller_passes_the_questers(self):
        starts = [m.end() for m in re.finditer(r"townslot\.other_cohorts\(", BRIDGE)]
        self.assertEqual(len(starts), 3)
        for start in starts:
            # The call's arguments: up to the first line that closes it.
            args = BRIDGE[
                start : BRIDGE.index("\n", BRIDGE.index("quester_names", start))
            ]
            with self.subTest(at=start):
                self.assertLess(BRIDGE.index("quester_names", start) - start, 120)
                self.assertIn("raidteams.quester_names()", args)


if __name__ == "__main__":
    unittest.main()
