"""Quest 527, Battle of Hillsbrad (#3321): a quester can finish it, from the ticket's world rows.

The ticket's ledger rows are two stalls ("its objectives did not move for 2
hours of play") with every objective count at zero. Its world rows:

  527 Battle of Hillsbrad (Hillsbrad Foothills, level 24, minimum level 19):
      creature 2266 x6 (Hillsbrad Farmer), 23 spawns on the quest's map;
      creature 2360 x6 (Hillsbrad Farmhand), 23 spawns;
      creature 232 x1 (Farmer Ray), 1 spawn;
      creature 2403 x1 (Farmer Getz), 1 spawn.

The fixture carries those four objective rows (the npc/npc_count columns
questers.QUESTS_SQL reads) and those spawn counts (the rows
classquest.SPAWNS_SQL reads). The giver, ender, spawn guids and coordinates
are fixture-only. No cause is keyed on a quest id: the lane cannot read the
live world, and such strings have claimed causes the world contradicts (#1953).
"""

import unittest

import classquest
import questers
from test_questers import giver, mirra, quest, spawn

HILLSBRAD = 267
ORC = 2
QUEST_ID = 527
FARMER, FARMHAND, RAY, GETZ = 2266, 2360, 232, 2403
OBJECTIVES = ((FARMER, 6), (FARMHAND, 6), (RAY, 1), (GETZ, 1))
GIVER = 8527


def battle_world():
    row = quest(QUEST_ID, HILLSBRAD, 24, min_level=19, title="Battle of Hillsbrad")
    for slot, (entry, count) in enumerate(OBJECTIVES, 1):
        row["npc%d" % slot] = entry
        row["npc_count%d" % slot] = count
    spawns = []
    for n, (entry, _) in enumerate(OBJECTIVES):
        total = 23 if entry in (FARMER, FARMHAND) else 1
        spawns += [
            spawn(16000 + 100 * n + i, entry, 100.0 * n + 5 * i, 0.0, level=0)
            for i in range(total)
        ]
    return questers.catalogue(
        [row],
        [
            giver(QUEST_ID, "start", 9527, GIVER, 0, 0),
            giver(QUEST_ID, "end", 9527, GIVER, 0, 0),
        ],
        spawns,
        [],
        [{"quest": QUEST_ID, "kind": "creature", "entry": GIVER}],
        [{"quest": QUEST_ID, "kind": "creature", "entry": GIVER}],
    )


def quester(status=None, counts=None):
    log = {} if status is None else {QUEST_ID: status}
    counts = counts or {}
    return mirra(
        level=24,
        race=ORC,
        zone_id=HILLSBRAD,
        x=0.0,
        quest_log=log,
        quest_progress={QUEST_ID: sum(counts.values())} if log else {},
        quest_objectives={QUEST_ID: {e: counts.get(e, 0) for e, _ in OBJECTIVES}}
        if log
        else {},
    )


class BattleOfHillsbrad(unittest.TestCase):
    def test_the_world_rows_give_four_objectives_and_their_spawns(self):
        battle = battle_world().quest(QUEST_ID)
        self.assertEqual(battle.kills, OBJECTIVES)
        counts = [sum(s.entry == e for s in battle.fields) for e, _ in OBJECTIVES]
        self.assertEqual(counts, [23, 23, 1, 1])

    def test_a_quester_at_the_quests_level_takes_it(self):
        move = questers.plan(battle_world(), quester(), questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TAKE, QUEST_ID))

    def test_a_quester_holding_it_hunts_each_objective_in_turn(self):
        cat = battle_world()
        done = {}
        for entry, count in OBJECTIVES:
            member = quester(questers.STATUS_INCOMPLETE, dict(done))
            move = questers.plan(cat, member, questers.Clock(), 0.0).move
            self.assertEqual((move.kind, move.quest), (classquest.HUNT, QUEST_ID))
            self.assertEqual(move.spot.entry, entry)
            step = questers.step_for(member, move, 0.0, cat.quest(QUEST_ID))
            self.assertEqual(
                [row.command for row in step.rows],
                ["hunt-spawn creature:%d count:%d max:480" % (entry, count)],
            )
            done[entry] = count

    def test_a_quester_with_it_complete_hands_it_in(self):
        counts = dict(OBJECTIVES)
        member = quester(questers.STATUS_COMPLETE, counts)
        move = questers.plan(battle_world(), member, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, QUEST_ID))


if __name__ == "__main__":
    unittest.main()
