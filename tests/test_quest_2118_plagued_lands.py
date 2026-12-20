"""Plagued Lands (quest 2118, Darkshore, level 14) against the world rows
ticket #4396 records: the required creature 11836 (Captured Rabid Thistle
Bear) has 0 spawns on the quest's map, 0 total.

# spark-nemotron-2: re-trigger grug review for #4412
The fixture transcribes those rows; it does not read the world database (the
unit suite is stdlib-only and carries no realm). What the tests pin is the
quester classification on exactly those rows: the kill is unsourced, a fresh
quester cannot take the quest, and _unmet is True. Whether the live realm
really holds a completed run is what the liveproof probe
(liveproof/probes/wow-overseer/4396.sql) settles from the ledger.
"""

import unittest

import classquest
import questers
from test_questers import giver, mirra, quest, spawn

DARKSHORE = 148
PLAGUED_LANDS = 2118
CREATURE = 11836
GIVER = 9002

# Ticket #4396's world rows, as the catalogue must read them: 11836 x1, no
# spawn rows. The expected value below is derived from the ticket, not from
# the code under test.
TICKET_KILLS = ((CREATURE, 1),)


def plagued_lands_world(spawn_entries=()):
    rows = [
        spawn(9981, entry, 250.0, 0.0, level=14, name="Captured Rabid Thistle Bear")
        for entry in spawn_entries
    ]
    row = quest(
        PLAGUED_LANDS,
        DARKSHORE,
        14,
        min_level=10,
        title="Plagued Lands",
    )
    row.update(
        npc1=CREATURE,
        npc_count1=1,
    )
    giver_rows = [
        giver(PLAGUED_LANDS, "start", 9901, GIVER, 0, 0),
        giver(PLAGUED_LANDS, "end", 9901, GIVER, 0, 0),
    ]
    return questers.catalogue(
        [row],
        giver_rows,
        rows,
        [],
        [{"quest": PLAGUED_LANDS, "kind": "creature", "entry": GIVER}],
        [{"quest": PLAGUED_LANDS, "kind": "creature", "entry": GIVER}],
    )


def holder(**kw):
    base = dict(
        level=14,
        zone_id=DARKSHORE,
        quest_log={PLAGUED_LANDS: questers.STATUS_INCOMPLETE},
        quest_progress={PLAGUED_LANDS: 0},
        quest_item_objectives={PLAGUED_LANDS: {}},
    )
    base.update(kw)
    return mirra(**base)


class PlaguedLandsHasNoSpawns(unittest.TestCase):
    def test_the_fixture_is_the_rows_the_ticket_records(self):
        q = plagued_lands_world().quest(PLAGUED_LANDS)
        self.assertEqual(q.kills, TICKET_KILLS)
        self.assertEqual({s.entry for s in q.fields}, set())

    def test_the_required_creature_is_unsourced(self):
        cat = plagued_lands_world()
        self.assertTrue(classquest._unmet(cat.quest(PLAGUED_LANDS)))

    def test_a_fresh_quester_cannot_take_it(self):
        cat = plagued_lands_world()
        fresh = holder(quest_log={}, quest_progress={}, quest_item_objectives={})
        self.assertFalse(questers.open_to(cat, fresh, PLAGUED_LANDS))

    def test_adding_a_spawn_makes_it_met(self):
        # Control: with the creature's spawn row present, the kill is met.
        cat = plagued_lands_world(spawn_entries=(CREATURE,))
        self.assertFalse(classquest._unmet(cat.quest(PLAGUED_LANDS)))


if __name__ == "__main__":
    unittest.main()
