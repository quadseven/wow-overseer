"""A level boat does not take a member away from its open class quest (#4431).

The ticket's rule: at the level cap no level crossing while the class quest has a
move to make; below the cap only inside the class quest leave; a raid order, the
attunement walk and the hearth after a death on the way still come first. The
members and rows here are invented.
"""

import pathlib
import unittest

import classquest
import guildjobs
import guildlevel
import guildroute
from test_attunestep import LOTHOS_SPOT
from test_classquest import book, who
from test_classquest_stall_release import take_failed
from test_guildlevel_open_quests import (
    AZSHARA,
    BARRENS,
    DUROTAR,
    FELWOOD,
    FERALAS,
    ORC,
    QUESTS,
    SILITHUS,
    TANARIS,
    UNGORO,
    WINTERSPRING,
    world,
)

ROOT = pathlib.Path(__file__).resolve().parents[1]
NAME = "Pebble"
KALIMDOR = 1
WORLD = world()
# Every Kalimdor hub zone whose quests reach the fifties: with these avoided, or
# done, the only fitting hubs lie over the sea.
HIGH_KALIMDOR = {AZSHARA, FELWOOD, FERALAS, SILITHUS, TANARIS, UNGORO, WINTERSPRING}
# A point on no hub, so a hearthstone there is bound in the row's own zone.
OFF_HUB = dict(home_map=KALIMDOR, home_x=3000.0, home_y=3000.0)
# The first Thunder Lizard of Path of Defense (1498) in test_classquest's book, at
# a point in Durotar.
CLASS_WALK = "walk-to-spawn creature:4788 "
LEVEL_BOAT = "cross-to-map map:0"
LEAVE = 120  # minutes a class quest leave lasts, from the ticket
BOUND = 30  # minutes the class quest has to leave death ground, the lead's bound


def done_in(zones):
    return frozenset(q["quest"] for q in QUESTS if q["zone"] in zones)


def seat(level=60, **over):
    """A warrior in Silithus on Path of Defense, its stone bound in Silithus."""
    base = dict(
        level=level,
        race=ORC,
        map_id=KALIMDOR,
        x=0.0,
        y=0.0,
        zone_id=SILITHUS,
        home_zone=SILITHUS,
        quests_done=frozenset({1505}),
        quest_log={1498: 3},
        rewarded=frozenset(),
        **OFF_HUB,
    )
    base.update(over)
    return who(NAME, **base)


def low(**over):
    """The same warrior below the cap, Kalimdor's high hubs done."""
    return seat(57, **{"rewarded": done_in(HIGH_KALIMDOR | {BARRENS}), **over})


def crossing(action, age, dest, refusal=""):
    return guildjobs.Recent(
        name=NAME,
        action=action,
        command="cross-to-map map:%d" % dest,
        age_minutes=age,
        status="error" if refusal else "applied",
        refusal=refusal,
        reason=refusal,
        dest=dest,
    )


def class_boat(age):
    return crossing(classquest.CROSS_ACTION, age, KALIMDOR)


FAILING = tuple(take_failed(age, NAME) for age in (5, 20, 40))


def plan(m, recent=(), avoided=frozenset(HIGH_KALIMDOR), now=0, since=None):
    return guildjobs.plan(
        [m],
        masters={"Cave": "Grug"},
        leveling=WORLD,
        cap=guildroute.FAR_WALK_YARDS,
        recent=recent,
        classes=book(),
        avoided={NAME: set(avoided)},
        now=now * 60.0,
        ashore_since=since,
    )


def commands(result):
    return [r.command for s in result.steps for r in (*s.rows, s.walk) if r]


class AtTheCap(unittest.TestCase):
    def test_a_seat_sent_home_goes_on_with_its_class_quest(self):
        (command,) = commands(plan(seat()))
        self.assertTrue(command.startswith(CLASS_WALK), command)

    def test_so_does_one_whose_boat_never_landed(self):
        died = crossing(guildlevel.CROSS_ACTION, 25, 0, classquest.CROSS_DIED_REFUSAL)
        (command,) = commands(plan(seat(), (died,)))
        self.assertTrue(command.startswith(CLASS_WALK), command)

    def test_it_holds_long_after_the_leave(self):
        (command,) = commands(plan(seat(), (class_boat(10 * LEAVE),)))
        self.assertTrue(command.startswith(CLASS_WALK), command)

    def test_a_class_step_that_failed_three_times_lets_the_boat_go(self):
        self.assertNotIn(LEVEL_BOAT, commands(plan(seat(), FAILING[1:])))
        self.assertEqual(commands(plan(seat(), FAILING)), [LEVEL_BOAT])

    def test_with_the_class_quest_done_the_boat_goes(self):
        done = seat(quests_done=frozenset({1505, 1498, 1818, 1819}), quest_log={})
        self.assertEqual(commands(plan(done)), [LEVEL_BOAT])

    def test_a_class_quest_on_the_death_ground_does_not_keep_it_there(self):
        result = plan(seat(), avoided=HIGH_KALIMDOR | {DUROTAR})
        self.assertEqual(commands(result), [LEVEL_BOAT])


class TheBound(unittest.TestCase):
    """The class quest has BOUND minutes to take the seat off the death ground."""

    def passes(self, minute, recent=()):
        since = {}
        plan(seat(), now=0, since=since)
        return commands(plan(seat(), recent, now=minute, since=since))

    def test_the_boat_goes_when_no_class_order_came(self):
        self.assertNotIn(LEVEL_BOAT, self.passes(BOUND - 1))
        self.assertEqual(self.passes(BOUND), [LEVEL_BOAT])

    def test_a_class_order_starts_the_minutes_again(self):
        young = self.passes(90, (take_failed(BOUND - 1, NAME),))
        self.assertNotIn(LEVEL_BOAT, young)
        old = self.passes(90, (take_failed(BOUND, NAME),))
        self.assertEqual(old, [LEVEL_BOAT])

    def test_an_old_order_does_not_spend_them_before_they_began(self):
        (command,) = commands(plan(seat(), (class_boat(600),), since={}))
        self.assertTrue(command.startswith(CLASS_WALK), command)

    def test_off_the_death_ground_they_begin_anew(self):
        since = {}
        plan(seat(), now=0, since=since)
        plan(seat(zone_id=BARRENS), now=20, since=since)
        self.assertEqual(since, {})

    def test_the_bridge_keeps_them_between_two_passes(self):
        source = (ROOT / "bridge.py").read_text(encoding="utf-8")
        self.assertIn("self._class_ashore_since: dict = {}", source)
        self.assertIn(
            'ashore_since=getattr(self, "_class_ashore_since", None),', source
        )


class BelowTheCap(unittest.TestCase):
    def go(self, *rows, m=None):
        return commands(plan(m or low(), FAILING + rows, avoided=()))

    def test_no_boat_inside_the_leave(self):
        self.assertNotIn(LEVEL_BOAT, self.go(class_boat(LEAVE - 1)))

    def test_after_the_leave_it_levels_again(self):
        self.assertEqual(self.go(class_boat(LEAVE)), [LEVEL_BOAT])

    def test_without_a_class_crossing_it_levels(self):
        self.assertEqual(self.go(), [LEVEL_BOAT])

    def test_a_walk_on_its_own_continent_goes_on_inside_the_leave(self):
        # Winterspring's quests are open again: a hub on the same shore.
        m = low(rewarded=done_in({SILITHUS, BARRENS}))
        (command,) = self.go(class_boat(LEAVE - 1), m=m)
        self.assertTrue(command.startswith("walk-to-spawn creature:"), command)
        self.assertFalse(command.startswith(CLASS_WALK), command)


class WhatStillComesFirst(unittest.TestCase):
    def test_a_seat_called_to_a_raid_may_cross(self):
        self.assertEqual(commands(plan(seat(raid_called=True))), [LEVEL_BOAT])

    def test_a_seat_with_its_attunement_to_do_may_cross(self):
        attune = guildjobs.with_attunement(
            [seat()], {NAME: "take quest:7848"}, LOTHOS_SPOT, {NAME}
        )[0]
        self.assertIsNotNone(attune.attune)
        kept = guildjobs._class_ashore_why(
            attune, book(), (), 0.0, None, HIGH_KALIMDOR, ()
        )
        self.assertEqual(kept, "")

    def test_the_hearth_after_a_death_on_the_way(self):
        died = crossing(guildlevel.CROSS_ACTION, 25, 0, classquest.CROSS_DIED_REFUSAL)
        m = seat(home_zone=1637, home_x=1500.0, home_y=-4400.0, class_ashore="stays")
        choice = guildlevel.Choice(cross_to=0, band=(55, 60), transport="the zeppelin")
        step, _doing, _note = guildjobs.level_cross_step(m, choice, "x", (died,))
        self.assertEqual([r.command for r in step.rows], ["use"])


if __name__ == "__main__":
    unittest.main()
