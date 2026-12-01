"""Quest 455 can be finished, and its stored ledger reason is explained.

This is the answer to #3221's criteria, so the change is test-only. A
quester can finish the quest: both creature objectives route to hunts and
the reward moves the ledger row to completed with no reason. The ledger
reason is explained: it is the stall clock's reason, which the quester pass
and the ticket body already read as one attempt, not a broken quest.

The ticket's world rows show nothing that stops a quester: Dragonmaw Scout
(2103) x8 and Dragonmaw Grunt (2102) x6 each have 17 spawns on the quest's
map. The quester hunts the scouts, then the grunts, and hands the quest in.
The stored reason on both rows is the stall clock's STALLED reason (two
hours with no objective movement), which records one quester's attempt. The
quester pass reads such a row as LEDGER_STALLED, not as the quest being
broken, and the ticket body for these rows says so (STALL_SUMMARY and
STALL_REASON_NOTE). No code changes: nothing in these rows names a blocker.

The fixture uses the row shapes read by questers.QUESTS_SQL,
classquest.SPAWNS_SQL, questers.MEMBERS_SQL, questers.LOG_SQL, and
questledger's ledger and rewarded queries. Objective ids, counts, and spawn
totals match the ticket's supplied world rows; spawn coordinates and levels
are fixture values only.
"""

import datetime
import types
import unittest

import classhunt
import classquest
import questers
import questledger
import questtickets
from tests.test_questers import giver, quest, spawn

ALGAZ_GAUNTLET = 455


def character_row():
    """One row in the shape returned by questers.MEMBERS_SQL."""
    return {
        "guid": 1,
        "name": "QuestTester",
        "class_id": 5,
        "race": 1,
        "level": 21,
        "online": 1,
        "map_id": 0,
        "saved_zone": 11,
        "pos_x": 10.0,
        "pos_y": 0.0,
        "zone_id": 11,
        "health": 100,
        "has_corpse": 0,
    }


def quest_log_row(status, scouts, grunts):
    """One row in the shape returned by questers.LOG_SQL."""
    return {
        "guid": 1,
        "quest": 455,
        "status": status,
        "progress": scouts + grunts,
        "npc1": 2103,
        "mobcount1": scouts,
        "npc2": 2102,
        "mobcount2": grunts,
    }


def algaz_world():
    """The quester catalogue for quest 455 from the ticket's world rows."""
    row = quest(
        455,
        11,
        21,
        min_level=19,
        kill=2103,
        count=8,
        title="The Algaz Gauntlet",
    )
    row.update(npc2=2102, npc_count2=6)
    givers = [
        giver(455, "start", 4550, 2100, 0, 0, name="Quest giver"),
        giver(455, "end", 4550, 2100, 0, 0, name="Quest giver"),
    ]
    starts = [{"quest": 455, "kind": "creature", "entry": 2100}]
    ends = [{"quest": 455, "kind": "creature", "entry": 2100}]
    spawns = [spawn(10000 + i, 2103, 10 + i, 0, level=0) for i in range(17)] + [
        spawn(20000 + i, 2102, 100 + i, 0, level=0) for i in range(17)
    ]
    return questers.catalogue([row], givers, spawns, [], starts, ends)


class AlgazGauntlet(unittest.TestCase):
    def test_both_objectives_route_to_hunts_and_reward_clears_the_stall(self):
        catalogue = algaz_world()
        character = character_row()
        clock = questers.Clock()

        (member,) = questers.members_from_rows(
            [character], [quest_log_row(questers.STATUS_INCOMPLETE, 0, 0)], []
        )
        scout = questers.plan(catalogue, member, clock, 0.0)
        self.assertEqual(
            (scout.move.kind, scout.move.quest, scout.move.spot.entry),
            (classquest.HUNT, 455, 2103),
        )
        scout_step = questers.step_for(member, scout.move, 0, catalogue.quest(455))
        self.assertEqual(
            scout_step.rows[0].command,
            "hunt-spawn creature:2103 count:8 max:%d" % classhunt.MAX_SECONDS,
        )

        (member,) = questers.members_from_rows(
            [character], [quest_log_row(questers.STATUS_INCOMPLETE, 8, 0)], []
        )
        grunt = questers.plan(catalogue, member, clock, 600.0)
        self.assertEqual(
            (grunt.move.kind, grunt.move.quest, grunt.move.spot.entry),
            (classquest.HUNT, 455, 2102),
        )
        grunt_step = questers.step_for(member, grunt.move, 0, catalogue.quest(455))
        self.assertEqual(
            grunt_step.rows[0].command,
            "hunt-spawn creature:2102 count:6 max:%d" % classhunt.MAX_SECONDS,
        )

        (complete,) = questers.members_from_rows(
            [character], [quest_log_row(questers.STATUS_COMPLETE, 8, 6)], []
        )
        hand_in = questers.plan(catalogue, complete, clock, 1200.0)
        self.assertEqual(
            (hand_in.move.kind, hand_in.move.quest), (classquest.TURN_IN, 455)
        )

        old_ledger = {
            "quest": 455,
            "guid": 1,
            "character_name": "QuestTester",
            "state": questledger.BROKEN,
            "first_taken": datetime.datetime(2026, 1, 1),
            "finished": datetime.datetime(2026, 1, 1),
            "reason": questers.STALLED,
        }
        [updated] = questledger.changes(
            {1: "QuestTester"},
            [old_ledger],
            [],
            [{"guid": 1, "quest": 455}],
            datetime.datetime(2026, 1, 2),
        )
        self.assertEqual(updated.state, questledger.COMPLETED)
        self.assertEqual(updated.reason, "")

    def test_two_idle_hours_give_the_sourced_stall_read_as_one_attempt(self):
        # Both creatures have spawns, so two hours of stillness is the plain
        # STALLED reason, and the ledger row BROKEN_SQL writes for it does not
        # hold the quest broken once the memo lets it go.
        catalogue = algaz_world()
        reason = questers._broken_reason(
            catalogue.quest(ALGAZ_GAUNTLET),
            catalogue.facts[ALGAZ_GAUNTLET],
            questers.STATUS_INCOMPLETE,
            questers.STALL_SECONDS,
            frozenset(),
            {},
        )
        self.assertEqual(reason, questers.STALLED)
        state = questers.ledger_state(questers.LEDGER_BROKEN, reason)
        self.assertEqual(state, questers.LEDGER_STALLED)
        ledger = {("Kellan", ALGAZ_GAUNTLET): state}
        self.assertNotIn(ALGAZ_GAUNTLET, questers.known_broken("Kellan", {}, ledger))

    def test_the_ticket_explains_the_stored_stall_reason(self):
        # The ticket's stored reason is the quester pass's STALLED reason, and
        # the body filed for these rows says the stall is one attempt.
        self.assertEqual(questtickets.STALL_REASON, questers.STALLED)
        info = types.SimpleNamespace(
            title="The Algaz Gauntlet",
            zone_name="Wetlands",
            level=21,
            min_level=19,
            follows=0,
            items=(),
            objectives=(
                {
                    "entry": 2103,
                    "count": 8,
                    "name": "Dragonmaw Scout",
                    "map_count": 17,
                    "total_count": 17,
                },
                {
                    "entry": 2102,
                    "count": 6,
                    "name": "Dragonmaw Grunt",
                    "map_count": 17,
                    "total_count": 17,
                },
            ),
        )
        rows = [
            {
                "quest": ALGAZ_GAUNTLET,
                "guid": g,
                "character_name": n,
                "reason": questers.STALLED,
            }
            for g, n in ((1, "Kellan"), (2, "Pindle"))
        ]
        text = questtickets.body(ALGAZ_GAUNTLET, info, rows, [], "")
        self.assertIn(questtickets.STALL_SUMMARY, text)
        self.assertIn(questtickets.STALL_REASON_NOTE, text)
        self.assertIn("2103 x8 (Dragonmaw Scout): 17 spawn(s)", text)
        self.assertIn("2102 x6 (Dragonmaw Grunt): 17 spawn(s)", text)


if __name__ == "__main__":
    unittest.main()
