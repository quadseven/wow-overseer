"""Quest 709 Solution to Doom: the chest that holds its item makes it finishable.

The ticket's world rows: Uldaman, QuestLevel 40, MinLevel 30, and required
item 4631 x1 (Tablet of Ryun'eh), whose only source the world rows name is
gameobject loot entry 126260. A spawned chest of that entry is the quester's
source: it opens it with `use-gameobject`, takes the tablet, and hands the
quest in. One quester's two-hour stall is one attempt, not a blocker.

The quest, giver, chest and spawn fixtures use the shapes read by
questers.QUESTS_SQL, classquest.CHEST_SQL and classquest.OBJECT_SPAWNS_SQL.
The chest entry and item come from the ticket. Spawn guids and positions are
fixture placeholders, not claims about live spawns. Live accessibility and
the live ledger reason remain for the station's proof run.
"""

import unittest

import classquest
import questers
from test_questers import giver, mirra, quest

ULDAMAN = 70
QUEST_ID = 709
TABLET = 4631
CHEST_ENTRY = 126260
WANTED = 1
QUEST_GIVER = 9709


def doom_world():
    row = quest(
        QUEST_ID,
        ULDAMAN,
        40,
        min_level=30,
        count=0,
        title="Solution to Doom",
    )
    row.update(item1=TABLET, item_count1=WANTED)
    # The ticket names no giver or spawn rows. These use the shapes read by
    # questers.GIVERS_SQL and classquest's chest and object reads.
    givers = [
        giver(QUEST_ID, "start", 9710, QUEST_GIVER, 0.0, 0.0),
        giver(QUEST_ID, "end", 9711, QUEST_GIVER, 0.0, 0.0),
    ]
    named = [{"quest": QUEST_ID, "kind": "creature", "entry": QUEST_GIVER}]
    return questers.catalogue(
        [row],
        givers,
        [],
        [],
        named,
        named,
        chest_rows=[{"item": TABLET, "entry": CHEST_ENTRY}],
        object_rows=[
            {
                "guid": 15709,
                "entry": CHEST_ENTRY,
                "map_id": 0,
                "x": 100.0,
                "y": 0.0,
                "name": "Tablet of Ryun'eh chest",
                "rank": 0,
                "level": 0,
                "z": 0.0,
            }
        ],
    )


def holder(status=None, tablet=0):
    log = {} if status is None else {QUEST_ID: status}
    progress = {} if status is None else {QUEST_ID: tablet}
    objectives = {} if status is None else {QUEST_ID: {TABLET: tablet}}
    return mirra(
        name="Durga",
        level=40,
        zone_id=ULDAMAN,
        x=100.0,
        y=0.0,
        quest_log=log,
        quest_progress=progress,
        quest_item_objectives=objectives,
    )


class SolutionToDoom(unittest.TestCase):
    def test_the_catalogue_reads_the_item_and_its_chest(self):
        doom = doom_world().quest(QUEST_ID)
        self.assertEqual(doom.items, ((TABLET, WANTED),))
        self.assertEqual(doom.drops, ())
        self.assertEqual(
            {u.item for u in doom.uses if u.verb == classquest.USE_OBJECT and u.item},
            {TABLET},
        )

    def test_a_level_40_quester_can_take_the_quest(self):
        cat = doom_world()
        member = holder()
        self.assertTrue(questers.open_to(cat, member, QUEST_ID))
        move = questers.plan(cat, member, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TAKE, QUEST_ID))

    def test_a_quester_opens_the_chest_for_the_tablet(self):
        cat = doom_world()
        member = holder(questers.STATUS_INCOMPLETE)
        move = questers.plan(cat, member, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.USE, QUEST_ID))
        step = questers.step_for(member, move, 0.0, cat.quest(QUEST_ID))
        self.assertEqual(step.rows[0].command, "use-gameobject %d" % CHEST_ENTRY)

    def test_a_quester_with_the_tablet_hands_it_in(self):
        cat = doom_world()
        member = holder(questers.STATUS_COMPLETE, tablet=WANTED)
        move = questers.plan(cat, member, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, QUEST_ID))

    def test_a_stall_reason_is_one_attempt_not_a_permanent_hold(self):
        cat = doom_world()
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
        held = questers.known_broken("Durga", {}, {("Durga", QUEST_ID): state})
        self.assertEqual(held, frozenset())


if __name__ == "__main__":
    unittest.main()
