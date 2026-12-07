"""Quest 151 Poor Old Blanchy: a quester can finish it from the world rows.

The world rows (#1902, read 2026-12-05): QuestLevel 14, MinLevel 9, Westfall
(QuestSortID 40); required item 1528 (Handful of Oats) x8, whose only source is
gameobject loot entry 2217 at 100 percent, the loot of gameobject 2724 (Sack of
Oats). No creature drops it. The realm holds 46 spawns of gameobject 2724.

The quester pass opens a spawned chest for an item only a chest holds
(questers.chest_spots, 2026-11-15), so with the sacks spawned a quester takes
the quest, opens sacks until it holds eight and hands it in, and two idle hours
give the plain STALLED reason. The stored STALLED_UNSOURCED rows ("no spawned
creature is or drops what it asks for", 2026-10-17 to 10-27) predate the chest
pass; with no sack spawn read the pass would still write it, which the last
test pins. PR #2139's hard-coded "no source" reason was wrong for the same
reason and was closed.

The giver entry, every spawn guid and every position are fixture-only: the
ticket lists no giver or spawn rows.
"""

import pathlib
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from _stub_modules import PYMYSQL, stub_modules  # noqa: E402

with stub_modules(pymysql=PYMYSQL):
    import classquest
    import questers

from test_questers import HUMAN, PRIEST, ended, giver, mirra, quest  # noqa: E402

POOR_OLD_BLANCHY = 151
WESTFALL = 40
OATS = 1528
WANTED = 8
OAT_SACK = 2724
SACK_SPAWNS = 46
# Fixture-only: the ticket names no giver.
BLANCHY_GIVER = 9151


def sack_spawn(i):
    return {
        "guid": 15100 + i,
        "entry": OAT_SACK,
        "map_id": 0,
        "x": 100.0 + 10.0 * i,
        "y": 0.0,
        "name": "Sack of Oats",
        "rank": 0,
        "level": 0,
        "z": 0.0,
    }


def blanchy_world(spawned=True):
    row = quest(POOR_OLD_BLANCHY, WESTFALL, 14, min_level=9, title="Poor Old Blanchy")
    row["npc_count1"] = 0
    row["item1"] = OATS
    row["item_count1"] = WANTED
    givers = [
        giver(POOR_OLD_BLANCHY, role, 9151, BLANCHY_GIVER, 0.0, 0.0, map_id=0)
        for role in ("start", "end")
    ]
    named = [ended(POOR_OLD_BLANCHY, BLANCHY_GIVER)]
    return questers.catalogue(
        [row],
        givers,
        [],
        [],
        named,
        named,
        chest_rows=[{"item": OATS, "entry": OAT_SACK}],
        object_rows=[sack_spawn(i) for i in range(SACK_SPAWNS)] if spawned else [],
    )


def quester(oats=0, status=questers.STATUS_INCOMPLETE, **kw):
    base = dict(
        name="Hulani",
        level=14,
        race=HUMAN,
        class_id=PRIEST,
        zone_id=WESTFALL,
        map_id=0,
        x=0.0,
        y=0.0,
        quest_log={POOR_OLD_BLANCHY: status},
        quest_progress={POOR_OLD_BLANCHY: oats},
        quest_item_objectives={POOR_OLD_BLANCHY: {OATS: oats}},
    )
    base.update(kw)
    return mirra(**base)


class AQuesterOpensTheSacks(unittest.TestCase):
    def test_the_sack_is_a_chest_use_with_every_spawn(self):
        q = blanchy_world().quest(POOR_OLD_BLANCHY)
        self.assertEqual(
            {(u.verb, u.item, u.targets) for u in q.uses},
            {(classquest.USE_OBJECT, OATS, (OAT_SACK,))},
        )
        self.assertEqual(sum(len(u.spots) for u in q.uses), SACK_SPAWNS)

    def test_a_fresh_quester_takes_it(self):
        fresh = quester(quest_log={}, quest_progress={}, quest_item_objectives={})
        take = questers.plan(blanchy_world(), fresh, questers.Clock(), 0.0)
        self.assertEqual(
            (take.move.kind, take.move.quest), (classquest.TAKE, POOR_OLD_BLANCHY)
        )

    def test_short_of_eight_it_opens_a_sack(self):
        cat = blanchy_world()
        for oats in range(WANTED):
            member = quester(oats=oats)
            use = questers.plan(cat, member, questers.Clock(), 0.0)
            with self.subTest(oats=oats):
                self.assertEqual(
                    (use.move.kind, use.move.quest),
                    (classquest.USE, POOR_OLD_BLANCHY),
                )
                step = questers.step_for(
                    member, use.move, 0, cat.quest(POOR_OLD_BLANCHY)
                )
                self.assertEqual(step.rows[0].command, "use-gameobject %d" % OAT_SACK)

    def test_with_eight_it_hands_it_in(self):
        done = quester(oats=WANTED, status=questers.STATUS_COMPLETE)
        hand_in = questers.plan(blanchy_world(), done, questers.Clock(), 0.0)
        self.assertEqual(
            (hand_in.move.kind, hand_in.move.quest),
            (classquest.TURN_IN, POOR_OLD_BLANCHY),
        )


def stall(cat):
    member, clock = quester(), questers.Clock()
    found = []
    for minute in range(0, 135, 5):
        p = questers.plan(
            cat, member, clock, minute * 60.0, last_quest=POOR_OLD_BLANCHY
        )
        found += [b.reason for b in p.broken if b.quest == POOR_OLD_BLANCHY]
    return found


class TheStoredReason(unittest.TestCase):
    def test_a_stall_with_spawned_sacks_claims_no_missing_source(self):
        self.assertEqual(stall(blanchy_world())[:1], [questers.STALLED])

    def test_with_no_sack_spawn_read_the_stall_is_unsourced(self):
        self.assertEqual(
            stall(blanchy_world(spawned=False))[:1], [questers.STALLED_UNSOURCED]
        )


if __name__ == "__main__":
    unittest.main()
