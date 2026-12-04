"""The death knight's The Endless Hunger (12848) frees an initiate, then fights it.

The quest asks for one Unworthy Initiate (29519) killed. Each initiate kneels
chained in the Hall of Command, immune to players and passive, so the book's
walk to its spawn never started a fight: on 2026-12-04 the live knight walked at
spawn 128558 and "stopped getting nearer the spawn" while the quest stood still
(#3666). Using the Acherus Soul Prison beside an initiate frees it to attack the
user, and its death credits the quest (classquest.RELEASED_KILLS).
"""

import unittest

import classquest
from test_classquest_use import giver, qrow, spawn
from test_classquest_use_here import EBON_HOLD, knight

QUEST, INITIATE = 12848, 29519
NEXT, REWARD = 12636, 99999
PRISON = 191587
INSTRUCTOR = dict(spawn(129330, 28357, 2498.07, -5593.25, "Instructor", EBON_HOLD))
# Live rows: initiate spawn 128558 and the prison 3 yards from it.
INITIATE_SPAWN = spawn(
    128558, INITIATE, 2446.84, -5606.99, "Unworthy Initiate", EBON_HOLD
)
PRISON_SPAWN = spawn(65928, PRISON, 2443.6, -5610.6, "Acherus Soul Prison", EBON_HOLD)


def hunger(**over):
    args = dict(
        quest_rows=[
            qrow(
                QUEST,
                "The Endless Hunger",
                sort=-372,
                classes=32,
                races=0,
                min_level=55,
                npc1=INITIATE,
                npc_count1=1,
            ),
            # The chain goes on to a reward (the live chain ends at The Light
            # of Dawn); a stand-in next quest carries it here.
            qrow(
                NEXT,
                "Next",
                sort=-372,
                classes=32,
                races=0,
                min_level=55,
                prev=QUEST,
                reward=REWARD,
                display=REWARD,
            ),
        ],
        giver_rows=[
            giver(QUEST, "start", INSTRUCTOR),
            giver(QUEST, "end", INSTRUCTOR),
            giver(NEXT, "start", INSTRUCTOR),
            giver(NEXT, "end", INSTRUCTOR),
        ],
        spawn_rows=[INITIATE_SPAWN],
        loot_rows=[],
        object_rows=[PRISON_SPAWN],
    )
    args.update(over)
    return classquest.build(**args)


def move_of(member, book=None):
    return classquest.next_move(book or hunger(), member)


class TheTable(unittest.TestCase):
    def test_the_initiate_is_freed_by_every_soul_prison(self):
        prisons = classquest.RELEASED_KILLS[INITIATE]
        self.assertEqual(len(prisons), 12)
        self.assertIn(PRISON, prisons)

    def test_the_object_read_asks_for_the_prisons(self):
        self.assertEqual(
            classquest.released_objects({INITIATE, 3099}),
            frozenset(classquest.RELEASED_KILLS[INITIATE]),
        )
        self.assertEqual(classquest.released_objects({3099}), frozenset())

    def test_the_quest_is_one_prison_use_that_brings_the_initiate(self):
        uses = hunger().quests[QUEST].uses
        self.assertEqual([u.verb for u in uses], [classquest.USE_OBJECT])
        self.assertEqual(uses[0].summons, (INITIATE,))
        self.assertEqual([s.guid for s in uses[0].spots], [PRISON_SPAWN["guid"]])


class TheMove(unittest.TestCase):
    def test_a_knight_holding_the_quest_uses_a_prison_not_hunts_the_initiate(self):
        # Fails on main: the initiate's spawn made the quest a hunt, so the
        # move was a walk at spawn 128558 that never started a fight.
        move, blocked = move_of(knight(quest_log={QUEST: 3}))
        self.assertEqual(blocked, [])
        self.assertEqual(
            (move.kind, move.use.verb), (classquest.USE, classquest.USE_OBJECT)
        )
        self.assertEqual(move.spot.guid, PRISON_SPAWN["guid"])

    def test_the_command_uses_that_prison(self):
        move, _ = move_of(knight(quest_log={QUEST: 3}))
        self.assertEqual(
            classquest.use_command(move.use, move.spot), "use-gameobject %d" % PRISON
        )

    def test_another_kill_quest_is_still_a_hunt(self):
        book = hunger(
            quest_rows=[
                qrow(
                    QUEST,
                    "The Endless Hunger",
                    sort=-372,
                    classes=32,
                    races=0,
                    min_level=55,
                    npc1=3099,
                    npc_count1=1,
                )
            ],
            spawn_rows=[dict(INITIATE_SPAWN, entry=3099)],
        )
        self.assertEqual(book.quests[QUEST].uses, ())

    def test_a_completed_quest_is_handed_in(self):
        move, _ = move_of(knight(quest_log={QUEST: 1}))
        self.assertEqual(move.kind, classquest.TURN_IN)


if __name__ == "__main__":
    unittest.main()
