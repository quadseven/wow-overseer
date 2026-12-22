"""An islander whose boat the module refuses hearths home off the island.

Read on the dev realm on 2026-12-09: 13 guild members stood on Teldrassil
(zones 141 and 1657) and every class quest boat ride they were planned from it
(`ride-to-stop map:1 x:6341.4 y:557.7`) came back "no transport the module
knows sails from this map to that map for this faction" (mod-overseer#1481).
Nine of them had hearthstones bound off the island: Hrunt and Fuggo in map 0
zone 271, Gorrk in map 0 zone 108, Cronk and Ezzo in Theramore on the
Kalimdor mainland of map 1. The bridge held each one on the wall for six hours
and asked the same boat again, for days, while one hearthstone use would have
put it on ground the module can walk and sail from. Crag and Pokka, bound in
Teldrassil itself, have no such way out and stay held with the wall named.

These tests use those members' positions and binds.
"""

import types
import unittest

import classquest
import guildjobs
import weaponskill
from test_classquest import class_plan, who
from test_classquest_across_water import WALL, boat_row, recent

# A class quest spot on the Kalimdor mainland of map 1.
MAINLAND_SPOT = guildjobs.Spot("creature", 19732, 1, -282.0, -4164.0, "Giver")
MOVE = types.SimpleNamespace(quest=1505, said="takes the class quest")


def hrunt(**over):
    """Hrunt as read: map 1 zone 141, bound in map 0 zone 271."""
    base = dict(
        map_id=1,
        zone_id=141,
        x=9905.6,
        y=999.5,
        home_map=0,
        home_zone=271,
        home_x=-857.1,
        home_y=-570.8,
    )
    base.update(over)
    return who("Hrunt", **base)


def cronk():
    """Cronk as read on 2026-12-09 (characters and character_homebind): it
    STANDS in Darnassus on the island (map 1 zone 1657, 9935.9, 2514.7) and its
    hearthstone is BOUND in Theramore on map 1's mainland (zone 513, -3616.1,
    -4470.8). The two grounds are pinned below, off the Teldrassil box."""
    return who(
        "Cronk",
        map_id=1,
        zone_id=1657,
        x=9935.9,
        y=2514.7,
        home_map=1,
        home_zone=513,
        home_x=-3616.1,
        home_y=-4470.8,
    )


def crag(**over):
    """Crag as read: in Darnassus, bound in Teldrassil (zone 141)."""
    base = dict(
        map_id=1,
        zone_id=1657,
        x=9924.3,
        y=2316.4,
        home_map=1,
        home_zone=141,
        home_x=10311.3,
        home_y=832.5,
    )
    base.update(over)
    return who("Crag", **base)


def walled(name):
    return boat_row(name, 30, WALL, "error")


def hearth_row(name, age):
    return {
        "id": 700 + age,
        "target_name": name,
        "command": "use",
        "source": guildjobs.source_for("hearth", name),
        "status": "applied",
        "age": age,
        "result": "",
    }


def step_for(member, *rows):
    return guildjobs.class_boat_step(member, MOVE, MAINLAND_SPOT, recent(*rows))


class OffTheWall(unittest.TestCase):
    def test_a_walled_islander_bound_on_another_map_hearths(self):
        step, _said, note = step_for(hrunt(), walled("Hrunt"))
        self.assertIsNotNone(step)
        self.assertEqual(step.action, "hearth")
        self.assertEqual(step.rows[0].kind, "hearth")
        self.assertEqual(step.rows[0].command, "use")
        self.assertEqual(step.rows[0].source, guildjobs.source_for("hearth", "Hrunt"))
        self.assertIn("map 0", step.said)
        self.assertIn(WALL, note)

    def test_a_walled_islander_bound_on_the_mainland_of_its_map_hearths(self):
        m = cronk()
        # The read rows themselves: standing on the island, bound off it.
        self.assertEqual(weaponskill.ground_of(m.map_id, m.x, m.y), "Teldrassil")
        self.assertEqual(
            weaponskill.ground_of(m.home_map, m.home_x, m.home_y),
            weaponskill.MAINLAND,
        )
        step, _said, _note = step_for(m, walled("Cronk"))
        self.assertIsNotNone(step)
        self.assertEqual(step.action, "hearth")

    def test_a_walled_islander_bound_on_the_island_is_held_with_the_wall(self):
        step, said, note = step_for(crag(), walled("Crag"))
        self.assertIsNone(step)
        self.assertEqual(said, "")
        self.assertIn("no boat step available", note)
        self.assertIn("bound on the island", note)

    def test_a_hearth_used_inside_the_hour_holds_with_the_wall(self):
        step, _said, note = step_for(hrunt(), walled("Hrunt"), hearth_row("Hrunt", 20))
        self.assertIsNone(step)
        self.assertIn("no boat step available", note)

    def test_an_unknown_bind_is_held_with_the_wall(self):
        member = hrunt(home_map=None, home_x=None, home_y=None)
        step, _said, note = step_for(member, walled("Hrunt"))
        self.assertIsNone(step)
        self.assertIn("no boat step available", note)

    def test_an_unwalled_islander_still_takes_the_boat(self):
        step, _said, _note = step_for(hrunt())
        self.assertEqual(
            step.rows[0].command,
            classquest.ride_command(1, *classquest.ISLAND_BOAT_STOP),
        )

    def test_a_dead_islander_is_not_hearthed(self):
        step, _said, note = step_for(hrunt(alive=False), walled("Hrunt"))
        self.assertIsNone(step)
        self.assertIn("is dead", note)


class ThroughThePlan(unittest.TestCase):
    def test_the_guild_pass_writes_the_hearth_for_a_walled_islander(self):
        member = hrunt(quests_done=frozenset({1505}))
        result = class_plan([member], recent=recent(walled("Hrunt")))
        hearths = [
            s
            for s in result.steps
            if s.holder == "Hrunt" and any(r.kind == "hearth" for r in s.rows)
        ]
        self.assertEqual(len(hearths), 1)
        self.assertEqual(hearths[0].rows[0].command, "use")

    def test_the_guild_pass_holds_a_walled_islander_bound_on_the_island(self):
        member = crag(quests_done=frozenset({1505}))
        result = class_plan([member], recent=recent(walled("Crag")))
        self.assertEqual(
            [s for s in result.steps if any(r.kind == "hearth" for r in s.rows)], []
        )


if __name__ == "__main__":
    unittest.main()
