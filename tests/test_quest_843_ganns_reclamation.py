"""Quest 843, Gann's Reclamation (#3710): the recorded stalls do not make it impossible.

The ticket's world rows give QuestLevel 23, MinLevel 17, and three objectives:
Bael'dun Excavator (3374) x15 with 29 spawns on the quest's map, Bael'dun
Foreman (3375) x5 with 8 spawns, and Khazgorm's Journal (item 5006) x1,
dropped by creature 3392 (Prospector Khazgorm). The world holds one spawn of
3392 (read 2026-12-05). The fixture uses that objective data and those spawn
counts. Spawn guids, positions and levels, the giver and the ender exist only
to exercise the shared quester test helpers; the ticket did not report them.

The ledger's rows are "its objectives did not move for 2 hours of play" stalls
from 2026-10-28 to 2026-11-05. A stall reads as one attempt, not a fact about
the quest, and with these rows a quester hunts the excavators, then the
foremen, then the prospector for the journal, and hands it in. No cause is
keyed on the quest id (#1953).
"""

import unittest

import classquest
import questers
from test_questers import ORC, PRIEST, giver, spawn, world

QUEST = 843
BARRENS = 17
EXCAVATOR, EXCAVATORS, EXCAVATOR_SPAWNS = 3374, 15, 29
FOREMAN, FOREMEN, FOREMAN_SPAWNS = 3375, 5, 8
PROSPECTOR, PROSPECTOR_SPAWNS = 3392, 1
JOURNAL = 5006


def reclamation_world():
    row = {
        "id": QUEST,
        "title": "Gann's Reclamation",
        "zone": BARRENS,
        "sort": BARRENS,
        "level": 23,
        "min_level": 17,
        "npc1": EXCAVATOR,
        "npc_count1": EXCAVATORS,
        "npc2": FOREMAN,
        "npc_count2": FOREMEN,
        "item1": JOURNAL,
        "item_count1": 1,
    }
    spawns = [
        spawn(84300 + i, EXCAVATOR, 100.0 + i, 0.0, level=0, name="Bael'dun Excavator")
        for i in range(EXCAVATOR_SPAWNS)
    ]
    spawns.extend(
        spawn(84400 + i, FOREMAN, 200.0 + i, 0.0, level=0, name="Bael'dun Foreman")
        for i in range(FOREMAN_SPAWNS)
    )
    spawns.extend(
        spawn(
            84500 + i, PROSPECTOR, 300.0 + i, 0.0, level=0, name="Prospector Khazgorm"
        )
        for i in range(PROSPECTOR_SPAWNS)
    )
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(QUEST, "start", 9001, 9001, 0, 0, name="fixture giver"),
            giver(QUEST, "end", 9002, 9002, 10, 0, name="fixture ender"),
        ],
        extra_spawns=spawns,
        extra_loot=[{"item": JOURNAL, "entry": PROSPECTOR}],
    )


def holder(excavators=0, foremen=0, journals=0, status=questers.STATUS_INCOMPLETE):
    return questers.Member(
        name="QuestTestBot",
        level=23,
        race=ORC,
        class_id=PRIEST,
        map_id=0,
        x=0.0,
        y=0.0,
        zone_id=BARRENS,
        online=True,
        quest_log={QUEST: status},
        quest_progress={QUEST: excavators + foremen + journals},
        quest_objectives={QUEST: {EXCAVATOR: excavators, FOREMAN: foremen}},
        quest_item_objectives={QUEST: {JOURNAL: journals}},
    )


class GannsReclamationCanBeWorked(unittest.TestCase):
    def test_every_objective_has_a_source_in_the_world_rows(self):
        quest = reclamation_world().quest(QUEST)
        self.assertEqual(quest.kills, ((EXCAVATOR, EXCAVATORS), (FOREMAN, FOREMEN)))
        self.assertEqual(quest.items, ((JOURNAL, 1),))
        self.assertEqual(quest.drops, ((JOURNAL, PROSPECTOR),))
        counts = {
            entry: sum(spot.entry == entry for spot in quest.fields)
            for entry in (EXCAVATOR, FOREMAN, PROSPECTOR)
        }
        self.assertEqual(
            counts,
            {
                EXCAVATOR: EXCAVATOR_SPAWNS,
                FOREMAN: FOREMAN_SPAWNS,
                PROSPECTOR: PROSPECTOR_SPAWNS,
            },
        )

    def test_a_stalled_ledger_entry_is_one_attempt_and_blocks_nothing(self):
        cat = reclamation_world()
        reason = questers._broken_reason(
            cat.quest(QUEST),
            cat.facts[QUEST],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)
        state = questers.ledger_state("broken", reason)
        self.assertEqual(state, questers.LEDGER_STALLED)
        self.assertEqual(
            questers.known_broken("Mortane", {}, {("Mortane", QUEST): state}),
            frozenset(),
        )

    def test_the_quester_works_each_objective_in_turn(self):
        cat = reclamation_world()
        quest = cat.quest(QUEST)
        clock = questers.Clock()
        expected = [
            ((0, 0, 0), EXCAVATOR, "hunt-spawn creature:3374 count:15 max:480"),
            ((EXCAVATORS, 0, 0), FOREMAN, "hunt-spawn creature:3375 count:5 max:480"),
            (
                (EXCAVATORS, FOREMEN, 0),
                PROSPECTOR,
                "hunt-spawn creature:3392 item:5006 count:1 max:480",
            ),
        ]
        for counts, entry, command in expected:
            member = holder(*counts)
            move = questers.plan(cat, member, clock, 0.0).move
            with self.subTest(counts=counts):
                self.assertEqual(
                    (move.kind, move.quest, move.spot.entry),
                    (classquest.HUNT, QUEST, entry),
                )
                step = questers.step_for(member, move, 0, quest)
                self.assertEqual([row.command for row in step.rows], [command])

    def test_with_every_objective_met_it_hands_it_in(self):
        done = holder(EXCAVATORS, FOREMEN, 1, status=questers.STATUS_COMPLETE)
        move = questers.plan(reclamation_world(), done, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, QUEST))
        self.assertEqual(move.spot.name, "fixture ender")


if __name__ == "__main__":
    unittest.main()
