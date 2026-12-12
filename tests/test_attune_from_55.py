"""A raid seat at 55 to 59 takes the Core attunement while levelling (#4211).

Attunement to the Core (Lothos Riftwaker) takes a level 55 character, and
Blackrock Depths, where the Core Fragment drops, suits 55 to 60, so a raid seat
starts the attunement once the quest admits it instead of levelling to 60
first. A seat below 55 stays "not yet" and never holds back one who can
(#2106). The attune hold before a guild run (#4158) stays at level 60 seats.
"""

import unittest
from dataclasses import replace
from unittest import mock

import attunestep
import guildjobs
import guildsocial as gs
from test_attunestep import QUESTS, SPAWN, member, raid_seat, seats_facts
from test_attune_before_guild_run import LOTHOS, due_seat
from test_guild_seat_bags import SEAT
from test_guildjobs import only_step, plan
from test_guildsocial import ATTUNEMENT_ROW, DOORS, MAGE
from test_guildsocial import mate as social_mate
from test_guildsocial_bridge import bridge
from test_seat_attunement import FakeConn, ready_seat, world


def sent(level, **over):
    (m,) = guildjobs.with_attunement(
        [raid_seat(level=level, **over)], {"Brug": "take quest:7848"}, LOTHOS
    )
    return m


class TheRungWalksALevellingSeatFrom55(unittest.TestCase):
    def test_a_level_57_seat_walks_to_lothos_and_takes_the_quest(self):
        m = sent(57)
        self.assertTrue(guildjobs.levelling_first(m))
        step = only_step(plan([m], cap=20000.0), "Brug")
        self.assertEqual(step.action, guildjobs.ATTUNE_ACTION)
        self.assertIn("walk-to-spawn creature:%d" % LOTHOS.spawn, step.walk.command)
        self.assertEqual(
            [(r.kind, r.command) for r in step.rows], [("quest", "take quest:7848")]
        )

    def test_a_level_55_seat_on_kalimdor_crosses_first(self):
        m = sent(55, map_id=1, x=1600.0, y=-4400.0)
        step = only_step(plan([m]), "Brug")
        self.assertEqual(step.action, guildjobs.ATTUNE_ACTION)
        self.assertEqual([r.command for r in step.rows], ["cross-to-map map:0"])

    def test_still_not_offline_dead_or_following(self):
        for over in ({"online": False}, {"follows": True}, {"alive": False}):
            step = only_step(plan([sent(57, **over)]), "Brug")
            self.assertNotEqual(
                getattr(step, "action", ""), guildjobs.ATTUNE_ACTION, over
            )


class TheLineNamesTheSeatsThatGo(unittest.TestCase):
    def test_a_56_goes_and_a_54_is_not_yet(self):
        got = attunestep.seat_moves(
            seats_facts([member("Crag", level=56), member("Dug", level=54)])
        )
        self.assertEqual(got.moves, {"Crag": "take quest:7848"})
        self.assertIn("Crag goes to Lothos Riftwaker", got.line)
        self.assertIn("not yet: Dug below level 55", got.line)
        self.assertNotIn("first", got.line)

    def test_the_quests_minimum_is_the_rows_own(self):
        self.assertEqual({q.min_level for q in QUESTS}, {55})
        self.assertEqual(SPAWN[0], LOTHOS.map_id)


class TheBridgeSendsA57(unittest.TestCase):
    def setUp(self):
        self.rows = world()
        for target, value in (
            ("_connect", lambda: FakeConn([], self.rows)),
            ("_SEAT_ATTUNE_SAID", {}),
        ):
            patch = mock.patch.object(bridge, target, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_the_raid_seats_line_says_a_57_goes_and_the_plan_sends_it(self):
        self.rows["FROM characters WHERE"] = [{"name": SEAT, "level": 57, "race": 1}]
        (m,), lines = bridge._seat_attunement([ready_seat(level=57)])
        self.assertEqual(m.attune.command, "take quest:7848")
        self.assertEqual(len(lines), 1)
        self.assertIn("%s goes to Lothos Riftwaker" % SEAT, lines[0])
        self.assertNotIn("level to 60 first", lines[0])
        self.assertNotIn("levels to 60 first", lines[0])
        step = only_step(plan([m], cap=20000.0), SEAT)
        self.assertEqual(step.action, guildjobs.ATTUNE_ACTION)

    def test_with_every_ready_seat_levelling_all_are_said_to_go(self):
        # The case test_attunestep pinned as "none go" before #4211: two seats
        # at 57 and 56, both levelling, both go and none is told to level first.
        self.rows["FROM characters WHERE"] = [
            {"name": SEAT, "level": 57, "race": 1},
            {"name": "Dug", "level": 56, "race": 1},
        ]
        seats = [ready_seat(level=57), replace(ready_seat(level=56), name="Dug")]
        self.assertTrue(all(guildjobs.levelling_first(m) for m in seats))
        got, lines = bridge._seat_attunement(seats)
        self.assertEqual(
            {m.name: m.attune.command for m in got},
            {SEAT: "take quest:7848", "Dug": "take quest:7848"},
        )
        self.assertEqual(len(lines), 1)
        self.assertIn("go to Lothos Riftwaker", lines[0])
        self.assertIn(SEAT, lines[0])
        self.assertIn("Dug", lines[0])
        self.assertNotIn("first", lines[0])

    def test_a_54_is_not_yet_and_given_no_walk(self):
        self.rows["FROM characters WHERE"] = [{"name": SEAT, "level": 54, "race": 1}]
        (m,), lines = bridge._seat_attunement([ready_seat(level=54)])
        self.assertIsNone(m.attune)
        self.assertIn("not yet: %s below level 55" % SEAT, lines[0])
        step = only_step(plan([m]), SEAT)
        self.assertNotEqual(getattr(step, "action", ""), guildjobs.ATTUNE_ACTION)


class AHolderAt55To59RunsBlackrockDepths(unittest.TestCase):
    def test_a_56_holder_needs_blackrock_depths(self):
        for level in (55, 56, 59):
            quests = gs.quests_by_name([ATTUNEMENT_ROW])["Seeker"]
            need = gs.attunement_need(
                social_mate("Seeker", level, MAGE).member, DOORS, "Alliance", quests
            )
            self.assertEqual(
                (need.keyword, need.quest, need.attunement),
                ("blackrock-depths", 7848, True),
                level,
            )


class TheHoldStaysAt60(unittest.TestCase):
    def test_a_levelling_seat_with_the_walk_is_not_due_for_the_hold(self):
        for level in (55, 57, 59):
            self.assertEqual(guildjobs.attune_due([due_seat(level=level)]), frozenset())
        self.assertEqual(guildjobs.attune_due([due_seat()]), frozenset({SEAT}))


if __name__ == "__main__":
    unittest.main()
