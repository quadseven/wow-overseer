"""Quest 629 The Vile Reef: why its questers stalled, from the world rows.

The ticket's world rows: QuestLevel 37, MinLevel 30, Stranglethorn Vale, and
one required item (4094, Tablet Shard) whose only source is gameobject loot
entries 58 and 179426. No creature drops it and no vendor sells it. Its two
ledger rows hold questers.STALLED_UNSOURCED.

The quester pass opens a spawned chest for an item only a chest holds
(questers.chest_spots), so with a chest spawned a quester takes the quest,
opens the chest and hands it in, and a stall on it reads STALLED, not
STALLED_UNSOURCED. The pass writes STALLED_UNSOURCED for this quest only when
the chest read it made held no spawn of either chest. The ticket generator's
chest note applies from the world rows alone.
"""

import pathlib
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from _stub_modules import PYMYSQL, stub_modules  # noqa: E402

with stub_modules(pymysql=PYMYSQL):
    import classquest
    import questcatalogue as qc
    import questworld as qw
    import questers
    import questtickets as qt

from test_questers import ORC, PRIEST, ended, giver, mirra, quest  # noqa: E402

THE_VILE_REEF = 629
STRANGLETHORN_VALE = 33
TABLET_SHARD = 4094
CHEST_ENTRIES = (58, 179426)
# Fixture-only: the ticket names no giver or spawn rows.
REEF_GIVER = 9629


def chest_spawn(entry):
    return {
        "guid": entry * 10,
        "entry": entry,
        "map_id": 0,
        "x": 100.0 + (entry % 100),
        "y": 0.0,
        "name": "Tablet chest %d" % entry,
        "rank": 0,
        "level": 0,
        "z": 0.0,
    }


def reef_world(spawned=True):
    reef = quest(
        THE_VILE_REEF,
        STRANGLETHORN_VALE,
        37,
        min_level=30,
        title="The Vile Reef",
    )
    reef["npc_count1"] = 0
    reef["item1"] = TABLET_SHARD
    reef["item_count1"] = 1
    givers = [
        giver(THE_VILE_REEF, role, 9000 + THE_VILE_REEF, REEF_GIVER, 0.0, 0.0)
        for role in ("start", "end")
    ]
    named = [ended(THE_VILE_REEF, REEF_GIVER)]
    return questers.catalogue(
        [reef],
        givers,
        [],
        [],
        named,
        named,
        chest_rows=[{"item": TABLET_SHARD, "entry": e} for e in CHEST_ENTRIES],
        object_rows=[chest_spawn(CHEST_ENTRIES[0])] if spawned else [],
    )


def quester(**overrides):
    base = dict(
        name="Zinja",
        level=37,
        race=ORC,
        class_id=PRIEST,
        zone_id=STRANGLETHORN_VALE,
        quest_log={THE_VILE_REEF: questers.STATUS_INCOMPLETE},
        quest_progress={THE_VILE_REEF: 0},
        quest_item_objectives={THE_VILE_REEF: {TABLET_SHARD: 0}},
    )
    base.update(overrides)
    return mirra(**base)


def stall(cat):
    member, clock = quester(), questers.Clock()
    found = []
    for minute in range(0, 135, 5):
        p = questers.plan(cat, member, clock, minute * 60.0, last_quest=THE_VILE_REEF)
        found += [b.reason for b in p.broken if b.quest == THE_VILE_REEF]
    return found


class WhenTheChestIsSpawned(unittest.TestCase):
    def test_the_quester_takes_opens_the_chest_and_hands_it_in(self):
        cat = reef_world()
        fresh = quester(quest_log={}, quest_progress={}, quest_item_objectives={})
        self.assertTrue(questers.open_to(cat, fresh, THE_VILE_REEF))

        taking = questers.plan(cat, fresh, questers.Clock(), 0.0)
        self.assertEqual(
            (taking.move.kind, taking.move.quest),
            (classquest.TAKE, THE_VILE_REEF),
        )

        member = quester()
        opening = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertEqual(
            (opening.move.kind, opening.move.quest),
            (classquest.USE, THE_VILE_REEF),
        )
        step = questers.step_for(member, opening.move, 0, cat.quest(THE_VILE_REEF))
        self.assertEqual(step.rows[0].command, "use-gameobject %d" % CHEST_ENTRIES[0])

        done = quester(
            quest_log={THE_VILE_REEF: questers.STATUS_COMPLETE},
            quest_progress={THE_VILE_REEF: 1},
            quest_item_objectives={THE_VILE_REEF: {TABLET_SHARD: 1}},
        )
        hand_in = questers.plan(cat, done, questers.Clock(), 0.0)
        self.assertEqual(
            (hand_in.move.kind, hand_in.move.quest),
            (classquest.TURN_IN, THE_VILE_REEF),
        )

    def test_a_stall_with_spawned_chest_claims_no_missing_source(self):
        self.assertEqual(stall(reef_world())[:1], [questers.STALLED])


class WhenNoChestSpawnIsRead(unittest.TestCase):
    def test_with_no_chest_spawn_read_the_stall_is_unsourced(self):
        self.assertEqual(
            stall(reef_world(spawned=False))[:1], [questers.STALLED_UNSOURCED]
        )

    def test_with_no_chest_spawn_read_no_quester_takes_it(self):
        cat = reef_world(spawned=False)
        fresh = quester(quest_log={}, quest_progress={}, quest_item_objectives={})
        self.assertFalse(questers.open_to(cat, fresh, THE_VILE_REEF))


def ticket_info():
    """questcatalogue's info for quest 629 from the ticket's world rows."""
    qc.forget()
    row = {
        "quest": THE_VILE_REEF,
        "title": "The Vile Reef",
        "level": 37,
        "min_level": 30,
        "sort": STRANGLETHORN_VALE,
        "races": 0,
        "classes": 0,
        "follows": 0,
    }
    row["item1"] = TABLET_SHARD
    row["item_count1"] = 1
    answers = {
        qc.QUESTS_SQL: [row],
        qc.GIVERS_SQL: [
            {"quest": THE_VILE_REEF, "role": "start", "map_id": 0},
            {"quest": THE_VILE_REEF, "role": "end", "map_id": 0},
        ],
        qc.ITEM_NAMES_SQL.format(ids=str(TABLET_SHARD)): [
            {"entry": TABLET_SHARD, "name": "Tablet Shard"}
        ],
        qw.OBJECT_LOOT_SQL.format(ids=str(TABLET_SHARD)): [
            {"item": TABLET_SHARD, "entry": e} for e in CHEST_ENTRIES
        ],
    }

    def read(sql):
        for query, rows in answers.items():
            if sql == query or sql.startswith(query.split("{ids}")[0]):
                return rows
        return []

    return qc.load(read)[0]


class TheTicketExplainsTheStoredReason(unittest.TestCase):
    def test_the_world_rows_name_both_chests_and_the_chest_note(self):
        ledger = [
            {
                "quest": THE_VILE_REEF,
                "guid": 7,
                "character_name": "Zinja",
                "reason": questers.STALLED_UNSOURCED,
            }
        ]
        text = qt.body(THE_VILE_REEF, ticket_info(), ledger, [], "")
        self.assertIn("gameobject loot entries 58, 179426", text)
        self.assertIn(qt.CHESTED_UNSOURCED_NOTE, text)


if __name__ == "__main__":
    unittest.main()
