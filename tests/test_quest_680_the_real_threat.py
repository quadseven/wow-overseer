"""Quest 680 The Real Threat: a quester can finish it, and its stall is a stall, not a blocker (#3496).

The ticket's world rows: QuestLevel 40, MinLevel 30, Arathi Highlands;
required item 4551 (Or'Kalar's Head) x1, dropped by creature entry 2773.
Those rows do not report whether or where that creature is spawned. This
fixture adds a spawn to exercise the existing planner path when the listed
dropper is available; it cannot establish the live spawn state.

With that fixture, a quester can take the item-only quest, hunt the dropper,
and hand in the head. The two-hour reason is the generic STALLED reason, and
the ledger reader treats that reason as one attempt rather than a durable
block. No cause is keyed on this quest's id; the lane cannot read the live
world, and such strings have claimed causes the world database contradicts
(#1953).

The giver, ender, creature level, spawn guid and coordinates are fixture-only:
the ticket lists no giver, ender or spawn detail. The fixture rows use the
helpers of test_questers, following the QUESTS_SQL, GIVERS_SQL, LOOT_SQL and
SPAWNS_SQL shapes read by questers.catalogue.
"""

import unittest

import classquest
import questers
from test_questers import HUMAN, PRIEST, giver, mirra, quest, spawn, world

THREAT = 680
ORKLARS_HEAD = 4551
HEAD_DROPPER = 2773
ARATHI = 45
GIVER = 91950  # fixture-only
GIVER_ENTRY = 92460  # fixture-only


def real_threat_world():
    row = quest(THREAT, ARATHI, 40, min_level=30, title="The Real Threat")
    row.update(item1=ORKLARS_HEAD, item_count1=1)
    spawns = [
        spawn(7773, HEAD_DROPPER, 100.0, 0.0, level=40, name="Objective creature")
    ]
    loot = [{"item": ORKLARS_HEAD, "entry": HEAD_DROPPER}]
    return world(
        extra_quests=[row],
        extra_givers=[
            giver(THREAT, "start", GIVER, GIVER_ENTRY, 0, 0),
            giver(THREAT, "end", GIVER, GIVER_ENTRY, 0, 0),
        ],
        extra_spawns=spawns,
        extra_loot=loot,
    )


def holder(heads=0, status=questers.STATUS_INCOMPLETE, in_log=True):
    base = dict(
        name="Morwick",
        level=40,
        race=HUMAN,
        class_id=PRIEST,
        zone_id=ARATHI,
        x=0.0,
        y=0.0,
        quest_progress={THREAT: 0},
        quest_item_objectives={THREAT: {ORKLARS_HEAD: heads}},
    )
    if in_log:
        base["quest_log"] = {THREAT: status}
    return mirra(**base)


class CanFinishTheRealThreat(unittest.TestCase):
    def test_the_quest_is_open_to_a_fresh_quester(self):
        cat = real_threat_world()
        fresh = questers.Member(**{**holder().__dict__, "quest_log": {}})
        self.assertTrue(questers.open_to(cat, fresh, THREAT))

    def test_it_hunts_the_dropper_when_short(self):
        cat = real_threat_world()
        member = holder()
        move = questers.plan(cat, member, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.HUNT, THREAT))
        self.assertEqual(move.spot.entry, HEAD_DROPPER)
        step = questers.step_for(member, move, 99, quest=cat.quest(THREAT))
        self.assertIn("item:%d count:1" % ORKLARS_HEAD, step.rows[0].command)

    def test_it_hands_in_when_full(self):
        cat = real_threat_world()
        member = holder(heads=1, status=questers.STATUS_COMPLETE)
        move = questers.plan(cat, member, questers.Clock(), 0.0).move
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, THREAT))

    def test_the_short_objective_is_the_head_until_full(self):
        cat = real_threat_world()
        quest_row = cat.quest(THREAT)
        self.assertEqual(
            questers._short_entries(holder(), THREAT, quest_row),
            {HEAD_DROPPER},
        )
        self.assertEqual(
            questers._short_entries(holder(heads=1), THREAT, quest_row),
            set(),
        )

    def test_two_idle_hours_give_the_plain_stall_not_unsourced(self):
        # This fixture has a spawned dropper, so two hours of stillness is the
        # plain STALLED reason, not STALLED_UNSOURCED.
        cat = real_threat_world()
        reason = questers._broken_reason(
            cat.quest(THREAT),
            cat.facts[THREAT],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)
        self.assertNotEqual(reason, questers.STALLED_UNSOURCED)
        state = questers.ledger_state("broken", reason)
        self.assertEqual(questers.LEDGER_STALLED, state)
        ledger = {("Morwick", THREAT): state}
        self.assertEqual(frozenset(), questers.known_broken("Morwick", {}, ledger))


if __name__ == "__main__":
    unittest.main()
