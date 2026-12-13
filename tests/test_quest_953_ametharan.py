"""The Fall of Ameth'Aran (quest 953, Darkshore, level 12) against the world
rows ticket #4011 records: the required creatures 17188 (The Lay of
Ameth'Aran) and 17189 (The Fall of Ameth'Aran), one spawn each on the
quest's map.

The fixture transcribes those rows; it does not read the world database (the
unit suite is stdlib-only and carries no realm). What the tests pin is the
quester classification on exactly those rows: no required item or kill is
unsourced, a fresh quester can take the quest, and each kill is met by its
own creature's spawn row - with either spawn row gone, the kills are unmet.
Whether the live realm really holds a completed run is what the liveproof
probe (liveproof/probes/wow-overseer/4011.sql) settles from the ledger.
"""

import unittest

import classquest
import questers
from test_questers import ended, giver, mirra, quest, spawn

DARKSHORE = 148
FALL_OF_AMETHARAN = 953
CREATURE_LAY = 17188
CREATURE_FALL = 17189
GIVER = 9002

# Ticket #4011's world rows, as the catalogue must read them: 17188 x1 and
# 17189 x1. The expected value below is derived from the ticket, not from
# the code under test.
TICKET_KILLS = ((CREATURE_LAY, 1), (CREATURE_FALL, 1))


def ametharan_world(spawn_entries=(CREATURE_LAY, CREATURE_FALL)):
    rows = [
        spawn(9981, CREATURE_LAY, 250.0, 0.0, level=12, name="Ghost"),
        spawn(9982, CREATURE_FALL, 280.0, 0.0, level=12, name="Ghost"),
    ]
    row = quest(
        FALL_OF_AMETHARAN,
        DARKSHORE,
        12,
        min_level=9,
        title="The Fall of Ameth'Aran",
    )
    row.update(
        npc1=CREATURE_LAY,
        npc_count1=1,
        npc2=CREATURE_FALL,
        npc_count2=1,
    )
    giver_rows = [
        giver(FALL_OF_AMETHARAN, "start", 9901, GIVER, 0, 0),
        giver(FALL_OF_AMETHARAN, "end", 9901, GIVER, 0, 0),
    ]
    return questers.catalogue(
        [row],
        giver_rows,
        [s for s in rows if s["entry"] in spawn_entries],
        [],
        [{"quest": FALL_OF_AMETHARAN, "kind": "creature", "entry": GIVER}],
        [ended(FALL_OF_AMETHARAN, GIVER)],
    )


def holder(**kw):
    base = dict(
        level=12,
        zone_id=DARKSHORE,
        quest_log={FALL_OF_AMETHARAN: questers.STATUS_INCOMPLETE},
        quest_progress={FALL_OF_AMETHARAN: 0},
        quest_item_objectives={FALL_OF_AMETHARAN: {}},
    )
    base.update(kw)
    return mirra(**base)


class AmetharanHasSpawnedCreatures(unittest.TestCase):
    def test_the_fixture_is_the_rows_the_ticket_records(self):
        quest = ametharan_world().quest(FALL_OF_AMETHARAN)
        self.assertEqual(quest.kills, TICKET_KILLS)
        self.assertEqual({s.entry for s in quest.fields}, {CREATURE_LAY, CREATURE_FALL})

    def test_no_required_creature_is_unsourced(self):
        cat = ametharan_world()
        self.assertEqual(classquest.unsourced_items(cat.quest(FALL_OF_AMETHARAN)), ())

    def test_a_fresh_quester_can_take_it(self):
        cat = ametharan_world()
        fresh = holder(quest_log={}, quest_progress={}, quest_item_objectives={})
        self.assertTrue(questers.open_to(cat, fresh, FALL_OF_AMETHARAN))

    def test_kills_are_met_by_spawns(self):
        cat = ametharan_world()
        self.assertFalse(classquest._unmet(cat.quest(FALL_OF_AMETHARAN)))

    def test_each_kill_needs_its_own_spawn_row(self):
        # Negative control for the test above: with either creature's spawn
        # row gone the kills are unmet, so a sourcing check that reads the
        # wrong rows cannot pass both tests.
        for kept in (CREATURE_LAY, CREATURE_FALL):
            cat = ametharan_world(spawn_entries=(kept,))
            self.assertTrue(classquest._unmet(cat.quest(FALL_OF_AMETHARAN)))


if __name__ == "__main__":
    unittest.main()
