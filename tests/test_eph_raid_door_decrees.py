"""The Molten Core decrees seed outside any instance (issue 3603).

They stood the cast at areatrigger 2886, the trigger deep inside Blackrock
Depths, and arranged no instance, so the seed refused every run. The raid
module's door is on map 0: the way-out landing of areatrigger_teleport 2890,
which is also the captured anchor `moltencore-raid-staging`.
"""

import pathlib
import unittest

from ephemeral import anchors as anchors_mod
from ephemeral.compiler import compile_seed
from ephemeral.miniyaml import loads
from test_eph_seed import SCHEMA, FakeResolver

DECREES = pathlib.Path(__file__).resolve().parent.parent / "data" / "decrees"
RAID = (
    "raid-order-seats-arrive-at-door",
    "raid-straggler-summon-at-stone",
    "raid-first-kill-forms-from-eligible-seats",
    "molten-core-order-refuses-unavailable",
)


class World(FakeResolver):
    """The names these decrees cast. Areatrigger 2886 stays where it is, on
    map 230, so a decree that goes back to it fails to seed here too."""

    def __init__(self):
        super().__init__()
        self.chars = {
            name: guid
            for guid, name in enumerate(
                ("Grug", "Ugga", "Zug", "Uzza", "Swoleblood", "Workwork"), 1
            )
        }
        self.fam = {
            "grug": [(1, "Grug", True), (2, "Ugga", False)],
            "zug": [(3, "Zug", True), (4, "Uzza", False)],
        }
        spot = {"guid": 1, "map": 1, "zone": 17, "x": 1.0, "y": 1.0, "z": 1.0, "o": 0.0}
        self.creatures = {"Gazlowe": [spot]}

    def areatrigger(self, trigger_id):
        if trigger_id == 2886:
            return {"map": 230, "x": 1.0, "y": 1.0, "z": 1.0, "o": 0.0}
        return None


class RaidDoorDecreesSeed(unittest.TestCase):
    def test_each_raid_decree_seeds_with_no_instance(self):
        anchors = anchors_mod.Anchors.load()
        for name in RAID:
            with self.subTest(decree=name):
                doc = loads((DECREES / (name + ".yaml")).read_text(encoding="utf-8"))
                compile_seed(doc, World(), SCHEMA, anchors)

    def test_no_raid_decree_judges_the_door_inside_blackrock_depths(self):
        for name in RAID:
            with self.subTest(decree=name):
                text = (DECREES / (name + ".yaml")).read_text(encoding="utf-8")
                self.assertNotIn("2886", text)


class TheRankUpDecreeNamesATrainer(unittest.TestCase):
    def test_no_placeholder_creature(self):
        doc = loads((DECREES / "profession-rank-up-at-75.yaml").read_text("utf-8"))
        name = doc["cast"][0]["set"]["at"]["creature"]
        self.assertEqual(name, "Therum Deepforge")


if __name__ == "__main__":
    unittest.main()
