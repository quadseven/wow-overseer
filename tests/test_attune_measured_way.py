"""The family's walk to Lothos follows the module's measured corridor.

A straight walk to his ledge crosses the lava of Blackrock Mountain, so the
death discs refuse it from outside. The one point on the corridor is let past
them, and only that point.
"""

import ast
import os
import re
import types
import unittest

import attunestep
import deathcells
import modsource
import places
import townslot
import travel

ROOT = os.path.join(os.path.dirname(__file__), "..")
with open(os.path.join(ROOT, "bridge.py")) as f:
    TREE = ast.parse(f.read())

HIS_GROUND = "at:0:-7508.6,-1039.8,181.0"
OUTSIDE = {"map_id": 0, "pos_x": -7215.0, "pos_y": -1249.0, "pos_z": 250.0}
LAVA = deathcells.Disc(0, -7619.2, -1058.1, 400.0, "lava", 225, surface_z=201.0)


def bridge_function(name, **space):
    node = next(
        n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name == name
    )
    ns = {
        "attunestep": attunestep,
        "deathcells": deathcells,
        "places": places,
        "travel": travel,
        "ECONOMY_ERRANDS": ("vendor",),
        "craft_supply": types.SimpleNamespace(VENDOR_ROLE="vendor"),
        "_fetch_death_discs": lambda: [LAVA],
        "_fetch_positions": lambda names: {n: OUTSIDE for n in names},
        "_nearest_keyword_spawn": lambda *_a: None,
        "_is_economy_aim": lambda _aim: True,
        **space,
    }
    exec(compile(ast.Module(body=[node], type_ignores=[]), "bridge.py", "exec"), ns)  # noqa: S102 - bridge.py's own function
    return ns[name]


class TheDiscs(unittest.TestCase):
    def test_the_corridor_point_is_let_past_and_nothing_else_is(self):
        refuse = bridge_function("_death_disc_refusal")
        self.assertEqual(refuse("Lead", attunestep.WAY_AIM), "")
        self.assertIn("225 lava deaths", refuse("Lead", HIS_GROUND))
        self.assertIn("225 lava deaths", refuse("Lead", "at:0:-7509.3,-1052.0,182.7"))

    def deaths(self, count):
        row = {
            "name": "Lead",
            "map_id": 0,
            "x": -7450.0,
            "y": -1100.0,
            "killer_type": "self",
            "killer_name": "",
        }
        standing = bridge_function(
            "_deadly_standing_aims", _fetch_recent_deaths=lambda _n: [row] * count
        )
        return standing(["Lead"], {"Lead": attunestep.WAY_AIM})

    def test_the_familys_own_deaths_on_the_way_still_end_the_walk(self):
        self.assertEqual(self.deaths(1), {})
        self.assertIn("2 deaths of the family", self.deaths(2)["Lead"])


class TheHop(unittest.TestCase):
    def ask(self, slot, aim, column, now):
        got = slot.want(
            claimant=attunestep.CLAIMANT,
            character="Lead",
            aim=aim,
            leader="Lead",
            column=column,
            retaskable=bridge_function("_retaskable_from")(aim),
            now=now,
            urgent=False,
        )
        if got.granted:
            slot.settle(got, True, now)
        return got

    def test_the_hop_does_not_wait_behind_the_walk_in(self):
        slot = townslot.Slot(releasable=lambda _aim: True)
        self.assertTrue(self.ask(slot, attunestep.WAY_AIM, "", 0.0).granted)
        self.assertTrue(self.ask(slot, HIS_GROUND, attunestep.WAY_AIM, 60.0).granted)

    def test_another_ground_point_still_waits(self):
        slot = townslot.Slot(releasable=lambda _aim: True)
        self.ask(slot, attunestep.WAY_AIM, "", 0.0)
        other = "at:0:-7215.0,-1249.0,250.0"
        self.assertFalse(self.ask(slot, other, attunestep.WAY_AIM, 60.0).granted)


class TheModulesTable(unittest.TestCase):
    def test_the_point_stands_on_the_modules_corridor(self):
        """An aim off the corridor is walked without it."""
        source = modsource.read(modsource.MODULE, encoding="utf-8")
        start = source.index('{"blackrock-depths", 0, 1466, 230,')
        row = source[start : source.index('{"', start + 2)]
        points = re.findall(r"\{(-[\d.]+)f, (-[\d.]+)f, ([\d.]+)f\}", row)
        self.assertIn(attunestep.WAY[1:], [tuple(map(float, p)) for p in points])


if __name__ == "__main__":
    unittest.main()
