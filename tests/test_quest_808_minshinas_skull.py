"""Quest 808 Minshina's Skull: a gameobject loot item a quester can collect.

The ticket's world rows: QuestLevel 9, MinLevel 4, Durotar, and one required
item 4864 x1 (Minshina's Skull) whose only source the world rows name is
gameobject loot entry 3237. No creature drops it and no vendor sells it.

The quester pass opens a spawned chest for an item only a chest holds
(questers.chest_spots), so with the chest spawned a quester takes the quest,
opens the chest and hands it in. A stall on it with a spawned chest reads
STALLED, not STALLED_UNSOURCED. The pass writes STALLED_UNSOURCED only when
the chest read it made held no spawn of the chest; the ticket generator's
chest note applies from the world rows alone.

The quest, chest and spawn fixtures use the shapes read by questers.QUESTS_SQL,
classquest.CHEST_SQL and classquest.OBJECT_SPAWNS_SQL. The item, chest entry,
quest level and zone come from the ticket. Giver entry, spawn guid and
positions are fixture placeholders, not claims about live spawns.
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
    import questers
    import questtickets as qt

from test_questers import ORC, PRIEST, ended, giver, mirra, quest  # noqa: E402

MINSHINAS_SKULL = 808
DUROTAR = 14
SKULL_ITEM = 4864
CHEST_ENTRY = 3237
# Fixture-only: the ticket names no giver or spawn rows.
SKULL_GIVER = 9808


def chest_spawn(entry):
    return {
        "guid": entry * 10,
        "entry": entry,
        "map_id": 1,
        "x": -822.0,
        "y": -4930.0,
        "name": "Minshina's Skull Pile",
        "rank": 0,
        "level": 0,
        "z": 20.0,
    }


def skull_world(spawned=True):
    row = quest(
        MINSHINAS_SKULL,
        DUROTAR,
        9,
        min_level=4,
        title="Minshina's Skull",
    )
    row["npc_count1"] = 0
    row["item1"] = SKULL_ITEM
    row["item_count1"] = 1
    givers = [
        giver(
            MINSHINAS_SKULL,
            role,
            9000 + MINSHINAS_SKULL,
            SKULL_GIVER,
            0.0,
            0.0,
            map_id=1,
        )
        for role in ("start", "end")
    ]
    named = [ended(MINSHINAS_SKULL, SKULL_GIVER)]
    return questers.catalogue(
        [row],
        givers,
        [],
        [],
        named,
        named,
        chest_rows=[{"item": SKULL_ITEM, "entry": CHEST_ENTRY}],
        object_rows=[chest_spawn(CHEST_ENTRY)] if spawned else [],
    )


def quester(**overrides):
    base = dict(
        name="Mortane",
        level=9,
        race=ORC,
        class_id=PRIEST,
        map_id=1,
        zone_id=DUROTAR,
        x=0.0,
        y=0.0,
        quest_log={MINSHINAS_SKULL: questers.STATUS_INCOMPLETE},
        quest_progress={MINSHINAS_SKULL: 0},
        quest_item_objectives={MINSHINAS_SKULL: {SKULL_ITEM: 0}},
    )
    base.update(overrides)
    return mirra(**base)


def stall(cat):
    member, clock = quester(), questers.Clock()
    found = []
    for minute in range(0, 135, 5):
        p = questers.plan(cat, member, clock, minute * 60.0, last_quest=MINSHINAS_SKULL)
        found += [b.reason for b in p.broken if b.quest == MINSHINAS_SKULL]
    return found


class WhenTheChestIsSpawned(unittest.TestCase):
    def test_the_quester_takes_opens_the_chest_and_hands_it_in(self):
        cat = skull_world()
        fresh = quester(quest_log={}, quest_progress={}, quest_item_objectives={})
        self.assertTrue(questers.open_to(cat, fresh, MINSHINAS_SKULL))

        taking = questers.plan(cat, fresh, questers.Clock(), 0.0)
        self.assertEqual(
            (taking.move.kind, taking.move.quest),
            (classquest.TAKE, MINSHINAS_SKULL),
        )

        member = quester()
        opening = questers.plan(cat, member, questers.Clock(), 0.0)
        self.assertEqual(
            (opening.move.kind, opening.move.quest),
            (classquest.USE, MINSHINAS_SKULL),
        )
        step = questers.step_for(member, opening.move, 0, cat.quest(MINSHINAS_SKULL))
        self.assertEqual(step.rows[0].command, "use-gameobject %d" % CHEST_ENTRY)

        done = quester(
            quest_log={MINSHINAS_SKULL: questers.STATUS_COMPLETE},
            quest_progress={MINSHINAS_SKULL: 1},
            quest_item_objectives={MINSHINAS_SKULL: {SKULL_ITEM: 1}},
        )
        hand_in = questers.plan(cat, done, questers.Clock(), 0.0)
        self.assertEqual(
            (hand_in.move.kind, hand_in.move.quest),
            (classquest.TURN_IN, MINSHINAS_SKULL),
        )

    def test_a_stall_with_spawned_chest_claims_no_missing_source(self):
        self.assertEqual(stall(skull_world())[:1], [questers.STALLED])


class WhenNoChestSpawnIsRead(unittest.TestCase):
    def test_with_no_chest_spawn_read_the_stall_is_unsourced(self):
        self.assertEqual(
            stall(skull_world(spawned=False))[:1], [questers.STALLED_UNSOURCED]
        )

    def test_with_no_chest_spawn_read_no_quester_takes_it(self):
        cat = skull_world(spawned=False)
        fresh = quester(quest_log={}, quest_progress={}, quest_item_objectives={})
        self.assertFalse(questers.open_to(cat, fresh, MINSHINAS_SKULL))


def ticket_info():
    """questcatalogue's info for quest 808 from the ticket's world rows."""
    qc.forget()
    row = {
        "quest": MINSHINAS_SKULL,
        "title": "Minshina's Skull",
        "level": 9,
        "min_level": 4,
        "sort": DUROTAR,
        "races": 0,
        "classes": 0,
        "follows": 0,
    }
    row["item1"] = SKULL_ITEM
    row["item_count1"] = 1
    answers = {
        qc.QUESTS_SQL: [row],
        qc.GIVERS_SQL: [
            {"quest": MINSHINAS_SKULL, "role": "start", "map_id": 1},
            {"quest": MINSHINAS_SKULL, "role": "end", "map_id": 1},
        ],
        qc.ITEM_NAMES_SQL.format(ids=str(SKULL_ITEM)): [
            {"entry": SKULL_ITEM, "name": "Minshina's Skull"}
        ],
        qc.OBJECT_LOOT_SQL.format(ids=str(SKULL_ITEM)): [
            {"item": SKULL_ITEM, "entry": CHEST_ENTRY}
        ],
    }

    def read(sql):
        for query, rows in answers.items():
            if sql == query or sql.startswith(query.split("{ids}")[0]):
                return rows
        return []

    return qc.load(read)[0]


class TheTicketExplainsTheStoredReason(unittest.TestCase):
    def test_the_world_rows_name_the_chest_and_the_chest_note(self):
        ledger = [
            {
                "quest": MINSHINAS_SKULL,
                "guid": 7,
                "character_name": "Mortane",
                "reason": questers.STALLED_UNSOURCED,
            }
        ]
        text = qt.body(MINSHINAS_SKULL, ticket_info(), ledger, [], "")
        self.assertIn("gameobject loot entries %d" % CHEST_ENTRY, text)
        self.assertIn(qt.CHESTED_UNSOURCED_NOTE, text)


if __name__ == "__main__":
    unittest.main()
