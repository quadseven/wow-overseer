"""Quests 246, 267 and 276 (#2288, #2351, #2451): a quester can finish each, from the world's own rows.

Each ticket's ledger rows are stalls ("its objectives did not move for 2 hours
of play") and one refused take ("no giver of that quest in reach"). Every one
of those rows is dated before the stall clock stopped counting a quest that
waits its turn (#1809, 2026-11-02) or before the take and hand-in were written
only with the giver in reach (#3433). Read-only against the realm, the world
rows of the three quests are ordinary:

  246 Assessing the Threat (Redridge, level 17): kill creature 423 x10 and
      creature 424 x6; both stand on the quest's map, 18 and 17 spawns.
  267 The Trogg Threat (Loch Modan, level 12): item 2536 x8, dropped by nine
      creature entries (one drop chance of 38 on each), 220 spawns on the map.
  276 Tramping Paws (Wetlands, level 21): kill creature 1007 x15 and creature
      1008 x10; both stand on the quest's map, 32 and 34 spawns.

These fixtures carry those objective rows, with one pack of spawns each, and
show the planner path with nothing in the way: the quester takes the quest,
hunts the creature the objective names, and hands the quest in. The giver,
ender, spawn guid and coordinates are fixture-only. No cause is keyed on a
quest id: the lane cannot read the live world, and such strings have claimed
causes the world database contradicts (#1953).
"""

import unittest

import classquest
import questers
from test_questers import giver, mirra, quest, spawn, world

REDRIDGE, LOCH_MODAN, WETLANDS = 44, 38, 11
# The base world's own quests, done, so the plan is about the quest under test.
OTHERS = frozenset({1, 2, 3, 4, 5, 6, 7, 20, 21, 30, 31})


def kill_world(qid, zone, level, min_level, kills, spawns, title):
    row = quest(qid, zone, level, min_level=min_level, title=title)
    row.update(npc1=kills[0][0], npc_count1=kills[0][1])
    row.update(npc2=kills[1][0], npc_count2=kills[1][1])
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(qid, "start", 91970 + qid, 92480 + qid, 0, 0),
            giver(qid, "end", 91970 + qid, 92480 + qid, 0, 0),
        ],
        extra_spawns=spawns,
    )


def item_world(qid, zone, level, min_level, item, count, droppers, spawns, title):
    row = quest(qid, zone, level, min_level=min_level, title=title)
    row.update(item1=item, item_count1=count)
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(qid, "start", 91970 + qid, 92480 + qid, 0, 0),
            giver(qid, "end", 91970 + qid, 92480 + qid, 0, 0),
        ],
        extra_spawns=spawns,
        extra_loot=[{"item": item, "entry": e} for e in droppers],
    )


THREAT = (
    246,
    kill_world(
        246,
        REDRIDGE,
        17,
        11,
        [(423, 10), (424, 6)],
        [
            spawn(7423, 423, 100.0, 0.0, level=16, name="Redridge Mongrel"),
            spawn(7424, 424, 140.0, 0.0, level=17, name="Redridge Poacher"),
        ],
        "Assessing the Threat",
    ),
    REDRIDGE,
    15,
)
TROGGS = (
    267,
    item_world(
        267,
        LOCH_MODAN,
        12,
        10,
        2536,
        8,
        [1161, 1162, 1163, 1164, 1165, 1166, 1167, 1197, 1393],
        [
            spawn(7161, 1161, 100.0, 0.0, level=12, name="Stonesplinter Trogg"),
            spawn(7162, 1162, 130.0, 0.0, level=12, name="Stonesplinter Scout"),
            spawn(7166, 1166, 160.0, 0.0, level=14, name="Stonesplinter Seer"),
        ],
        "The Trogg Threat",
    ),
    LOCH_MODAN,
    12,
)
PAWS = (
    276,
    kill_world(
        276,
        WETLANDS,
        21,
        20,
        [(1007, 15), (1008, 10)],
        [
            spawn(7007, 1007, 100.0, 0.0, level=21, name="Mosshide Gnoll"),
            spawn(7008, 1008, 140.0, 0.0, level=22, name="Mosshide Mongrel"),
        ],
        "Tramping Paws",
    ),
    WETLANDS,
    21,
)
CASES = (THREAT, TROGGS, PAWS)


class ACasualQuesterCanFinishEach(unittest.TestCase):
    def test_a_quester_at_the_quests_level_is_offered_it(self):
        for qid, cat, zone, level in CASES:
            member = mirra(level=level, zone_id=zone)
            self.assertTrue(questers.open_to(cat, member, qid), qid)
            self.assertIn(qid, questers.in_reach(cat, member, zone), qid)

    def test_none_of_them_is_a_group_s_quest(self):
        for qid, cat, _zone, _level in CASES:
            self.assertFalse(classquest._elite_only(cat.quest(qid)), qid)
            self.assertEqual(classquest.blocker_of(cat.quest(qid), mirra())[0], "", qid)

    def test_a_quester_holding_it_hunts_a_creature_the_objective_names(self):
        for qid, cat, zone, level in CASES:
            member = mirra(
                level=level,
                zone_id=zone,
                quests_done=OTHERS,
                quest_log={qid: questers.STATUS_INCOMPLETE},
            )
            move = questers.plan(cat, member, questers.Clock(), 0.0).move
            self.assertEqual((move.kind, move.quest), (classquest.HUNT, qid), qid)
            wanted = {e for _item, e in cat.quest(qid).drops} | {
                e for e, _n in cat.quest(qid).kills
            }
            self.assertIn(move.spot.entry, wanted, qid)

    def test_a_quester_with_it_complete_hands_it_in(self):
        for qid, cat, zone, level in CASES:
            member = mirra(
                level=level,
                zone_id=zone,
                quests_done=OTHERS,
                quest_log={qid: questers.STATUS_COMPLETE},
            )
            move = questers.plan(cat, member, questers.Clock(), 0.0).move
            self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, qid), qid)

    def test_a_stall_in_the_ledger_is_one_attempt_not_a_fact_about_the_quest(self):
        for qid, cat, _zone, _level in CASES:
            reason = questers._broken_reason(
                cat.quest(qid),
                cat.facts[qid],
                questers.STATUS_INCOMPLETE,
                questers.STALL_SECONDS,
                frozenset(),
                {},
            )
            self.assertEqual(reason, questers.STALLED, qid)
            state = questers.ledger_state("broken", reason)
            self.assertEqual(state, questers.LEDGER_STALLED, qid)
            held = questers.known_broken("Mirra", {}, {("Mirra", qid): state})
            self.assertEqual(held, frozenset(), qid)


if __name__ == "__main__":
    unittest.main()
