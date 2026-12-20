"""Quest 1195 The Sacred Flame: the quester can finish it when a source for item 5868 exists.

The world rows (#4363, read 2026-12-16): QuestLevel 25, MinLevel 20, Thunder Bluff;
required item 5868 (Filled Etched Phial) x1, whose source is missing from the
world rows. No creature drops it, no chest holds it, the take does not hand it
over, and no use makes it. With no source, the quest is not open and a holder
stalls as STALLED_UNSOURCED_ITEM; with a dropper spawned, a quester takes it,
hunts the dropper, and hands it in.

The giver entry, spawn guid and position are fixture-only: the ticket names no
giver or spawn rows. No cause is keyed on the quest id: the lane cannot read the
live world, and such strings have claimed causes the world database contradicts (#1953).
"""

import unittest

import classquest
import questers
import questledger
from test_questers import ended, giver, mirra, quest, spawn

THUNDER_BLUFF = 215
SACRED_FLAME = 1195
FILLED_ETCHED_PHIAL = 5868
WANTED = 1
DROPPER = 9001
GIVER = 9002


def sacred_flame_world(with_dropper=True):
    row = quest(
        SACRED_FLAME,
        THUNDER_BLUFF,
        25,
        min_level=20,
        title="The Sacred Flame",
    )
    row.update(item1=FILLED_ETCHED_PHIAL, item_count1=WANTED)
    loot = []
    spawns = []
    if with_dropper:
        loot = [{"item": FILLED_ETCHED_PHIAL, "entry": DROPPER}]
        spawns = [spawn(9100, DROPPER, 100.0, 0.0, level=25, name="Flame Keeper")]
    return questers.catalogue(
        [row],
        [
            giver(SACRED_FLAME, "start", 9901, GIVER, 0, 0),
            giver(SACRED_FLAME, "end", 9901, GIVER, 0, 0),
        ],
        spawns,
        loot,
        [{"quest": SACRED_FLAME, "kind": "creature", "entry": GIVER}],
        [ended(SACRED_FLAME, GIVER)],
    )


def member(**kw):
    base = dict(level=25, zone_id=THUNDER_BLUFF)
    base.update(kw)
    return mirra(**base)


def holder(has_phial=0, status=questers.STATUS_INCOMPLETE, **kw):
    base = dict(
        quest_log={SACRED_FLAME: status},
        quest_progress={SACRED_FLAME: has_phial},
        quest_item_objectives={SACRED_FLAME: {FILLED_ETCHED_PHIAL: has_phial}},
    )
    base.update(kw)
    return member(**base)


class SacredFlameWithDropper(unittest.TestCase):
    def test_the_quest_is_open_and_taken(self):
        cat = sacred_flame_world()
        self.assertTrue(questers.open_to(cat, member(), SACRED_FLAME))
        take = questers.plan(cat, member(), questers.Clock(), 0.0)
        self.assertEqual(
            (take.move.kind, take.move.quest),
            (classquest.TAKE, SACRED_FLAME),
        )

    def test_a_holder_hunts_the_dropper_for_the_phial(self):
        cat = sacred_flame_world()
        hunt = questers.plan(cat, holder(), questers.Clock(), 0.0)
        self.assertEqual(
            (hunt.move.kind, hunt.move.quest),
            (classquest.HUNT, SACRED_FLAME),
        )
        self.assertEqual(hunt.move.spot.entry, DROPPER)

    def test_the_phial_is_handed_in(self):
        cat = sacred_flame_world()
        done = holder(has_phial=WANTED, status=questers.STATUS_COMPLETE)
        hand_in = questers.plan(cat, done, questers.Clock(), 0.0)
        self.assertEqual(
            (hand_in.move.kind, hand_in.move.quest),
            (classquest.TURN_IN, SACRED_FLAME),
        )


class SacredFlameWithNoSource(unittest.TestCase):
    def test_no_source_means_the_quest_is_not_open(self):
        cat = sacred_flame_world(with_dropper=False)
        self.assertFalse(questers.open_to(cat, member(), SACRED_FLAME))

    def test_a_holder_stalls_with_an_item_sourcing_reason(self):
        cat = sacred_flame_world(with_dropper=False)
        clock = questers.Clock()
        questers.plan(cat, holder(), clock, 0.0, last_quest=SACRED_FLAME)
        for i in range(1, questers.STALL_SECONDS // questers.PLAY_GAP_SECONDS + 1):
            questers.plan(
                cat,
                holder(),
                clock,
                i * questers.PLAY_GAP_SECONDS,
                last_quest=SACRED_FLAME,
            )
        plan = questers.plan(
            cat,
            holder(),
            clock,
            questers.STALL_SECONDS,
            last_quest=SACRED_FLAME,
        )
        reasons = [b.reason for b in plan.broken if b.quest == SACRED_FLAME]
        self.assertEqual(len(reasons), 1, reasons)
        self.assertTrue(reasons[0].startswith(questledger.STALLED), reasons[0])
        self.assertIn("5868", reasons[0])
        self.assertIs(
            questledger.classify_reason(reasons[0]),
            questledger.BrokenKind.STALLED_UNSOURCED_ITEM,
        )


if __name__ == "__main__":
    unittest.main()
