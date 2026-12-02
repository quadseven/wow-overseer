"""Quest 516, Beren's Peril (#3319): a quester can finish it, from the ticket's world rows.

The ticket's ledger rows are four stalls ("its objectives did not move for 2
hours of play"), two with every objective count at zero and two with the
quest no longer in the log. Its world rows are ordinary:

  516 Beren's Peril (Silverpine Forest, level 21, minimum level 16):
      creature 1974 x6 (Ravenclaw Drudger), 11 spawns on the quest's map;
      creature 1973 x6 (Ravenclaw Guardian), 12 spawns on the quest's map.

The fixture carries those two objective rows (the npc/npc_count columns
questers.QUESTS_SQL reads) and those spawn counts (the rows
classquest.SPAWNS_SQL reads), and shows the planner path with nothing in the
way: the quester takes the quest, hunts each creature in turn, and hands the
quest in. The rows give no creature level, so the spawns carry level 0, which
the world data uses for "not given" (classquest.within_level keeps it). The
giver, ender, spawn guids and coordinates are fixture-only. No cause is keyed
on a quest id: the lane cannot read the live world, and such strings have
claimed causes the world database contradicts (#1953).

What the fixture can show is a rule the planner broke for any quest: it kept
a spawn exactly classquest.OVERLEVEL_MAX (3) levels over the quester, while
the module's hunt refuses a target that many levels or more over the character
(OverseerDecisions::HuntGate, HUNT_LEVEL_GAP), so such a hunt never killed and
its objective never moved. The ticket's rows give no creature level, so the
levels in leveled_world are invented, and they name no cause for this quest.
"""

import re
import unittest

import classquest
import modsource
import questers
from test_questers import giver, mirra, quest, spawn

SILVERPINE = 130
ORC = 2
QUEST_ID, DRUDGER, GUARDIAN = 516, 1974, 1973
GIVER = 8516


def module_hunt_level_gap() -> int:
    """HUNT_LEVEL_GAP as the pinned module defines it: LoneLegLimits::levelGap."""
    text = modsource.read(modsource.DECISIONS_H)
    assert "HUNT_LEVEL_GAP = LoneLegLimits{}.levelGap;" in text
    block = re.search(r"struct LoneLegLimits\s*\{(.*?)\n\};", text, re.S).group(1)
    return int(re.search(r"uint32_t levelGap\{(\d+)\}", block).group(1))


def peril_world():
    row = quest(QUEST_ID, SILVERPINE, 21, min_level=16, title="Beren's Peril")
    row.update(npc1=DRUDGER, npc_count1=6, npc2=GUARDIAN, npc_count2=6)
    spawns = [
        spawn(
            15160 + i, DRUDGER, 100.0 + 10 * i, 0.0, level=0, name="Ravenclaw Drudger"
        )
        for i in range(11)
    ] + [
        spawn(
            15180 + i, GUARDIAN, 300.0 + 10 * i, 0.0, level=0, name="Ravenclaw Guardian"
        )
        for i in range(12)
    ]
    return questers.catalogue(
        [row],
        [
            giver(QUEST_ID, "start", 9516, GIVER, 0, 0),
            giver(QUEST_ID, "end", 9516, GIVER, 0, 0),
        ],
        spawns,
        [],
        [{"quest": QUEST_ID, "kind": "creature", "entry": GIVER}],
        [{"quest": QUEST_ID, "kind": "creature", "entry": GIVER}],
    )


def leveled_world(drudger_level, guardian_level):
    """Quest 516 with invented creature levels, for the hunt-gap tests only.

    Its own fixture so that peril_world stays the ticket's rows unchanged: the
    ticket gives no creature level, and these levels name no cause for it.
    """
    row = quest(QUEST_ID, SILVERPINE, 21, min_level=16, title="Beren's Peril")
    row.update(npc1=DRUDGER, npc_count1=6, npc2=GUARDIAN, npc_count2=6)
    spawns = [
        spawn(15260 + i, DRUDGER, 100.0 + 10 * i, 0.0, level=drudger_level)
        for i in range(3)
    ] + [
        spawn(15280 + i, GUARDIAN, 300.0 + 10 * i, 0.0, level=guardian_level)
        for i in range(3)
    ]
    starts = [{"quest": QUEST_ID, "kind": "creature", "entry": GIVER}]
    return questers.catalogue(
        [row],
        [
            giver(QUEST_ID, "start", 9516, GIVER, 0, 0),
            giver(QUEST_ID, "end", 9516, GIVER, 0, 0),
        ],
        spawns,
        [],
        starts,
        list(starts),
    )


def quester(status=None, drudgers=0, guardians=0):
    log = {} if status is None else {QUEST_ID: status}
    counts = (
        {} if status is None else {QUEST_ID: {DRUDGER: drudgers, GUARDIAN: guardians}}
    )
    return mirra(
        level=21,
        race=ORC,
        zone_id=SILVERPINE,
        x=0.0,
        quest_log=log,
        quest_progress={QUEST_ID: drudgers + guardians} if log else {},
        quest_objectives=counts,
    )


class BerensPeril(unittest.TestCase):
    def test_the_world_rows_give_both_objectives_and_their_spawns(self):
        peril = peril_world().quest(QUEST_ID)
        self.assertEqual(peril.kills, ((DRUDGER, 6), (GUARDIAN, 6)))
        counts = [sum(s.entry == e for s in peril.fields) for e in (DRUDGER, GUARDIAN)]
        self.assertEqual(counts, [11, 12])

    def test_a_quester_at_the_quests_level_takes_it(self):
        cat = peril_world()
        self.assertTrue(questers.open_to(cat, quester(), QUEST_ID))
        move = questers.plan(cat, quester(), questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TAKE, QUEST_ID))

    def test_it_is_not_a_group_s_quest(self):
        peril = peril_world().quest(QUEST_ID)
        self.assertFalse(classquest._elite_only(peril))
        self.assertEqual(classquest.blocker_of(peril, quester())[0], "")

    def test_a_quester_holding_it_hunts_the_drudgers_then_the_guardians(self):
        cat = peril_world()
        held = questers.STATUS_INCOMPLETE
        for done, target in ((0, DRUDGER), (6, GUARDIAN)):
            member = quester(held, drudgers=done)
            move = questers.plan(cat, member, questers.Clock(), 0.0).move
            self.assertEqual((move.kind, move.quest), (classquest.HUNT, QUEST_ID))
            self.assertEqual(move.spot.entry, target)
            step = questers.step_for(member, move, 0.0, cat.quest(QUEST_ID))
            self.assertEqual(
                [row.command for row in step.rows],
                ["hunt-spawn creature:%d count:6 max:480" % target],
            )

    def test_a_quester_with_it_complete_hands_it_in(self):
        cat = peril_world()
        member = quester(questers.STATUS_COMPLETE, drudgers=6, guardians=6)
        move = questers.plan(cat, member, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, QUEST_ID))

    def test_a_stall_in_the_ledger_is_one_attempt_not_a_fact_about_the_quest(self):
        cat = peril_world()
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


class TheHuntLevelGapIsTheModules(unittest.TestCase):
    """Invented creature levels: the ticket's rows give none."""

    def test_the_planners_gap_is_the_modules_hunt_gap(self):
        self.assertEqual(classquest.OVERLEVEL_MAX, module_hunt_level_gap())

    def test_a_spawn_the_module_would_refuse_is_not_hunted(self):
        gap = module_hunt_level_gap()
        cat = leveled_world(drudger_level=21 + gap, guardian_level=21 + gap)
        member = quester(questers.STATUS_INCOMPLETE)
        self.assertIsNone(questers.plan(cat, member, questers.Clock(), 0.0).move)

    def test_a_spawn_one_under_the_gap_is_hunted(self):
        gap = module_hunt_level_gap()
        cat = leveled_world(drudger_level=21 + gap, guardian_level=21 + gap - 1)
        member = quester(questers.STATUS_INCOMPLETE)
        move = questers.plan(cat, member, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.HUNT, QUEST_ID))
        self.assertEqual(move.spot.entry, GUARDIAN)


if __name__ == "__main__":
    unittest.main()
