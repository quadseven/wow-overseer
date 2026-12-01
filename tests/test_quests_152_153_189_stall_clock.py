"""The Coast Isn't Clear (quest 152, Westfall), Red Leather Bandanas (quest
153, Westfall) and Bloodscalp Ears (quest 189, Stranglethorn Vale) are
finished by a quester that takes them, hunts their creatures and hands them
in (#1932, #1933, #2098).

Quest 152 asks for 7 kills each of creatures 126, 171, 127 and 517 (level 19,
MinLevel 10; the four are levels 12 to 19 and spawn on the continent map,
25, 33, 22 and 28 times). The other two tickets name an item objective: 15 of item 829 (quest 153, level 15,
MinLevel 10) and 15 of item 1519 (quest 189, level 35, MinLevel 30), each
dropped by several creatures. Read-only against the dev realm (2026-12-01),
every dropper of both quests has a quest-required loot row of 80 percent and
spawns on the continent map in the quest's own zone, within the level of a
quester of the quest's own level (levels 10 to 18 for 153, 33 to 37 for 189).
So nothing in the rows stops a quester (quest 152's spawn rows carry no
zone, the ticket's "0 spawns in zone" was the detector's reading, #2832).

What did stop the questers in the ledger was the stall clock, not the world.
Every "its objectives did not move for 2 hours of play" row of the three quests
was filed before 2026-11-02, when a quest waiting its turn behind another
held quest still ran its clock (questers._working). No quester has filed
any of them broken since. These tests pin that: the quest is taken, hunted
and handed in, and it is not found stalled while the quester hunts a nearer
quest of the same zone first.

Coordinates are invented (the fixture fixes the rule, not the map); the
entries, item ids, counts, levels and zones are the ticket's rows.
"""

import unittest

import classquest
import questers
from test_questers import WESTFALL, giver, mirra, quest, spawn

STRANGLETHORN = 33
BANDANAS = 829
BANDANA_DROPPERS = (95, 121, 122, 449, 450, 481, 502, 504, 589, 590, 6180)
EARS = 1519
EAR_DROPPERS = (587, 588, 595, 597, 660, 671, 694, 697, 699, 701, 702)
COAST_MURLOCS = (126, 171, 127, 517)
NEARER_QUEST = 9001
NEARER_KILL = 9901


def item_world(
    qid, zone, level, min_level, item, droppers, droppers_level, title, kills=False
):
    row = quest(qid, zone, level, min_level=min_level, title=title)
    if kills:
        row.update(npc1=droppers[0], npc_count1=7)
        for n, entry in enumerate(droppers[1:], start=2):
            row.update({"npc%d" % n: entry, "npc_count%d" % n: 7})
    else:
        row.update(item1=item, item_count1=15)
    nearer = quest(
        NEARER_QUEST, zone, level, min_level=min_level, kill=NEARER_KILL, count=5
    )
    spawns = [
        spawn(7000 + i, entry, 900 + i * 7, 0, level=droppers_level, name="Dropper")
        for i, entry in enumerate(droppers)
    ]
    # The nearer quest's creature stands closer to the quester than any dropper.
    spawns.append(spawn(7900, NEARER_KILL, 60, 0, level=droppers_level, name="Near"))
    return questers.catalogue(
        [row, nearer],
        [
            giver(qid, "start", 5000 + qid, 3000 + qid, 0, 0),
            giver(qid, "end", 5000 + qid, 3000 + qid, 0, 0),
            giver(NEARER_QUEST, "start", 5990, 3990, 0, 0),
            giver(NEARER_QUEST, "end", 5990, 3990, 0, 0),
        ],
        spawns,
        [] if kills else [{"item": item, "entry": entry} for entry in droppers],
        [
            {"quest": qid, "kind": "creature", "entry": 3000 + qid},
            {"quest": NEARER_QUEST, "kind": "creature", "entry": 3990},
        ],
        [
            {"quest": qid, "kind": "creature", "entry": 3000 + qid},
            {"quest": NEARER_QUEST, "kind": "creature", "entry": 3990},
        ],
    )


class Case:
    qid = 0
    item = 0
    droppers = ()
    zone = 0
    level = 0

    def world(self):
        raise NotImplementedError

    def quester(self, log=None, items=0):
        log = {} if log is None else log
        return mirra(
            name="Kellan",
            level=self.level,
            zone_id=self.zone,
            x=10.0,
            y=0.0,
            quest_log=log,
            quest_progress={q: 0 for q in log},
            quest_objectives={q: {} for q in log},
            quest_item_objectives={self.qid: {self.item: items}},
            quests_done=frozenset()
            if NEARER_QUEST in log
            else frozenset({NEARER_QUEST}),
        )

    def test_it_is_taken_hunted_at_a_dropper_and_handed_in(self):
        cat = self.world()
        clock = questers.Clock()
        # The nearer quest is taken first; this pass is for the quest itself.
        member = self.quester(log={NEARER_QUEST: questers.STATUS_INCOMPLETE})
        take = questers.plan(cat, member, clock, 0.0)
        self.assertEqual(take.broken, ())
        self.assertEqual((take.move.kind, take.move.quest), (classquest.TAKE, self.qid))

        member = self.quester(log={self.qid: questers.STATUS_INCOMPLETE})
        hunt = questers.plan(cat, member, clock, 60.0)
        self.assertEqual(hunt.broken, ())
        self.assertEqual((hunt.move.kind, hunt.move.quest), (classquest.HUNT, self.qid))
        self.assertIn(hunt.move.spot.entry, self.droppers)

        done = self.quester(log={self.qid: questers.STATUS_COMPLETE}, items=15)
        turn_in = questers.plan(cat, done, clock, 120.0)
        self.assertEqual(
            (turn_in.move.kind, turn_in.move.quest), (classquest.TURN_IN, self.qid)
        )

    def test_it_waits_its_turn_behind_a_nearer_quest_and_is_never_stalled(self):
        cat = self.world()
        clock = questers.Clock()
        member = self.quester(
            log={
                NEARER_QUEST: questers.STATUS_INCOMPLETE,
                self.qid: questers.STATUS_INCOMPLETE,
            }
        )
        seen, last = [], 0
        for minute in range(0, 4 * 60, 5):
            # Each pass is told the quest its last move was for, as the
            # bridge tells it (`_quester_last`).
            p = questers.plan(cat, member, clock, minute * 60.0, last_quest=last)
            seen.extend(b.quest for b in p.broken)
            if p.move is not None:
                last = p.move.quest
            self.assertNotEqual(
                (p.move.kind, p.move.quest) if p.move else None,
                (classquest.ABANDON, self.qid),
            )
        # The nearer quest's creature is hunted first and, never progressing in
        # this replay, its clock does run out (the replay is long enough to
        # stall something); the quest behind it is not found broken.
        self.assertIn(NEARER_QUEST, seen)
        self.assertNotIn(self.qid, seen)


class TheCoastIsntClear(Case, unittest.TestCase):
    qid = 152
    item = 0
    droppers = COAST_MURLOCS
    zone = WESTFALL
    level = 18

    def world(self):
        return item_world(
            152,
            WESTFALL,
            19,
            10,
            0,
            COAST_MURLOCS,
            17,
            "The Coast Isn't Clear",
            kills=True,
        )

    def quester(self, log=None, items=0):
        member = super().quester(log, items)
        return questers.Member(**{**member.__dict__, "quest_item_objectives": {}})


class RedLeatherBandanas(Case, unittest.TestCase):
    qid = 153
    item = BANDANAS
    droppers = BANDANA_DROPPERS
    zone = WESTFALL
    level = 15

    def world(self):
        return item_world(
            153,
            WESTFALL,
            15,
            10,
            BANDANAS,
            BANDANA_DROPPERS,
            14,
            "Red Leather Bandanas",
        )


class BloodscalpEars(Case, unittest.TestCase):
    qid = 189
    item = EARS
    droppers = EAR_DROPPERS
    zone = STRANGLETHORN
    level = 36

    def world(self):
        return item_world(
            189, STRANGLETHORN, 35, 30, EARS, EAR_DROPPERS, 35, "Bloodscalp Ears"
        )


if __name__ == "__main__":
    unittest.main()
