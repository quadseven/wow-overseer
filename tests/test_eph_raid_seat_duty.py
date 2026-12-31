"""A trial's seat may carry the duty the raid plan gives it (mod-overseer #1459).

The module makes the lineup's off tanks raid assistants, so that the raid's
tactics count them before any other tank, and it reads that duty from
`overseer_raid_seat.duty`. A lineup seeded without it has no marked off tank.
"""

import pathlib
import unittest

from ephemeral import anchors as anchors_mod
from ephemeral import lint
from ephemeral.compiler import compile_seed
from ephemeral.miniyaml import loads
from test_eph_seed import SCHEMA, FakeResolver

DECREES = pathlib.Path(__file__).resolve().parent.parent / "data" / "decrees"
ANCHORS = anchors_mod.Anchors.load()


def seat_rows(**seat):
    """The lineup rows of a shipped trial whose one seat entry is changed."""
    text = (DECREES / "raid-under-quorum-at-door.yaml").read_text(encoding="utf-8")
    doc = loads(text)
    entry = {"who": "family:grug", "role": "dps"} | seat
    next(a for a in doc["arrange"] if "raid_seats" in a)["raid_seats"]["seats"] = [
        entry
    ]
    plan = compile_seed(doc, FakeResolver(), SCHEMA, ANCHORS)
    return [
        s.sql
        for s in plan.statements
        if s.sql.startswith("INSERT") and "`overseer_raid_seat`" in s.sql
    ]


def problems(role, duty):
    found = lint._Lint(ANCHORS, SCHEMA)
    seat = {"who": "Grug", "role": role, "duty": duty}
    spec = {"family": "Grug", "keyword": "moltencore", "seats": [seat]}
    lint._arrange_raid_seats(found, "arrange", spec, ["Grug"])
    return [str(f) for f in found.findings]


class SeatDuty(unittest.TestCase):
    def test_the_seed_writes_the_duty_of_a_seat_that_has_one(self):
        rows = seat_rows(role="tank", duty="off tank")
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertIn("`duty`", row)
            self.assertIn("'off tank'", row)

    def test_a_seat_without_a_duty_is_written_as_before(self):
        for row in seat_rows():
            self.assertNotIn("duty", row)

    def test_lint_takes_each_duty_the_raid_plan_uses(self):
        for role, duty in (
            ("tank", "main tank"),
            ("tank", "off tank"),
            ("healer", "healer"),
            ("dps", "melee"),
            ("dps", "ranged"),
            ("dps", "caster"),
        ):
            with self.subTest(duty=duty):
                self.assertEqual(problems(role, duty), [])

    def test_lint_refuses_an_unknown_duty_and_one_of_another_role(self):
        for role, duty in (
            ("tank", "tank"),
            ("tank", ""),
            ("tank", None),
            ("dps", "off tank"),
            ("tank", "healer"),
            (["tank"], "off tank"),
        ):
            with self.subTest(role=role, duty=duty):
                self.assertTrue(problems(role, duty))


if __name__ == "__main__":
    unittest.main()
