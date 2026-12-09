"""Quest 917 Webwood Egg: a quester can finish it given the world rows.

The ticket's world rows: QuestLevel 5, MinLevel 1, previous quest 916;
required item 5167 (Webwood Egg) x1, whose gameobject loot source is entry
4406. No creature drops it and no vendor sells it.

The world rows name a gameobject loot source for the required item. The
quester pass opens a spawned chest for such an item (use-gameobject), so with
entry 4406 spawned a quester takes the quest, opens the chest until it holds
the egg, and hands it in; a stall on it reads plain STALLED, not
STALLED_UNSOURCED, because a source exists. The pass writes STALLED_UNSOURCED
only when the chest spawns it read held none of these chests. The ticket
names no giver, ender, zone or spawn rows; the fixture giver, ender and spawn
below are fixture-only, in the same shape the questers' reads use, and the
fixture zone 141 (Teldrassil) stands in for the zone the ticket leaves out.

No quest-id-keyed reason string applies; matching tests in this repo pin the
objective and the hand-in, not an id.
"""

import unittest

import classquest
import questers
from test_questers import HUMAN, PRIEST, giver, mirra, quest, spawn

WEBWOOD_EGG = 917
PREVIOUS = 916
TELDRASSIL = 141
EGG = 5167
CHEST = 4406
GIVER = 9000


def chest_spawn(guid, entry, x, y, map_id=0):
    return {
        "guid": guid,
        "entry": entry,
        "map_id": map_id,
        "x": x,
        "y": y,
        "name": "Webwood Egg",
        "rank": 0,
        "level": 0,
        "z": 0.0,
    }


def world(spawned=True):
    egg = quest(
        WEBWOOD_EGG, TELDRASSIL, 5, min_level=1, prev=PREVIOUS, title="Webwood Egg"
    )
    egg["item1"], egg["item_count1"] = EGG, 1
    before = quest(PREVIOUS, TELDRASSIL, 4, min_level=1, title="Before")
    givers = [
        giver(q, role, 9000 + q, GIVER, 0.0, 0.0)
        for q in (WEBWOOD_EGG, PREVIOUS)
        for role in ("start", "end")
    ]
    named = [{"quest": q, "kind": "creature", "entry": GIVER}
             for q in (WEBWOOD_EGG, PREVIOUS)]
    return questers.catalogue(
        [before, egg],
        givers,
        [],
        [],
        named,
        named,
        chest_rows=[{"item": EGG, "entry": CHEST}],
        object_rows=[chest_spawn(1, CHEST, 100.0, 0.0)] if spawned else [],
    )


def holder(have=0, status=questers.STATUS_INCOMPLETE, log=True):
    base = dict(
        name="Tharn",
        level=5,
        race=HUMAN,
        class_id=PRIEST,
        map_id=0,
        x=0.0,
        y=0.0,
        zone_id=TELDRASSIL,
        quests_done=frozenset({PREVIOUS}),
    )
    if log:
        base["quest_log"] = {WEBWOOD_EGG: status}
    base["quest_progress"] = {WEBWOOD_EGG: have}
    base["quest_item_objectives"] = {WEBWOOD_EGG: {EGG: have}}
    return mirra(**base)


class CanFinishWebwoodEgg(unittest.TestCase):
    def test_the_catalogue_reads_the_egg_and_its_chest(self):
        row = world().quest(WEBWOOD_EGG)
        self.assertEqual(row.items, ((EGG, 1),))
        self.assertEqual(row.drops, ())
        (use,) = [u for u in row.uses if u.item == EGG]
        self.assertEqual(
            (use.verb, use.item, use.count), (classquest.USE_OBJECT, EGG, 1)
        )
        self.assertEqual(use.targets, (CHEST,))

    def test_the_quest_is_open_to_a_fresh_quester(self):
        cat = world()
        fresh = questers.Member(**{**holder(log=False).__dict__, "quest_log": {}})
        self.assertTrue(questers.open_to(cat, fresh, WEBWOOD_EGG))

    def test_it_takes_as_a_fresh_quester(self):
        cat = world()
        fresh = questers.Member(**{**holder(log=False).__dict__, "quest_log": {}})
        move = questers.plan(cat, fresh, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TAKE, WEBWOOD_EGG))

    def test_it_opens_the_chest_for_the_egg(self):
        cat = world()
        move = questers.plan(cat, holder(), questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.USE, WEBWOOD_EGG))
        self.assertEqual(move.spot.entry, CHEST)
        step = questers.step_for(holder(), move, 0, cat.quest(WEBWOOD_EGG))
        self.assertEqual(step.rows[0].command, "use-gameobject %d" % CHEST)

    def test_it_hands_in_when_the_egg_is_held(self):
        cat = world()
        member = holder(
            have=1, status=questers.STATUS_COMPLETE,
        )
        move = questers.plan(cat, member, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, WEBWOOD_EGG))

    def test_two_idle_hours_give_the_sourced_stall_not_unsourced(self):
        # The item has a spawned gameobject source, so two hours of stillness
        # is the plain STALLED reason, not STALLED_UNSOURCED, and the ledger
        # row it writes reads as one quester's attempt, not a fact about the
        # quest.
        cat = world()
        reason = questers._broken_reason(
            cat.quest(WEBWOOD_EGG),
            cat.facts[WEBWOOD_EGG],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)
        self.assertNotEqual(reason, questers.STALLED_UNSOURCED)
        self.assertEqual(
            questers.LEDGER_STALLED,
            questers.ledger_state("broken", reason),
        )


class WhenTheChestIsNotSpawned(unittest.TestCase):
    def test_the_stall_is_unsourced_without_a_spawn(self):
        cat = world(spawned=False)
        reason = questers._broken_reason(
            cat.quest(WEBWOOD_EGG),
            cat.facts[WEBWOOD_EGG],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED_UNSOURCED)


if __name__ == "__main__":
    unittest.main()
