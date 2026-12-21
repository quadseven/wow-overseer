"""The stood-still hearth is not asked of a member standing where it is bound
(#4431).

WHY THIS EXISTS. The module refuses a hearth before the cast when the member
already stands within 40 yards of its bind (mod-overseer's
HEARTH_ARRIVED_YARDS and HearthWouldMoveNobody): "home is where the character
already stands", so it spends no hour of cooldown to travel zero yards. The
refusal is right, and its own comment names the answers: walk away or bind
somewhere else. The stood-still hearth (guildjobs.stood_still_step) asked it
anyway, every hour, of members that stood at their inns: Hrunt 15 times from
2026-12-16 to 2026-12-21 and Ekka 9 times from 2026-12-14. Each ask was a
no-op, and in the pass it was planned the hearth took the member's step, so
the rung below it never ran: Hrunt's class quest read "the member is doing
another job: Hrunt hearths home" at 04:59, 05:23, 05:39, 07:29, 08:02 and 09:14
on 2026-12-21. Now the planner reads the same distance first, asks no hearth,
lets the rungs below run (for Hrunt, the level walk out of a zone it has
outgrown), and says why in the pass's notes when no rung has a step.

The members and rows below are the recorded characters, character_homebind
and overseer_command rows of 2026-12-21.
"""

import re
import unittest

import guildjobs
import guildroute
import modsource
import standstill
from test_capped_home_outgrown import world
from test_guildlevel_open_quests import member

# Hrunt's stand at the 09:14 pass ("stood within 8 yards of one spot for 596
# minutes").
STOOD = 596

# Hrunt's hearth at 08:02, 72 minutes before the 09:14 pass: past the hearth's
# 60-minute cooldown, so the pass asks it again.
HRUNT_HEARTH = {
    "id": 2228558,
    "target_name": "Hrunt",
    "command": "use",
    "source": "guildjobs:hearth:Hrunt",
    "status": "error",
    "age": 72,
    "result": '{"outcome":"refused","reason":"home is where the character '
    'already stands","retry":"elsewhere","character":"Hrunt",'
    '"verdict":"unreadable","item":6948,"spell":8690,'
    '"home":{"map":0,"area":271,"x":-857.096,"y":-570.751,"z":11.0649},'
    '"from":{"map":0,"area":271,"x":-863.837,"y":-569.354,"z":11.0649},'
    '"now":null,"request":"use"}',
}


def recent(*rows):
    return guildjobs.recent_from_rows(rows)


def hrunt(**over):
    """Hrunt as read: a level 51 human warlock of Cave at Southshore in
    Hillsbrad Foothills, 6.9 yards from where its hearthstone is bound."""
    base = dict(
        level=51,
        race=1,
        class_id=9,
        map_id=0,
        zone_id=267,
        x=-863.837,
        y=-569.354,
        home_map=0,
        home_zone=271,
        home_x=-857.096,
        home_y=-570.751,
    )
    base.update(over)
    return member("Hrunt", **base)


def ekka(**over):
    """Ekka as read at its 04:59 hearth: a level 59 draenei priest of Cave at
    Nijel's Point in Desolace, 0.5 yards from its bind."""
    base = dict(
        level=59,
        race=11,
        class_id=5,
        map_id=1,
        zone_id=405,
        x=255.736,
        y=1253.6,
        home_map=1,
        home_zone=608,
        home_x=255.458,
        home_y=1253.97,
    )
    base.update(over)
    return member("Ekka", **base)


def hearth(m, rows=(HRUNT_HEARTH,), still=STOOD):
    return guildjobs.stood_still_step(m, still, recent(*rows), world())


class AMemberAtItsBind(unittest.TestCase):
    def test_hrunt_is_asked_no_hearth(self):
        self.assertIsNone(hearth(hrunt()))

    def test_ekka_is_asked_no_hearth(self):
        self.assertIsNone(hearth(ekka(), rows=()))

    def test_the_note_names_why(self):
        note = guildjobs.stood_at_home_note(
            hrunt(), STOOD, recent(HRUNT_HEARTH), world()
        )
        self.assertIn("Hrunt", note)
        self.assertIn("bound where it stands", note)
        self.assertIn("596 minutes", note)


class AMemberAwayFromItsBind(unittest.TestCase):
    """The distance is the module's own: anything the module would cast, the
    planner still asks."""

    def test_past_the_modules_40_yards_it_hearths(self):
        m = hrunt(x=-857.096 - 41.0, y=-570.751)
        step = hearth(m)
        self.assertIsNotNone(step)
        self.assertEqual(step.action, "hearth")
        self.assertEqual(guildjobs.stood_at_home_note(m, STOOD, (), world()), "")

    def test_on_another_map_at_the_same_coordinates_it_hearths(self):
        # The two continents share a coordinate space (HearthWouldMoveNobody
        # compares within one map only).
        self.assertIsNotNone(hearth(hrunt(map_id=1)))

    def test_with_its_home_unread_it_hearths_as_before(self):
        m = hrunt(home_map=None, home_x=None, home_y=None, home_zone=None)
        self.assertIsNotNone(hearth(m))

    def test_a_member_not_yet_due_gets_no_note(self):
        note = guildjobs.stood_at_home_note(
            hrunt(), standstill.STILL_MINUTES - 1, (), world()
        )
        self.assertEqual(note, "")


class TheModulesDistance(unittest.TestCase):
    def test_the_planner_reads_the_modules_hearth_arrived_yards(self):
        found = re.search(
            r"HEARTH_ARRIVED_YARDS = ([0-9.]+)f;",
            modsource.read(modsource.MODULE),
        )
        self.assertIsNotNone(found, "HEARTH_ARRIVED_YARDS not found in the module")
        self.assertEqual(guildjobs.HEARTH_HOME_YARDS, float(found.group(1)))


def planned(m, leveling):
    """The guild jobs pass for one member, as the bridge plans it."""
    return guildjobs.plan(
        [m],
        masters={"Cave": "Grug"},
        cap=guildroute.FAR_WALK_YARDS,
        still={m.name: STOOD},
        recent=recent(HRUNT_HEARTH),
        leveling=leveling,
    )


def actions(result, name="Hrunt"):
    return [s.action for s in result.steps if s.holder == name]


class TheWholePass(unittest.TestCase):
    def test_the_level_walk_the_hearth_shadowed_runs(self):
        # Level 51 in Hillsbrad Foothills, a zone it has outgrown: with no
        # hearth ahead of it, the level walk out of the zone is its step.
        self.assertEqual(actions(planned(hrunt(), world())), ["level"])

    def test_with_no_step_left_the_pass_says_why(self):
        # With the level world unread there is no level walk to make, so the
        # member gets no step, and the notes say the hearth was not asked.
        result = planned(hrunt(), None)
        self.assertEqual(actions(result), [])
        self.assertIn("bound where it stands", " ".join(result.notes))

    def test_away_from_its_bind_the_same_pass_hearths_it(self):
        moved = hrunt(x=-857.096 - 41.0)
        self.assertEqual(actions(planned(moved, world())), ["hearth"])
        self.assertEqual(actions(planned(moved, None)), ["hearth"])


if __name__ == "__main__":
    unittest.main()
