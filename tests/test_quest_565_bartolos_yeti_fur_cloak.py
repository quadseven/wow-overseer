"""Quest 565 Bartolo's Yeti Fur Cloak (Hillsbrad Foothills, level 34).

The ticket's world rows: QuestLevel 34, MinLevel 29; required item 2997
(Bolt of Woolen Cloth) x1 from gameobject loot; required item 2321 (Fine
Thread) x1 sold by vendors only; required item 3719 (Hillman's Cloak) x1
with no source in the world rows; required item 3720 (Yeti Fur) x10 dropped
by creature entries 2248, 2249, 2250, 2251, 2452, 4504.

Item 2997 is chest loot only (gameobject entries in the ticket's rows), so the fixture models it with chest rows and one spawned chest, the way the quest-629 fixture models its tablet shard. Item 3719 (Hillman's Cloak) has no source at all: no creature drops it, no
chest holds it, no quest hands it over, and no vendor sells it. Item 2321
(Fine Thread) is sold by vendors only, which questers cannot buy from. A
quester holding the quest cannot finish it, and after two hours of play its
stall reason must name the unsourced item (STALLED_UNSOURCED), not the
generic STALLED, because the world rows prove no one can obtain Hillman's
Cloak.

The giver/ender entry, the yeti spawn coordinates and creature levels are
fixture-only: the ticket lists no giver, ender or spawn rows.
"""

import unittest

import classquest
import questers
from test_questers import HUMAN, PRIEST, ended, giver, mirra, quest, spawn, started

BARTOLO_YETI_FUR_CLOAK = 565
HILLSBARAD = 267
BOLT_OF_WOOLLEN_CLOTH, FINE_THREAD, HILLMANS_CLOAK, YETI_FUR = 2997, 2321, 3719, 3720
YETI_DROPPERS = (2248, 2249, 2250, 2251, 2452, 4504)
BOLT_CHESTS = (2847, 2849, 2850)
# Fixture-only entries: the ticket lists no giver or spawn rows.
GIVER = 9002


def yeti_fur_world():
    row = quest(
        BARTOLO_YETI_FUR_CLOAK,
        HILLSBARAD,
        34,
        min_level=29,
        title="Bartolo's Yeti Fur Cloak",
    )
    row.update(
        item1=BOLT_OF_WOOLLEN_CLOTH,
        item_count1=1,
        item2=FINE_THREAD,
        item_count2=1,
        item3=HILLMANS_CLOAK,
        item_count3=1,
        item4=YETI_FUR,
        item_count4=10,
    )
    loot = [{"item": YETI_FUR, "entry": entry} for entry in YETI_DROPPERS]
    spawns = [
        spawn(9000 + i, entry, 100.0 * (i + 1), 0.0, level=34)
        for i, entry in enumerate(YETI_DROPPERS)
    ]
    givers = [
        giver(BARTOLO_YETI_FUR_CLOAK, "start", 9651, GIVER, 0, 0),
        giver(BARTOLO_YETI_FUR_CLOAK, "end", 9651, GIVER, 0, 0),
    ]
    # The Bolt is gameobject loot in the ticket's rows (entries 2847, 2849,
    # 2850, ...): a chest source, modelled the way the quest-629 fixture
    # models its tablet shard, with one of the chests spawned.
    chest = {
        "guid": 28470,
        "entry": BOLT_CHESTS[0],
        "map_id": 0,
        "x": 50.0,
        "y": 0.0,
        "name": "Wool chest",
        "rank": 0,
        "level": 0,
        "z": 0.0,
    }
    return questers.catalogue(
        [row],
        givers,
        spawns,
        loot,
        [started(BARTOLO_YETI_FUR_CLOAK, GIVER)],
        [ended(BARTOLO_YETI_FUR_CLOAK, GIVER)],
        chest_rows=[{"item": BOLT_OF_WOOLLEN_CLOTH, "entry": e} for e in BOLT_CHESTS],
        object_rows=[chest],
    )


def member(**kw):
    base = dict(
        level=34,
        race=HUMAN,
        class_id=PRIEST,
        zone_id=HILLSBARAD,
        map_id=0,
        x=0.0,
        y=0.0,
    )
    base.update(kw)
    return mirra(**base)


def holder(**kw):
    base = dict(
        quest_log={BARTOLO_YETI_FUR_CLOAK: questers.STATUS_INCOMPLETE},
        quest_progress={BARTOLO_YETI_FUR_CLOAK: 0},
        quest_item_objectives={BARTOLO_YETI_FUR_CLOAK: {}},
    )
    base.update(kw)
    return member(**base)


class BartolosYetiFurCloak(unittest.TestCase):
    def test_a_fresh_quester_cannot_take_it_unsourced_item(self):
        cat = yeti_fur_world()
        # The quest is in reach, but the giver failure names the unsourced
        # item: Fine Thread has no creature dropper, no chest and no take.
        p = questers.plan(cat, member(), questers.Clock(), 0.0)
        reasons = [b.reason for b in p.broken if b.quest == BARTOLO_YETI_FUR_CLOAK]
        self.assertEqual(len(reasons), 1)
        self.assertEqual(reasons[0], questers.UNSOURCED_ITEM % FINE_THREAD)
        # It is never offered as a take.
        if p.move is not None:
            self.assertNotEqual(p.move.quest, BARTOLO_YETI_FUR_CLOAK)

    def test_a_held_quest_stalls_with_the_unsourced_item_reason(self):
        cat = yeti_fur_world()
        held = holder()
        clock = questers.Clock()
        # Not stalled on the first pass.
        p = questers.plan(cat, held, clock, 0.0, last_quest=BARTOLO_YETI_FUR_CLOAK)
        self.assertEqual(
            [b.reason for b in p.broken if b.quest == BARTOLO_YETI_FUR_CLOAK], []
        )
        # Two hours of play: the plain stall is replaced by the unsourced
        # item reason because Fine Thread (and Hillman's Cloak) have no
        # source a quester can work.
        for i in range(1, 13):
            p = questers.plan(
                cat, held, clock, 600.0 * i, last_quest=BARTOLO_YETI_FUR_CLOAK
            )
        reasons = [b.reason for b in p.broken if b.quest == BARTOLO_YETI_FUR_CLOAK]
        self.assertEqual(len(reasons), 1)
        self.assertEqual(reasons[0], questers.STALLED_UNSOURCED)
        self.assertNotEqual(reasons[0], questers.STALLED)

    def test_the_unsourced_items_are_hillmans_cloak_and_fine_thread(self):
        cat = yeti_fur_world()
        row = cat.quest(BARTOLO_YETI_FUR_CLOAK)
        unsourced = dict(classquest.unsourced_items(row))
        self.assertIn(FINE_THREAD, unsourced)
        self.assertIn(HILLMANS_CLOAK, unsourced)
        # Yeti Fur has a creature dropper, Bolt of Woolen Cloth is chest loot.
        self.assertNotIn(YETI_FUR, unsourced)
        self.assertNotIn(BOLT_OF_WOOLLEN_CLOTH, unsourced)


if __name__ == "__main__":
    unittest.main()
