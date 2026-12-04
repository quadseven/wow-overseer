"""Quest 555 Soothing Turtle Bisque: a stall is one attempt, not a blocker.

The ticket's world rows say Hillsbrad Foothills, QuestLevel 31, MinLevel 28,
and item 3712 x10, dropped by creature entries 2408, 2505, 4142, 4143, 4144,
4396, 4397, 4398, 4399, 4400, 4824, 4825, 4887, 5431, 5432, 6352, 6369,
7977, 8213, 13599, 13896, 14123, 14223. The ticket does not give spawn rows.

The quest, loot, and spawn fixtures below use the result shapes read by
questers.QUESTS_SQL, classquest.LOOT_SQL, and classquest.SPAWNS_SQL. Dropper
entries come from the ticket. Spawn guids, map positions, and level 0 are
fixture placeholders, not claims about live spawns; level 0 is retained by
classquest.within_level when the source does not provide a level. This checks
the planner path when a listed source is spawned on the quester's map. Live
accessibility and the live ledger reason remain for the station's proof run.
"""

import unittest

import classquest
import questers
from test_questers import giver, mirra, quest, spawn, world

HILLSBRAD = 267
QUEST_ID = 555
TURTLE_MEAT = 3712
TURTLE_DROPPERS = (
    2408,
    2505,
    4142,
    4143,
    4144,
    4396,
    4397,
    4398,
    4399,
    4400,
    4824,
    4825,
    4887,
    5431,
    5432,
    6352,
    6369,
    7977,
    8213,
    13599,
    13896,
    14123,
    14223,
)
WANTED = 10
QUEST_GIVER = 9555


def bisque_world():
    row = quest(
        QUEST_ID,
        HILLSBRAD,
        31,
        min_level=28,
        title="Soothing Turtle Bisque",
    )
    row.update(item1=TURTLE_MEAT, item_count1=WANTED)
    spawns = [
        spawn(
            15550 + i,
            entry,
            100.0 + i * 20,
            0.0,
            level=0,
            name="Turtle source",
        )
        for i, entry in enumerate(TURTLE_DROPPERS)
    ]
    loot = [{"item": TURTLE_MEAT, "entry": entry} for entry in TURTLE_DROPPERS]
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(QUEST_ID, "start", 9556, QUEST_GIVER, 0.0, 0.0),
            giver(QUEST_ID, "end", 9556, QUEST_GIVER, 0.0, 0.0),
        ],
        extra_spawns=spawns,
        extra_loot=loot,
    )


def quester(status=None, meat=0):
    log = {} if status is None else {QUEST_ID: status}
    progress = {} if status is None else {QUEST_ID: meat}
    objectives = {} if status is None else {QUEST_ID: {TURTLE_MEAT: meat}}
    return mirra(
        name="Test Quester",
        level=31,
        zone_id=HILLSBRAD,
        x=0.0,
        y=0.0,
        quest_log=log,
        quest_progress=progress,
        quest_item_objectives=objectives,
    )


class SoothingTurtleBisque(unittest.TestCase):
    def test_the_catalogue_reads_the_item_and_its_ticket_droppers(self):
        bisque = bisque_world().quest(QUEST_ID)
        self.assertEqual(bisque.items, ((TURTLE_MEAT, WANTED),))
        self.assertEqual(
            {entry for item, entry in bisque.drops if item == TURTLE_MEAT},
            set(TURTLE_DROPPERS),
        )

    def test_a_level_31_quester_can_take_the_quest(self):
        cat = bisque_world()
        member = quester()
        self.assertTrue(questers.open_to(cat, member, QUEST_ID))
        move = questers.plan(cat, member, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TAKE, QUEST_ID))

    def test_it_hunts_a_turtle_for_the_ten_required_meat(self):
        cat = bisque_world()
        member = quester(questers.STATUS_INCOMPLETE)
        move = questers.plan(cat, member, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.HUNT, QUEST_ID))
        self.assertIn(move.spot.entry, TURTLE_DROPPERS)
        step = questers.step_for(member, move, 0.0, cat.quest(QUEST_ID))
        self.assertIn("item:%d count:%d" % (TURTLE_MEAT, WANTED), step.rows[0].command)

    def test_a_quester_with_ten_meat_hands_it_in(self):
        cat = bisque_world()
        member = quester(questers.STATUS_COMPLETE, meat=WANTED)
        move = questers.plan(cat, member, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, QUEST_ID))

    def test_a_stall_reason_is_one_attempt_not_a_permanent_hold(self):
        cat = bisque_world()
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
        held = questers.known_broken(
            "Test Quester", {}, {("Test Quester", QUEST_ID): state}
        )
        self.assertEqual(held, frozenset())


if __name__ == "__main__":
    unittest.main()
