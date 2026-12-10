"""Quest 691 Worth Its Weight in Gold: a quester can finish it given the world rows.

The ticket's world rows: QuestLevel 36, MinLevel 30, Arathi Highlands;
required item 4503 (Witherbark Tusk) x10, dropped by creature entries 2552,
2553, 2554, 2555, 2556, 2557, 2558, 2605; required item 4522 (Witherbark
Medicine Pouch) x4, dropped by creature entry 2555; required item 5040
(Shadow Hunter Knife) x1, dropped by creature entry 2557.

Every required item has a creature that drops it, so the quest has a huntable
objective for each item. The quester hunts the droppers of the items still
short. Once it has 10 tusks it hunts only 2555 for the pouches and 2557 for
the knife. It hands the quest in when it holds all three items. The stored
reason is the stall clock's STALLED row (questers.BROKEN_SQL writes it). The
quester pass reads that row as LEDGER_STALLED, one quester's attempt, and does
not hold the quest broken for that reason. Nothing in these rows stops a
quester.

The giver/ender entry, the spawn coordinates and the creature levels are
fixture-only: the ticket lists no giver, ender or spawn rows.
"""

import unittest

import classquest
import questers
from test_questers import HUMAN, PRIEST, giver, mirra, quest, spawn, world

WORTH_ITS_WEIGHT = 691
ARATHI = 45
TUSK, POUCH, KNIFE = 4503, 4522, 5040
WANTED = {TUSK: 10, POUCH: 4, KNIFE: 1}
TUSK_DROPPERS = (2552, 2553, 2554, 2555, 2556, 2557, 2558, 2605)
POUCH_DROPPER = 2555
KNIFE_DROPPER = 2557


def worth_world():
    row = quest(
        WORTH_ITS_WEIGHT,
        ARATHI,
        36,
        min_level=30,
        title="Worth Its Weight in Gold",
    )
    row.update(
        item1=TUSK,
        item_count1=WANTED[TUSK],
        item2=POUCH,
        item_count2=WANTED[POUCH],
        item3=KNIFE,
        item_count3=WANTED[KNIFE],
    )
    spawns = [
        spawn(7000 + i, entry, 100.0 * (i + 1), 0.0, level=35)
        for i, entry in enumerate(TUSK_DROPPERS)
    ]
    loot = [{"item": TUSK, "entry": entry} for entry in TUSK_DROPPERS]
    loot += [
        {"item": POUCH, "entry": POUCH_DROPPER},
        {"item": KNIFE, "entry": KNIFE_DROPPER},
    ]
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(WORTH_ITS_WEIGHT, "start", 9691, 2771, 0, 0),
            giver(WORTH_ITS_WEIGHT, "end", 9691, 2771, 0, 0),
        ],
        extra_spawns=spawns,
        extra_loot=loot,
    )


def holder(tusks=0, pouches=0, knives=0, status=questers.STATUS_INCOMPLETE):
    return mirra(
        name="Fizzik",
        level=36,
        race=HUMAN,
        class_id=PRIEST,
        zone_id=ARATHI,
        map_id=0,
        x=0.0,
        y=0.0,
        quest_log={WORTH_ITS_WEIGHT: status},
        quest_progress={WORTH_ITS_WEIGHT: tusks + pouches + knives},
        quest_item_objectives={
            WORTH_ITS_WEIGHT: {TUSK: tusks, POUCH: pouches, KNIFE: knives}
        },
    )


def hunt_of(cat, member):
    move = questers.plan(cat, member, questers.Clock(), 0.0).move
    step = questers.step_for(member, move, 99, quest=cat.quest(WORTH_ITS_WEIGHT))
    return move, [row.command for row in step.rows]


class CanFinishWorthItsWeightInGold(unittest.TestCase):
    def test_the_catalogue_reads_all_three_items_and_their_droppers(self):
        row = worth_world().quest(WORTH_ITS_WEIGHT)
        self.assertEqual(dict(row.items), WANTED)
        self.assertEqual(
            {entry for item, entry in row.drops if item == TUSK}, set(TUSK_DROPPERS)
        )
        self.assertEqual({e for i, e in row.drops if i == POUCH}, {POUCH_DROPPER})
        self.assertEqual({e for i, e in row.drops if i == KNIFE}, {KNIFE_DROPPER})

    def test_the_quest_is_open_to_a_fresh_quester(self):
        cat = worth_world()
        fresh = questers.Member(**{**holder().__dict__, "quest_log": {}})
        self.assertTrue(questers.open_to(cat, fresh, WORTH_ITS_WEIGHT))

    def test_it_hunts_a_tusk_dropper_first(self):
        move, rows = hunt_of(worth_world(), holder())
        self.assertEqual((move.kind, move.quest), (classquest.HUNT, WORTH_ITS_WEIGHT))
        self.assertIn(move.spot.entry, TUSK_DROPPERS)
        self.assertIn("item:%d count:10" % TUSK, rows[0])

    def test_with_the_tusks_it_hunts_the_pouch_dropper(self):
        move, rows = hunt_of(worth_world(), holder(tusks=10))
        self.assertEqual(move.spot.entry, POUCH_DROPPER)
        self.assertIn("item:%d count:4" % POUCH, rows[0])

    def test_with_tusks_and_pouches_it_hunts_the_knife_dropper(self):
        move, rows = hunt_of(worth_world(), holder(tusks=10, pouches=4))
        self.assertEqual(move.spot.entry, KNIFE_DROPPER)
        self.assertIn("item:%d count:1" % KNIFE, rows[0])

    def test_the_short_entries_follow_each_item_counter(self):
        row = worth_world().quest(WORTH_ITS_WEIGHT)
        short = questers._short_entries
        self.assertEqual(short(holder(), WORTH_ITS_WEIGHT, row), set(TUSK_DROPPERS))
        self.assertEqual(
            short(holder(tusks=10), WORTH_ITS_WEIGHT, row),
            {POUCH_DROPPER, KNIFE_DROPPER},
        )
        self.assertEqual(
            short(holder(tusks=10, pouches=4, knives=1), WORTH_ITS_WEIGHT, row),
            set(),
        )

    def test_it_hands_in_with_every_item(self):
        member = holder(10, 4, 1, status=questers.STATUS_COMPLETE)
        move = questers.plan(worth_world(), member, questers.Clock(), 0.0).move
        self.assertEqual(
            (move.kind, move.quest), (classquest.TURN_IN, WORTH_ITS_WEIGHT)
        )

    def test_a_held_stall_is_retried_while_a_dropper_is_in_reach(self):
        cat = worth_world()
        held = {WORTH_ITS_WEIGHT: questers.STALLED}
        self.assertEqual(
            questers.stalled_holds_with_actionable_objectives(
                cat, holder(tusks=10), held
            ),
            frozenset({WORTH_ITS_WEIGHT}),
        )

    def test_two_idle_hours_give_the_sourced_stall_read_as_one_attempt(self):
        # Every required item has a spawned dropper, so two hours of
        # stillness is the plain STALLED reason, not STALLED_UNSOURCED, and
        # the ledger row BROKEN_SQL writes for it does not hold the quest
        # broken once the memo lets it go.
        cat = worth_world()
        reason = questers._broken_reason(
            cat.quest(WORTH_ITS_WEIGHT),
            cat.facts[WORTH_ITS_WEIGHT],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)
        state = questers.ledger_state(questers.LEDGER_BROKEN, reason)
        self.assertEqual(state, questers.LEDGER_STALLED)
        ledger = {("Fizzik", WORTH_ITS_WEIGHT): state}
        self.assertNotIn(WORTH_ITS_WEIGHT, questers.known_broken("Fizzik", {}, ledger))


if __name__ == "__main__":
    unittest.main()
