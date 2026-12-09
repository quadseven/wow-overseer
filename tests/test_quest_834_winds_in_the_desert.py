"""Quest 834 Winds in the Desert: a quester can finish it from the world rows.

The ticket's world rows (#3709): QuestLevel 9, MinLevel 7, Durotar; required
item 4918 (Sack of Supplies) x5, whose only source is gameobject loot entry
3290 (Stolen Supply Sack). No creature drops it. The realm holds 10 spawns of
gameobject 3290 (read 2026-12-05).

The quester pass opens a spawned chest for an item only a chest holds
(questers.chest_spots, 2026-11-15), so with the sacks spawned a quester takes
the quest, opens sacks until it holds five and hands it in, and two idle hours
give the plain STALLED reason. The stored STALLED_UNSOURCED rows predate the
chest pass (the newest is from 2026-10-18); with no sack spawn read the pass
would still write it, which the last test pins.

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

WINDS_IN_THE_DESERT = 834
DUROTAR = 14
SACK = 4918
WANTED = 5
SUPPLY_SACK = 3290
SACK_SPAWNS = 10
# Fixture-only: the ticket names no giver.
WINDS_GIVER = 9834


def sack_spawn(i):
    return {
        "guid": 83400 + i,
        "entry": SUPPLY_SACK,
        "map_id": 1,
        "x": 100.0 + 10.0 * i,
        "y": 0.0,
        "name": "Stolen Supply Sack",
        "rank": 0,
        "level": 0,
        "z": 0.0,
    }


def winds_world(spawned=True):
    row = quest(
        WINDS_IN_THE_DESERT, DUROTAR, 9, min_level=7, title="Winds in the Desert"
    )
    row["npc_count1"] = 0
    row["item1"] = SACK
    row["item_count1"] = WANTED
    givers = [
        giver(WINDS_IN_THE_DESERT, role, 9834, WINDS_GIVER, 0.0, 0.0, map_id=1)
        for role in ("start", "end")
    ]
    named = [ended(WINDS_IN_THE_DESERT, WINDS_GIVER)]
    return questers.catalogue(
        [row],
        givers,
        [],
        [],
        named,
        named,
        chest_rows=[{"item": SACK, "entry": SUPPLY_SACK}],
        object_rows=[sack_spawn(i) for i in range(SACK_SPAWNS)] if spawned else [],
    )


def quester(sacks=0, status=questers.STATUS_INCOMPLETE, **kw):
    base = dict(
        name="Hulani",
        level=9,
        race=ORC,
        class_id=PRIEST,
        zone_id=DUROTAR,
        map_id=1,
        x=0.0,
        y=0.0,
        quest_log={WINDS_IN_THE_DESERT: status},
        quest_progress={WINDS_IN_THE_DESERT: sacks},
        quest_item_objectives={WINDS_IN_THE_DESERT: {SACK: sacks}},
    )
    base.update(kw)
    return mirra(**base)


class AQuesterOpensTheSacks(unittest.TestCase):
    def test_the_sack_is_a_chest_use_with_every_spawn(self):
        q = winds_world().quest(WINDS_IN_THE_DESERT)
        self.assertEqual(
            {(u.verb, u.item, u.targets) for u in q.uses},
            {(classquest.USE_OBJECT, SACK, (SUPPLY_SACK,))},
        )
        self.assertEqual(sum(len(u.spots) for u in q.uses), SACK_SPAWNS)

    def test_a_fresh_quester_takes_it(self):
        fresh = quester(quest_log={}, quest_progress={}, quest_item_objectives={})
        take = questers.plan(winds_world(), fresh, questers.Clock(), 0.0)
        self.assertEqual(
            (take.move.kind, take.move.quest), (classquest.TAKE, WINDS_IN_THE_DESERT)
        )

    def test_short_of_five_it_opens_a_sack(self):
        cat = winds_world()
        for sacks in range(WANTED):
            member = quester(sacks=sacks)
            use = questers.plan(cat, member, questers.Clock(), 0.0)
            with self.subTest(sacks=sacks):
                self.assertEqual(
                    (use.move.kind, use.move.quest),
                    (classquest.USE, WINDS_IN_THE_DESERT),
                )
                step = questers.step_for(
                    member, use.move, 0, cat.quest(WINDS_IN_THE_DESERT)
                )
                self.assertEqual(
                    step.rows[0].command, "use-gameobject %d" % SUPPLY_SACK
                )

    def test_with_five_it_hands_it_in(self):
        done = quester(sacks=WANTED, status=questers.STATUS_COMPLETE)
        hand_in = questers.plan(winds_world(), done, questers.Clock(), 0.0)
        self.assertEqual(
            (hand_in.move.kind, hand_in.move.quest),
            (classquest.TURN_IN, WINDS_IN_THE_DESERT),
        )


def stall(cat):
    member, clock = quester(), questers.Clock()
    found = []
    for minute in range(0, 135, 5):
        p = questers.plan(
            cat, member, clock, minute * 60.0, last_quest=WINDS_IN_THE_DESERT
        )
        found += [b.reason for b in p.broken if b.quest == WINDS_IN_THE_DESERT]
    return found


class TheStoredReason(unittest.TestCase):
    def test_a_stall_with_spawned_sacks_claims_no_missing_source(self):
        self.assertEqual(stall(winds_world())[:1], [questers.STALLED])

    def test_with_no_sack_spawn_read_the_stall_is_unsourced(self):
        self.assertEqual(
            stall(winds_world(spawned=False))[:1], [questers.STALLED_UNSOURCED]
        )


if __name__ == "__main__":
    unittest.main()
