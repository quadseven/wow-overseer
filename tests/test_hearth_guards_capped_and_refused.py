"""The stood-still hearth reaches a capped member and a member refused at once
(#4431).

WHY THIS EXISTS. Read on the dev realm at 06:33 UTC on 2026-12-21: 25 guild
members had stood on one spot for an hour or more, most for 7 hours, and the
stood-still hearth (guildjobs.stood_still_step), their only way off the spot,
moved none of them. Two of its guards held them:

- THE CAP. 11 of the 25 were level 60, and the guard refused every member at
  guildlevel.LEVEL_CAP. Thog (Cave, 60) stood in Dun Morogh from 23:18 with no
  guild job row since a hearth and a refused level walk at 19:50. The danger a
  capped hearth carries is a home in a levelling hub the member has outgrown,
  among elites of its own level (#3501): there inn_step rebinds it first. A
  capped member bound in a capital, a starting land or a zone that still fits
  it now hearths like any other.
- A ROW REFUSED AT ONCE. The guard refused the hearth while the member had any
  non-hearth guild job row younger than its stand. Dakk's class walk was
  refused within a second at 06:01 ("the way to the spawn crosses the other
  side's ground"), so the row asked nothing that moved him, yet it held his
  hearth. A row the module refused no longer holds it; a row that ran (Crag's
  crossing, which rode for 30 minutes and timed out) or has not been answered
  yet still does.

The rows below are the recorded overseer_command rows, cut to the head the
pass reads.
"""

import unittest

import guildjobs
import guildlevel
import guildroute
from test_capped_home_outgrown import at, world
from test_guildlevel_open_quests import member

# Read time of the diagnosis: 2026-12-21 06:33 UTC. Thog and Dakk had stood on
# their spots since 23:18 the evening before.
STOOD = 435

THOG_HEARTH = {
    "id": 2220320,
    "target_name": "Thog",
    "command": "use",
    "source": "guildjobs:hearth:Thog",
    "status": "applied",
    "age": 643,
    "result": '{"outcome":"arrived","reason":"","retry":"","character":"Thog",'
    '"verdict":"arrived","item":6948,"spell":8690}',
}
THOG_LEVEL_WALK = {
    "id": 2220332,
    "target_name": "Thog",
    "command": "walk-to-spawn creature:573 max:20000",
    "source": "guildjobs:level:Thog",
    "status": "error",
    "age": 643,
    "result": '{"outcome":"refused","reason":"the way to the spawn crosses the '
    'other side\'s ground","retryable":false,"transient":false,"goal":"spawn"}',
}
DAKK_CLASS_WALK = {
    "id": 2227114,
    "target_name": "Dakk",
    "command": "walk-to-spawn creature:4664 max:20000",
    "source": "guildjobs:classquest-walk:Dakk",
    "status": "error",
    "age": 32,
    "result": '{"outcome":"refused","reason":"the way to the spawn crosses the '
    'other side\'s ground","retryable":false,"transient":false,"goal":"spawn"}',
}
# Ezzo's and Crag's recorded rows of the same pass, set on Dakk so each case
# changes one row.
EZZO_CROSSING = {
    "id": 2227856,
    "target_name": "Dakk",
    "command": "cross-to-map map:530",
    "source": "guildjobs:classquest-cross:Dakk",
    "status": "error",
    "age": 20,
    "result": '{"outcome":"refused","reason":"the realm already has as many '
    'crossings as it allows (Overseer.Cross.AtOnce)","retry":true,"map":530,'
    '"steps":0}',
}
CRAG_RIDE = {
    "id": 2227110,
    "target_name": "Dakk",
    "command": "ride-to-stop map:1 x:6341.4 y:557.7",
    "source": "guildjobs:classquest-cross:Dakk",
    "status": "unchanged",
    "age": 32,
    "result": '{"outcome":"timeout","reason":"the crossing took longer than it '
    'is allowed","retry":true,"map":1,"steps":354}',
}


def recent(*rows):
    return guildjobs.recent_from_rows(rows)


def thog(**over):
    """Thog as read at 06:33: a level 60 gnome warlock of Cave in Dun Morogh,
    bound at Kharanos in the starting lands."""
    base = dict(
        level=guildlevel.LEVEL_CAP,
        race=7,
        class_id=9,
        map_id=0,
        x=-5857.62,
        y=-118.56,
        zone_id=1,
        home_map=0,
        home_x=-6240.0,
        home_y=331.0,
        home_zone=1,
    )
    base.update(over)
    return member("Thog", **base)


def dakk(**over):
    """Dakk as read at 06:33: a level 46 draenei shaman of Cave in Darkshore."""
    base = dict(
        level=46,
        race=11,
        class_id=7,
        map_id=1,
        x=6547.94,
        y=923.39,
        zone_id=148,
    )
    base.update(over)
    return member("Dakk", **base)


def hearth(m, rows=(), leveling=None, still=STOOD):
    return guildjobs.stood_still_step(m, still, recent(*rows), leveling)


def planned(m, rows):
    """The member's steps in a whole guild jobs pass, as the bridge plans it."""
    result = guildjobs.plan(
        [m],
        masters={"Cave": "Grug"},
        cap=guildroute.FAR_WALK_YARDS,
        still={m.name: STOOD},
        recent=recent(*rows),
        leveling=world(),
    )
    return [s.action for s in result.steps if s.holder == m.name]


class TheWholePass(unittest.TestCase):
    def test_thog_and_dakk_are_planned_their_hearth(self):
        self.assertEqual(planned(thog(), (THOG_HEARTH, THOG_LEVEL_WALK)), ["hearth"])
        self.assertEqual(planned(dakk(), (DAKK_CLASS_WALK,)), ["hearth"])


class ACappedMember(unittest.TestCase):
    def test_bound_in_the_starting_lands_it_hearths_home(self):
        step = hearth(thog(), (THOG_HEARTH, THOG_LEVEL_WALK), world())
        self.assertIsNotNone(step)
        self.assertEqual(step.action, "hearth")
        self.assertIn("level 60", step.said)

    def test_bound_at_a_hub_it_has_outgrown_it_does_not(self):
        # Bound at Revantusk Village in The Hinterlands, standing in
        # Winterspring: inn_step rebinds it first, so the hearth never lands it
        # among elites of its own level (#3501).
        m = at("winterspring")
        self.assertIsNotNone(
            guildjobs.inn_step(m, world(), (), guildroute.FAR_WALK_YARDS),
            "inn_step is its way out",
        )
        self.assertIsNone(hearth(m, leveling=world()))

    def test_bound_where_it_still_fits_it_hearths_home(self):
        m = at("silithus", home_key="winterspring", home_zone=None)
        self.assertIsNotNone(hearth(m, leveling=world()))

    def test_with_the_level_world_unread_it_does_not(self):
        self.assertIsNone(hearth(thog(), leveling=None))

    def test_with_its_home_unread_it_does_not(self):
        m = thog(home_map=None, home_x=None, home_y=None, home_zone=None)
        self.assertIsNone(hearth(m, leveling=world()))


class AMemberRefusedAtOnce(unittest.TestCase):
    def test_a_class_walk_refused_within_a_second_does_not_hold_the_hearth(self):
        step = hearth(dakk(), (DAKK_CLASS_WALK,))
        self.assertIsNotNone(step)
        self.assertEqual(step.action, "hearth")

    def test_a_crossing_refused_for_the_realm_cap_does_not_hold_it(self):
        self.assertIsNotNone(hearth(dakk(), (EZZO_CROSSING, DAKK_CLASS_WALK)))

    def test_a_crossing_that_rode_and_timed_out_still_holds_it(self):
        self.assertIsNone(hearth(dakk(), (CRAG_RIDE, DAKK_CLASS_WALK)))

    def test_a_row_not_yet_answered_still_holds_it(self):
        pending = dict(DAKK_CLASS_WALK, status="pending", result=None)
        self.assertIsNone(hearth(dakk(), (pending,)))

    def test_an_applied_row_still_holds_it(self):
        self.assertIsNone(hearth(dakk(), (dict(CRAG_RIDE, status="applied"),)))


if __name__ == "__main__":
    unittest.main()
