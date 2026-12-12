"""Quest 899 Consumed by Hatred: a quester can finish it given the world rows.

The ticket's world rows: QuestLevel 20, MinLevel 14, The Barrens (zone 17);
required item 5085 (Bristleback Quilboar Tusk) x60, dropped by creature
entries 3258, 3259, 3260, 3261, 3262, 3263.

Every required item has creatures that drop it, so the quest has a huntable
objective. The quester hunts the droppers while it is still short of tusks,
hands the quest in at 60, and reads its two-hour stall as one quester's
attempt (LEDGER_STALLED), not as a fact about the quest. The stored stall
reasons in the ticket are one attempt each; the take refusal "already in the
quest log" is a log-state observation.

The giver/ender entries, the spawn coordinates and the creature levels are
fixture-only: the ticket lists no giver, ender or spawn rows.
"""

import unittest

import classquest
import levelroute
import questers
from test_questers import ORC, WARRIOR, giver, mirra, quest, spawn, world

CONSUMED_BY_HATRED = 899
BARRENS = 17
MAP = 1
TUSK = 5085
WANTED = {TUSK: 60}
DROPPERS = (3258, 3259, 3260, 3261, 3262, 3263)
GIVER_GUID, GIVER_ENTRY = 9899, 2899


def hatred_world():
    row = quest(
        CONSUMED_BY_HATRED,
        BARRENS,
        20,
        min_level=14,
        title="Consumed by Hatred",
    )
    row.update(item1=TUSK, item_count1=WANTED[TUSK])
    spawns = [
        spawn(8000 + i, entry, 100.0 * (i + 1), 0.0, level=16, map_id=MAP)
        for i, entry in enumerate(DROPPERS)
    ]
    loot = [{"item": TUSK, "entry": entry} for entry in DROPPERS]
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(
                CONSUMED_BY_HATRED, "start", GIVER_GUID, GIVER_ENTRY, 0, 0, map_id=MAP
            ),
            giver(CONSUMED_BY_HATRED, "end", GIVER_GUID, GIVER_ENTRY, 0, 0, map_id=MAP),
        ],
        extra_spawns=spawns,
        extra_loot=loot,
    )


def holder(level=20, tusks=0, status=questers.STATUS_INCOMPLETE, log=True):
    return mirra(
        name="Brannok",
        level=level,
        race=ORC,
        class_id=WARRIOR,
        zone_id=BARRENS,
        map_id=MAP,
        x=0.0,
        y=0.0,
        quest_log={CONSUMED_BY_HATRED: status} if log else {},
        quest_progress={CONSUMED_BY_HATRED: tusks},
        quest_item_objectives={CONSUMED_BY_HATRED: {TUSK: tusks}},
    )


def hunt_of(cat, member):
    move = questers.plan(cat, member, questers.Clock(), 0.0).move
    step = questers.step_for(member, move, 99, quest=cat.quest(CONSUMED_BY_HATRED))
    return move, [row.command for row in step.rows]


class CanFinishConsumedByHatred(unittest.TestCase):
    def test_the_catalogue_reads_the_tusk_and_its_droppers(self):
        row = hatred_world().quest(CONSUMED_BY_HATRED)
        self.assertEqual(dict(row.items), WANTED)
        self.assertEqual(
            {entry for item, entry in row.drops if item == TUSK}, set(DROPPERS)
        )

    def test_the_quest_opens_to_a_fresh_quester_within_the_level_rule(self):
        # A level-20 quest opens at QuestLevel minus levelroute.ABOVE (17), the
        # levelling rule that holds it back from a quester far under it. Below
        # that the quest is closed by design, not broken, so the stall reasons
        # above cannot come from this gate.
        cat = hatred_world()
        at_rule = 20 - levelroute.ABOVE
        for level, expected in ((at_rule - 1, False), (at_rule, True)):
            fresh = questers.Member(**{**holder(level=level, log=False).__dict__})
            self.assertIs(
                questers.open_to(cat, fresh, CONSUMED_BY_HATRED), expected, level
            )

    def test_it_hunts_a_tusk_dropper_first_for_sixty_tusks(self):
        move, rows = hunt_of(hatred_world(), holder())
        self.assertEqual((move.kind, move.quest), (classquest.HUNT, CONSUMED_BY_HATRED))
        self.assertIn(move.spot.entry, DROPPERS)
        self.assertIn("item:%d count:60" % TUSK, rows[0])

    def test_it_keeps_hunting_droppers_at_fifty_nine_tusks(self):
        # Guards against a count cutoff below the 60 the objective needs.
        move, _ = hunt_of(hatred_world(), holder(tusks=59))
        self.assertEqual((move.kind, move.quest), (classquest.HUNT, CONSUMED_BY_HATRED))
        self.assertIn(move.spot.entry, DROPPERS)

    def test_the_short_entries_are_all_droppers_until_sixty(self):
        row = hatred_world().quest(CONSUMED_BY_HATRED)
        short = questers._short_entries
        self.assertEqual(short(holder(), CONSUMED_BY_HATRED, row), set(DROPPERS))
        self.assertEqual(short(holder(tusks=60), CONSUMED_BY_HATRED, row), set())

    def test_it_hands_in_with_sixty_tusks(self):
        member = holder(tusks=60, status=questers.STATUS_COMPLETE)
        move = questers.plan(hatred_world(), member, questers.Clock(), 0.0).move
        self.assertEqual(
            (move.kind, move.quest), (classquest.TURN_IN, CONSUMED_BY_HATRED)
        )

    def test_a_held_stall_is_retried_while_a_dropper_is_in_reach(self):
        cat = hatred_world()
        held = {CONSUMED_BY_HATRED: questers.STALLED}
        self.assertEqual(
            questers.stalled_holds_with_actionable_objectives(
                cat, holder(tusks=30), held
            ),
            frozenset({CONSUMED_BY_HATRED}),
        )

    def test_two_idle_hours_give_the_sourced_stall_read_as_one_attempt(self):
        # Every required item has spawned droppers, so two hours of stillness
        # is the plain STALLED reason, not STALLED_UNSOURCED, and the ledger
        # row it writes does not hold the quest broken for good.
        cat = hatred_world()
        reason = questers._broken_reason(
            cat.quest(CONSUMED_BY_HATRED),
            cat.facts[CONSUMED_BY_HATRED],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)
        state = questers.ledger_state(questers.LEDGER_BROKEN, reason)
        self.assertEqual(state, questers.LEDGER_STALLED)
        ledger = {("Brannok", CONSUMED_BY_HATRED): state}
        self.assertNotIn(
            CONSUMED_BY_HATRED, questers.known_broken("Brannok", {}, ledger)
        )


if __name__ == "__main__":
    unittest.main()
