"""Quest 784, Vanquish the Betrayers: a quester can finish it, from the
ticket's world rows.

The ticket's ledger rows are stalls ("its objectives did not move for 2
hours of play") and one refused take ("the quest giver would not give it").
Its world rows are ordinary:

  784 Vanquish the Betrayers (Durotar, level 7, minimum level 3):
      creature 3128 x10 (Kul Tiras Sailor), 29 spawns on the quest's map;
      creature 3129 x8 (Kul Tiras Marine), 18 spawns on the quest's map;
      creature 3192 x1 (Lieutenant Benedict), 1 spawn on the quest's map.

The fixture carries those three objective rows (the npc/npc_count columns
questers.QUESTS_SQL reads) and those spawn counts (the rows
classquest.SPAWNS_SQL reads), and shows the planner path with nothing in
the way: the quester takes the quest walking close to the live giver (the
take step's near:1, as the giver-reach pin for quest 765 settled), hunts
each creature in turn, and hands the quest in. The rows give no creature
level, so the spawns carry level 0, which the world data uses for "not
given" (classquest.within_level keeps it). The giver, ender, spawn guids
and coordinates are fixture-only. No cause is keyed on a quest id: the
lane cannot read the live world, and such strings have claimed causes
the world database contradicts (#1953).

The rows give no creature level, but the classic world database they
mirror does: creature_template.maxlevel is 6 for the sailor, 7 for the
marine and 8 for Benedict. The second fixture carries those levels and
pins what the hunt ceiling (classquest.within_level, member level +
classquest.OVERLEVEL_MAX) does with them: the take band that
levelroute.ABOVE and questers.WORTH_BELOW draw from the quest's levels,
the objectives a level-5 holder hunts, that a holder below the last
objective waits for its levels and files no broken row (#1728), and
that a level-6 holder reaches Benedict.
"""

import unittest

import classquest
import questers
from test_questers import ORC, giver, mirra, quest, spawn

DUROTAR = 14
QUEST_ID, SAILOR, MARINE, BENEDICT = 784, 3128, 3129, 3192
GIVER = 8784


def betrayers_world():
    row = quest(QUEST_ID, DUROTAR, 7, min_level=3, title="Vanquish the Betrayers")
    row.update(
        npc1=SAILOR,
        npc_count1=10,
        npc2=MARINE,
        npc_count2=8,
        npc3=BENEDICT,
        npc_count3=1,
    )
    spawns = (
        [
            spawn(
                17840 + i, SAILOR, 100.0 + 10 * i, 0.0, level=0, name="Kul Tiras Sailor"
            )
            for i in range(29)
        ]
        + [
            spawn(
                17880 + i, MARINE, 500.0 + 10 * i, 0.0, level=0, name="Kul Tiras Marine"
            )
            for i in range(18)
        ]
        + [spawn(17920, BENEDICT, 800.0, 0.0, level=0, name="Lieutenant Benedict")]
    )
    return questers.catalogue(
        [row],
        [
            giver(QUEST_ID, "start", 9784, GIVER, 0, 0),
            giver(QUEST_ID, "end", 9784, GIVER, 0, 0),
        ],
        spawns,
        [],
        [{"quest": QUEST_ID, "kind": "creature", "entry": GIVER}],
        [{"quest": QUEST_ID, "kind": "creature", "entry": GIVER}],
    )


def quester(status=None, sailors=0, marines=0, benedicts=0, level=7):
    log = {} if status is None else {QUEST_ID: status}
    counts = (
        {}
        if status is None
        else {QUEST_ID: {SAILOR: sailors, MARINE: marines, BENEDICT: benedicts}}
    )
    return mirra(
        level=level,
        race=ORC,
        zone_id=DUROTAR,
        x=0.0,
        quest_log=log,
        quest_progress={QUEST_ID: sailors + marines + benedicts} if log else {},
        quest_objectives=counts,
    )


def level_world():
    """The same three objective rows at their world levels: 6, 7 and 8."""
    row = quest(QUEST_ID, DUROTAR, 7, min_level=3, title="Vanquish the Betrayers")
    row.update(
        npc1=SAILOR,
        npc_count1=10,
        npc2=MARINE,
        npc_count2=8,
        npc3=BENEDICT,
        npc_count3=1,
    )
    spawns = (
        [
            spawn(
                17840 + i, SAILOR, 100.0 + 10 * i, 0.0, level=6, name="Kul Tiras Sailor"
            )
            for i in range(29)
        ]
        + [
            spawn(
                17880 + i, MARINE, 500.0 + 10 * i, 0.0, level=7, name="Kul Tiras Marine"
            )
            for i in range(18)
        ]
        + [spawn(17920, BENEDICT, 800.0, 0.0, level=8, name="Lieutenant Benedict")]
    )
    return questers.catalogue(
        [row],
        [
            giver(QUEST_ID, "start", 9784, GIVER, 0, 0),
            giver(QUEST_ID, "end", 9784, GIVER, 0, 0),
        ],
        spawns,
        [],
        [{"quest": QUEST_ID, "kind": "creature", "entry": GIVER}],
        [{"quest": QUEST_ID, "kind": "creature", "entry": GIVER}],
    )


class VanquishTheBetrayers(unittest.TestCase):
    def test_the_world_rows_give_all_three_objectives_and_their_spawns(self):
        betrayers = betrayers_world().quest(QUEST_ID)
        self.assertEqual(betrayers.kills, ((SAILOR, 10), (MARINE, 8), (BENEDICT, 1)))
        counts = [
            sum(s.entry == e for s in betrayers.fields)
            for e in (SAILOR, MARINE, BENEDICT)
        ]
        self.assertEqual(counts, [29, 18, 1])

    def test_a_quester_at_the_quests_level_takes_it_close_to_the_giver(self):
        cat = betrayers_world()
        member = quester()
        self.assertTrue(questers.open_to(cat, member, QUEST_ID))
        move = questers.plan(cat, member, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TAKE, QUEST_ID))
        step = questers.step_for(member, move, 2000, cat.quest(QUEST_ID))
        self.assertEqual(step.rows[0].command, "take quest:784")
        self.assertEqual(
            step.walk.command,
            "walk-to-spawn creature:9784 near:1 max:2000",
        )

    def test_it_is_not_a_group_s_quest(self):
        betrayers = betrayers_world().quest(QUEST_ID)
        self.assertFalse(classquest.elite_only(betrayers))
        self.assertEqual(classquest.blocker_of(betrayers, quester())[0], "")

    def test_a_quester_holding_it_hunts_each_creature_in_turn(self):
        cat = betrayers_world()
        held = questers.STATUS_INCOMPLETE
        cases = (
            ({}, SAILOR, 10),
            ({"sailors": 10}, MARINE, 8),
            ({"sailors": 10, "marines": 8}, BENEDICT, 1),
        )
        for progress, target, count in cases:
            member = quester(held, **progress)
            move = questers.plan(cat, member, questers.Clock(), 0.0).move
            self.assertEqual((move.kind, move.quest), (classquest.HUNT, QUEST_ID))
            self.assertEqual(move.spot.entry, target)
            step = questers.step_for(member, move, 0.0, cat.quest(QUEST_ID))
            self.assertEqual(
                [row.command for row in step.rows],
                ["hunt-spawn creature:%d count:%d max:480" % (target, count)],
            )

    def test_a_quester_with_it_complete_hands_it_in_close_to_the_giver(self):
        cat = betrayers_world()
        member = quester(questers.STATUS_COMPLETE, sailors=10, marines=8, benedicts=1)
        move = questers.plan(cat, member, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, QUEST_ID))
        step = questers.step_for(member, move, 2000, cat.quest(QUEST_ID))
        self.assertEqual(
            step.walk.command,
            "walk-to-spawn creature:9784 near:1 max:2000",
        )

    def test_a_stall_in_the_ledger_is_one_attempt_not_a_fact_about_the_quest(self):
        cat = betrayers_world()
        reason = questers._broken_reason(
            cat.quest(QUEST_ID),
            cat.facts[QUEST_ID],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)
        state = questers.ledger_state("broken", reason)
        self.assertEqual(state, questers.LEDGER_STALLED)
        held = questers.known_broken("Mirra", {}, {("Mirra", QUEST_ID): state})
        self.assertEqual(held, frozenset())


class TheQuestAtItsWorldLevels(unittest.TestCase):
    """The same rows with the objectives at their world levels (6, 7, 8).

    Every expectation here is hand-worked from the quest's own levels and
    the documented gates: a quester takes a quest from four levels under it
    (min_level 3, and levelroute.ABOVE keeps 7 > 3 + 3 out while it admits
    4) to four levels over it (questers.WORTH_BELOW keeps 11, drops 12);
    the hunt ceiling keeps a spawn whose level is under member level +
    classquest.OVERLEVEL_MAX."""

    def test_the_take_band_runs_from_four_under_the_quest_to_four_over(self):
        cat = level_world()
        for level, wanted in ((3, False), (4, True), (11, True), (12, False)):
            with self.subTest(level=level):
                self.assertEqual(
                    questers.open_to(cat, quester(level=level), QUEST_ID), wanted
                )

    def test_a_level_below_an_objective_hunts_only_what_it_reaches(self):
        # A level-5 holder hunts level < 8: the nearest short objective's
        # spawn is a level-6 sailor, never the level-8 Benedict.
        cat = level_world()
        move = questers.plan(
            cat, quester(questers.STATUS_INCOMPLETE, level=5), questers.Clock(), 0.0
        ).move
        self.assertEqual((move.kind, move.quest), (classquest.HUNT, QUEST_ID))
        self.assertEqual((move.spot.entry, move.spot.level), (SAILOR, 6))

    def test_a_holder_below_the_last_objective_waits_and_does_not_stall(self):
        # Ten sailors and eight marines are dead and Benedict (level 8)
        # stands over a level-5 quester's ceiling. The quest waits for the
        # quester's levels (#1728): its stall clock does not run, so two
        # hours of play and more file no broken row and drop nothing. The
        # ticket's historical stall rows predate this protection.
        cat = level_world()
        member = quester(
            questers.STATUS_INCOMPLETE, sailors=10, marines=8, level=5
        )
        clock = questers.Clock()
        last = 0
        for minute in range(0, 241, 5):
            p = questers.plan(cat, member, clock, minute * 60.0, last_quest=last)
            self.assertEqual(p.broken, ())
            if p.move is not None:
                last = p.move.quest

    def test_a_level_that_reaches_the_last_objective_hunts_it(self):
        # Benedict spawns at level 8 and a level-6 holder's ceiling is 9,
        # so the last objective is hunted at count 1, toward its spawn.
        cat = level_world()
        member = quester(
            questers.STATUS_INCOMPLETE, sailors=10, marines=8, level=6
        )
        move = questers.plan(cat, member, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.HUNT, QUEST_ID))
        self.assertEqual(move.spot.entry, BENEDICT)
        step = questers.step_for(member, move, 0.0, cat.quest(QUEST_ID))
        self.assertEqual(
            [row.command for row in step.rows],
            ["hunt-spawn creature:3192 count:1 max:480"],
        )
        self.assertEqual(step.walk.command, "walk-to-spawn creature:17920 near:12")


if __name__ == "__main__":
    unittest.main()
