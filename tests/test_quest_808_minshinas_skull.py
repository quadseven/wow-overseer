"""Quest 808 Minshina's Skull: a quester can finish it from the world rows.

The ticket's world rows (#3679): QuestLevel 9, MinLevel 4, Durotar; required
item 4864 (Minshina's Skull) x1, held in gameobject loot entry 2424 of
gameobject 3237 (Imprisoned Darkspear). No creature drops it. The realm holds
3 spawns of gameobject 3237, all on map 1 (read 2026-12-06).

The quester pass opens a spawned chest for an item only a chest holds
(questers.chest_spots), so with the object spawned a quester takes the quest,
opens it for the skull and hands it in, and two idle hours give the plain
STALLED reason. The stored "no spawned creature" rows date from October,
before the chest pass; with no spawn of the object read the pass would still
write STALLED_UNSOURCED, which the last test pins.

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

from test_questers import ORC, PRIEST, ended, giver, mirra, quest  # noqa: E402

MINSHINAS_SKULL = 808
DUROTAR = 14
SKULL = 4864
WANTED = 1
IMPRISONED_DARKSPEAR = 3237
SPAWNS = 3
# Fixture-only: the ticket names no giver.
SKULL_GIVER = 9808


def object_spawn(i):
    return {
        "guid": 80800 + i,
        "entry": IMPRISONED_DARKSPEAR,
        "map_id": 1,
        "x": 100.0 + 10.0 * i,
        "y": 0.0,
        "name": "Imprisoned Darkspear",
        "rank": 0,
        "level": 0,
        "z": 0.0,
    }


def skull_world(spawned=True):
    row = quest(MINSHINAS_SKULL, DUROTAR, 9, min_level=4, title="Minshina's Skull")
    row["npc_count1"] = 0
    row["item1"] = SKULL
    row["item_count1"] = WANTED
    givers = [
        giver(MINSHINAS_SKULL, role, 9808, SKULL_GIVER, 0.0, 0.0, map_id=1)
        for role in ("start", "end")
    ]
    named = [ended(MINSHINAS_SKULL, SKULL_GIVER)]
    return questers.catalogue(
        [row],
        givers,
        [],
        [],
        named,
        named,
        chest_rows=[{"item": SKULL, "entry": IMPRISONED_DARKSPEAR}],
        object_rows=[object_spawn(i) for i in range(SPAWNS)] if spawned else [],
    )


def quester(skulls=0, status=questers.STATUS_INCOMPLETE, **kw):
    base = dict(
        name="Hulani",
        level=9,
        race=ORC,
        class_id=PRIEST,
        zone_id=DUROTAR,
        map_id=1,
        x=0.0,
        y=0.0,
        quest_log={MINSHINAS_SKULL: status},
        quest_progress={MINSHINAS_SKULL: skulls},
        quest_item_objectives={MINSHINAS_SKULL: {SKULL: skulls}},
    )
    base.update(kw)
    return mirra(**base)


class AQuesterOpensTheDarkspearCage(unittest.TestCase):
    def test_the_skull_is_a_chest_use_with_every_spawn(self):
        q = skull_world().quest(MINSHINAS_SKULL)
        self.assertEqual(
            {(u.verb, u.item, u.targets) for u in q.uses},
            {(classquest.USE_OBJECT, SKULL, (IMPRISONED_DARKSPEAR,))},
        )
        self.assertEqual(sum(len(u.spots) for u in q.uses), SPAWNS)

    def test_a_fresh_quester_takes_it(self):
        fresh = quester(quest_log={}, quest_progress={}, quest_item_objectives={})
        take = questers.plan(skull_world(), fresh, questers.Clock(), 0.0)
        self.assertEqual(
            (take.move.kind, take.move.quest), (classquest.TAKE, MINSHINAS_SKULL)
        )

    def test_without_the_skull_it_opens_the_object(self):
        cat = skull_world()
        for skulls in range(WANTED):
            member = quester(skulls=skulls)
            use = questers.plan(cat, member, questers.Clock(), 0.0)
            with self.subTest(skulls=skulls):
                self.assertEqual(
                    (use.move.kind, use.move.quest),
                    (classquest.USE, MINSHINAS_SKULL),
                )
                step = questers.step_for(
                    member, use.move, 0, cat.quest(MINSHINAS_SKULL)
                )
                self.assertEqual(
                    step.rows[0].command, "use-gameobject %d" % IMPRISONED_DARKSPEAR
                )

    def test_with_the_skull_it_hands_it_in(self):
        done = quester(skulls=WANTED, status=questers.STATUS_COMPLETE)
        hand_in = questers.plan(skull_world(), done, questers.Clock(), 0.0)
        self.assertEqual(
            (hand_in.move.kind, hand_in.move.quest),
            (classquest.TURN_IN, MINSHINAS_SKULL),
        )


def stall(cat):
    member, clock = quester(), questers.Clock()
    found = []
    for minute in range(0, 135, 5):
        p = questers.plan(cat, member, clock, minute * 60.0, last_quest=MINSHINAS_SKULL)
        found += [b.reason for b in p.broken if b.quest == MINSHINAS_SKULL]
    return found


class TheStoredReason(unittest.TestCase):
    def test_a_stall_with_the_object_spawned_claims_no_missing_source(self):
        self.assertEqual(stall(skull_world())[:1], [questers.STALLED])

    def test_with_no_object_spawn_read_the_stall_is_unsourced(self):
        self.assertEqual(
            stall(skull_world(spawned=False))[:1], [questers.STALLED_UNSOURCED]
        )


if __name__ == "__main__":
    unittest.main()
