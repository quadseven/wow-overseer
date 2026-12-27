"""A hearth bound in a zone its owner keeps dying in is moved out of it (#4719).

A member binds in the zone whose quests fit its level, and that is often the
zone that kills it. Every escape then refused the stone, because it lands where
the member dies, and nothing moved it.
"""

import unittest

import guildjobs
import guildlevel
import guildroute
from test_death_loop_capped_bind_escape import NAME, at, hub, of, world
from test_guildlevel_bind import inn_of
from test_guildlevel_open_quests import SILITHUS, WINTERSPRING

LEVEL = 57
# Its hearth and its level walk are both spent for now, so the escape from
# death ground has no step and the pass comes to the inn.
WALKED = tuple(guildjobs.Recent(NAME, a, 5) for a in ("hearth", guildlevel.ACTION))


def plan(member, avoided=()):
    return of(
        guildjobs.plan(
            [member],
            masters={"Cave": "Grug", "Bonkers": "Zug"},
            leveling=world(),
            cap=guildroute.FAR_WALK_YARDS,
            loops={},
            recent=WALKED,
            avoided={NAME: tuple(avoided)},
        ),
        guildlevel.INN_ACTION,
    )


def outgrown(key, **over):
    """A levelling member at a hub, bound in a zone far under its level."""
    return at(key, level=LEVEL, home_map=0, home_x=None, home_y=None, home_zone=12)


class WhereItDoesNotBind(unittest.TestCase):
    def test_a_zone_that_fits_is_where_it_binds(self):
        steps = plan(outgrown("winterspring"))
        self.assertEqual([s.key for s in steps], [inn_of("winterspring-a")])

    def test_not_when_its_deaths_leave_that_zone_avoided(self):
        self.assertEqual(plan(outgrown("winterspring"), [WINTERSPRING]), [])

    def test_deaths_in_another_zone_do_not_stop_it(self):
        self.assertEqual(len(plan(outgrown("winterspring"), [SILITHUS])), 1)


class WhereItLeaves(unittest.TestCase):
    """At the level cap, bound in Silithus."""

    def test_a_home_on_death_ground_is_moved_at_the_next_hub(self):
        steps = plan(at("winterspring"), [SILITHUS])
        self.assertEqual([s.key for s in steps], [inn_of("winterspring-a")])
        self.assertIn("it keeps dying in Silithus, where it is bound", steps[0].said)

    def test_a_hub_whose_quests_do_not_fit_will_do(self):
        low = hub("westfall")
        member = at(
            "winterspring",
            map_id=low.point[0],
            x=low.point[1] + 5.0,
            y=low.point[2],
            zone_id=low.zone_id,
        )
        self.assertEqual(
            [s.key for s in plan(member, [SILITHUS])], [inn_of("westfall")]
        )
        self.assertEqual(plan(member), [])

    def test_never_from_one_death_ground_to_another(self):
        self.assertEqual(plan(at("winterspring"), [SILITHUS, WINTERSPRING]), [])

    def test_a_home_that_is_safe_stays(self):
        self.assertEqual(plan(at("winterspring"), [hub("westfall").zone_id]), [])


if __name__ == "__main__":
    unittest.main()
