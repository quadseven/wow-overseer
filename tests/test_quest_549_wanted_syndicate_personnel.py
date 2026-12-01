"""Quest 549: the recorded stall does not make its kill objectives impossible.

The ticket's world rows give QuestLevel 22, MinLevel 17, and two required
creature objectives: Syndicate Rogue (2260) x10 and Syndicate Watchman (2261)
x10. They have 16 and 52 spawns, respectively, on the quest's map. The fixture
uses that objective data and those spawn counts. Spawn guids, positions, levels,
and the giver and ender exist only to exercise the shared quester test helpers;
the ticket did not report those rows.
"""

import unittest

import classquest
import questers
from test_questers import HUMAN, PRIEST, giver, spawn, world

QUEST = 549
HILLSBRAD = 26
ROGUE = 2260
WATCHMAN = 2261
REQUIRED = 10
ROGUE_SPAWNS = 16
WATCHMAN_SPAWNS = 52


def wanted_world():
    row = {
        "id": QUEST,
        "title": "WANTED: Syndicate Personnel",
        "zone": HILLSBRAD,
        "sort": HILLSBRAD,
        "level": 22,
        "min_level": 17,
        "npc1": ROGUE,
        "npc_count1": REQUIRED,
        "npc2": WATCHMAN,
        "npc_count2": REQUIRED,
    }
    spawns = [
        spawn(8000 + i, ROGUE, 100.0 + i, 0.0, level=0, name="Syndicate Rogue")
        for i in range(ROGUE_SPAWNS)
    ]
    spawns.extend(
        spawn(
            8100 + i,
            WATCHMAN,
            300.0 + i,
            0.0,
            level=0,
            name="Syndicate Watchman",
        )
        for i in range(WATCHMAN_SPAWNS)
    )
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(QUEST, "start", 9001, 9001, 0, 0, name="fixture giver"),
            giver(QUEST, "end", 9002, 9002, 10, 0, name="fixture ender"),
        ],
        extra_spawns=spawns,
    )


def holder(rogues=0, watchmen=0, status=questers.STATUS_INCOMPLETE):
    progress = rogues + watchmen
    return questers.Member(
        name="QuestTestBot",
        level=22,
        race=HUMAN,
        class_id=PRIEST,
        map_id=0,
        x=0.0,
        y=0.0,
        zone_id=HILLSBRAD,
        online=True,
        quest_log={QUEST: status},
        quest_progress={QUEST: progress},
        quest_objectives={QUEST: {ROGUE: rogues, WATCHMAN: watchmen}},
    )


class CanWorkWantedSyndicatePersonnel(unittest.TestCase):
    def test_a_stalled_ledger_entry_does_not_block_either_objective(self):
        cat = wanted_world()
        quest = cat.quest(QUEST)
        self.assertEqual(quest.kills, ((ROGUE, REQUIRED), (WATCHMAN, REQUIRED)))
        self.assertEqual(
            sum(spot.entry == ROGUE for spot in quest.fields), ROGUE_SPAWNS
        )
        self.assertEqual(
            sum(spot.entry == WATCHMAN for spot in quest.fields), WATCHMAN_SPAWNS
        )
        member = holder()
        reason = questers._broken_reason(
            quest,
            cat.facts[QUEST],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)

        state = questers.ledger_state("broken", reason)
        self.assertEqual(state, questers.LEDGER_STALLED)
        broken = questers.known_broken(member.name, {}, {(member.name, QUEST): state})
        self.assertEqual(broken, frozenset())

        clock = questers.Clock()
        first = questers.plan(cat, member, clock, 0.0, broken=broken).move
        self.assertEqual(
            (first.kind, first.quest, first.spot.entry),
            (classquest.HUNT, QUEST, ROGUE),
        )
        first_step = questers.step_for(member, first, 0, quest)
        self.assertEqual(
            [row.command for row in first_step.rows],
            ["hunt-spawn creature:2260 count:10 max:480"],
        )

        member = holder(rogues=REQUIRED)
        second = questers.plan(cat, member, clock, 60.0, broken=broken).move
        self.assertEqual(
            (second.kind, second.quest, second.spot.entry),
            (classquest.HUNT, QUEST, WATCHMAN),
        )

        completed = holder(rogues=REQUIRED, watchmen=REQUIRED)
        hand_in = questers.plan(cat, completed, clock, 120.0, broken=broken).move
        self.assertEqual((hand_in.kind, hand_in.quest), (classquest.TURN_IN, QUEST))
        self.assertEqual(hand_in.spot.name, "fixture ender")

    def test_completed_status_is_due_for_the_fixture_ender(self):
        cat = wanted_world()
        member = holder(
            rogues=REQUIRED,
            watchmen=REQUIRED,
            status=questers.STATUS_COMPLETE,
        )
        move = questers.plan(cat, member, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, QUEST))
        self.assertEqual(move.spot.name, "fixture ender")


if __name__ == "__main__":
    unittest.main()
