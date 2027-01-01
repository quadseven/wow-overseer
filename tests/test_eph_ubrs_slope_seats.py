"""The Upper Spire slope decree gives every seat the backpack room its raid needs.

The first trial sent full-bagged guild seats to a vendor before the raid formed, so five seats
never reached the Spire's door. The raid's bag step runs for a seat under the bag floor, and the
decree grants its family seats free backpack slots so it does not. Every named seat must carry
the same room. Character names in this file are invented.
"""

import pathlib
import unittest

from ephemeral import anchors as anchors_mod
from ephemeral import dbschema, lint
from ephemeral.miniyaml import loads

ROOT = pathlib.Path(__file__).resolve().parent.parent
DECREE = ROOT / "data" / "decrees" / "ubrs-ten-seats-climb-the-slope-and-cross.yaml"


class SpireSeatRoom(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = loads(DECREE.read_text(encoding="utf-8"))

    def test_the_decree_lints_without_findings(self):
        findings = lint.lint_path(
            DECREE, anchors_mod.Anchors.load(), dbschema.Schema.load()
        )
        self.assertEqual(findings, [])

    def test_every_seat_carries_the_family_seats_backpack_room(self):
        cast = self.doc["cast"]
        self.assertTrue(cast)
        room = max(entry["set"].get("free_backpack_slots", 0) for entry in cast)
        self.assertGreater(room, 0, "the family seats set the room the raid needs")
        for entry in cast:
            with self.subTest(seat=entry["who"]):
                self.assertGreaterEqual(
                    entry["set"].get("free_backpack_slots", 0),
                    room,
                )


if __name__ == "__main__":
    unittest.main()
