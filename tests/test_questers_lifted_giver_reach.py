"""Freeing giver-not-in-reach ledger holds whose giver spawns in the world (#4627).

Before #4731, a take refused with "the quest giver would not give it: no giver
of that quest in reach" (`questledger.BrokenKind.REFUSED_TAKE_NO_GIVER`) broke
the quest in the ledger after three tries even when the giver had a live spawn
that was only dead at the moment of the ask. Since #4731 waits the respawn and
never breaks the quest on dead-giver windows, `questers.lifted_giver_reach`
frees those stored rows when the quest's giver has a spawn in the world today,
while keeping `GIVER_MISSING` ("the quest giver is not in the world"), quests
with no spawned giver, and every other refused-take or turn-in verdict held.

Expected verdicts and reasons come from ticket #4627 and
`questledger.BrokenKind`. Uses invented character names in Northshire.
"""

import ast
import pathlib
import unittest

import classquest
import questledger
import questers
from test_questers import NORTHSHIRE, giver, mirra, quest, spawn

SPAWNED_Q = 893
OTHER_Q = 895
NO_SPAWN_Q = 990
ELIG_Q = 896
IN_LOG_Q = 897
TURN_IN_Q = 898

SPAWNED_GIVER_GUID = 14350
SPAWNED_GIVER_ENTRY = 3433

# Sourced from ticket #4627 ("the reasons this change makes safe to free, and
# the ones to keep") and questledger.BrokenKind.
GIVER_REACH_REASON = (
    "the quest giver would not give it: no giver of that quest in reach"
)
GIVER_MISSING_REASON = "the quest giver is not in the world"
NOT_ELIGIBLE_REASON = (
    "the quest giver would not give it: not eligible "
    "(level, race, class, prerequisite or exclusive group)"
)
IN_LOG_REASON = "the quest giver would not give it: already in the quest log"
TURN_IN_REASON = "the turn-in NPC would not take it: no ender of that quest in reach"


def _world():
    quests = [
        quest(SPAWNED_Q, NORTHSHIRE, 24, kill=600, title="Spawned Giver Quest"),
        quest(OTHER_Q, NORTHSHIRE, 24, kill=601, title="Second Spawned Giver Quest"),
        quest(NO_SPAWN_Q, NORTHSHIRE, 24, kill=602, title="Unspawned Giver Quest"),
        quest(ELIG_Q, NORTHSHIRE, 24, kill=603, title="Eligibility Refusal Quest"),
        quest(IN_LOG_Q, NORTHSHIRE, 24, kill=604, title="Already In Log Quest"),
        quest(TURN_IN_Q, NORTHSHIRE, 24, kill=605, title="Turn-in Refusal Quest"),
    ]
    givers = [
        giver(
            SPAWNED_Q,
            "start",
            SPAWNED_GIVER_GUID,
            SPAWNED_GIVER_ENTRY,
            0,
            0,
            name="Marshal A",
        ),
        giver(
            SPAWNED_Q,
            "end",
            SPAWNED_GIVER_GUID,
            SPAWNED_GIVER_ENTRY,
            0,
            0,
            name="Marshal A",
        ),
        giver(OTHER_Q, "start", 14351, 3434, 20, 0, name="Marshal B"),
        giver(OTHER_Q, "end", 14351, 3434, 20, 0, name="Marshal B"),
        giver(ELIG_Q, "start", 14352, 3435, 40, 0, name="Marshal C"),
        giver(ELIG_Q, "end", 14352, 3435, 40, 0, name="Marshal C"),
        giver(IN_LOG_Q, "start", 14353, 3436, 60, 0, name="Marshal D"),
        giver(IN_LOG_Q, "end", 14353, 3436, 60, 0, name="Marshal D"),
        giver(TURN_IN_Q, "start", 14354, 3437, 80, 0, name="Marshal E"),
        giver(TURN_IN_Q, "end", 14354, 3437, 80, 0, name="Marshal E"),
        # NO_SPAWN_Q intentionally has no start-giver spawn row in the world.
        giver(NO_SPAWN_Q, "end", 14355, 3438, 100, 0, name="Marshal F"),
    ]
    spawns = [
        spawn(20001, 600, 10, 0),
        spawn(20002, 601, 30, 0),
        spawn(20003, 602, 50, 0),
        spawn(20004, 603, 70, 0),
        spawn(20005, 604, 90, 0),
        spawn(20006, 605, 110, 0),
    ]
    return questers.catalogue(quests, givers, spawns, [], [], [])


class TestLiftedGiverReach(unittest.TestCase):
    def test_verdict_classification_matches_ticket_reason(self):
        self.assertEqual(
            questledger.classify_reason(GIVER_REACH_REASON),
            questledger.BrokenKind.REFUSED_TAKE_NO_GIVER,
        )
        self.assertEqual(
            questledger.classify_reason(GIVER_MISSING_REASON),
            questledger.BrokenKind.GIVER_MISSING,
        )

    def test_frees_only_giver_reach_rows_with_spawned_giver_for_named_quester(self):
        cat = _world()
        reasons = {
            ("Mirra", SPAWNED_Q): GIVER_REACH_REASON,
            ("Tharn", OTHER_Q): GIVER_REACH_REASON,
            ("Mirra", NO_SPAWN_Q): GIVER_REACH_REASON,
            ("Mirra", ELIG_Q): NOT_ELIGIBLE_REASON,
            ("Mirra", IN_LOG_Q): IN_LOG_REASON,
            ("Mirra", TURN_IN_Q): TURN_IN_REASON,
            ("Mirra", 999999): GIVER_REACH_REASON,
        }
        self.assertEqual(
            questers.lifted_giver_reach(cat, "Mirra", reasons), {SPAWNED_Q}
        )
        self.assertEqual(questers.lifted_giver_reach(cat, "Tharn", reasons), {OTHER_Q})
        self.assertEqual(
            questers.lifted_giver_reach(
                cat, "Mirra", {("Mirra", SPAWNED_Q): GIVER_MISSING_REASON}
            ),
            frozenset(),
        )
        self.assertEqual(questers.lifted_giver_reach(cat, "Mirra", None), frozenset())

    def test_lifted_giver_reach_lets_quester_take_quest_again(self):
        cat = _world()
        m = mirra(level=24, zone_id=NORTHSHIRE, x=0.0)
        reasons = {
            ("Mirra", SPAWNED_Q): GIVER_REACH_REASON,
            ("Mirra", NO_SPAWN_Q): GIVER_REACH_REASON,
            ("Mirra", ELIG_Q): NOT_ELIGIBLE_REASON,
        }
        held = {
            SPAWNED_Q: GIVER_REACH_REASON,
            OTHER_Q: NOT_ELIGIBLE_REASON,
            NO_SPAWN_Q: GIVER_REACH_REASON,
            ELIG_Q: NOT_ELIGIBLE_REASON,
            IN_LOG_Q: IN_LOG_REASON,
            TURN_IN_Q: TURN_IN_REASON,
        }
        ledger = {
            ("Mirra", qid): questers.LEDGER_BROKEN
            for qid in (SPAWNED_Q, OTHER_Q, NO_SPAWN_Q, ELIG_Q, IN_LOG_Q, TURN_IN_Q)
        }
        known = questers.known_broken("Mirra", held, ledger)
        self.assertIsNone(questers.plan(cat, m, questers.Clock(), 0.0, known).move)

        for qid in questers.lifted_giver_reach(cat, "Mirra", reasons):
            held.pop(qid, None)
            ledger[("Mirra", qid)] = questers.LEDGER_STALLED

        known = questers.known_broken("Mirra", held, ledger)
        p = questers.plan(cat, m, questers.Clock(), 0.0, known)
        self.assertIsNotNone(p.move)
        self.assertEqual((p.move.kind, p.move.quest), (classquest.TAKE, SPAWNED_Q))
        self.assertEqual(p.move.spot.guid, SPAWNED_GIVER_GUID)
        self.assertIn(NO_SPAWN_Q, known)
        self.assertIn(ELIG_Q, known)

    def test_bridge_calls_lifted_giver_reach_in_quester_pass(self):
        src = pathlib.Path(__file__).resolve().parent.parent / "bridge.py"
        tree = ast.parse(src.read_text(encoding="utf-8"))
        calls = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "lifted_giver_reach"
        ]
        self.assertGreaterEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
