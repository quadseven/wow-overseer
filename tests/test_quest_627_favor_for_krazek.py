"""Quest 627 Favor for Krazek: why its questers stalled, from the world rows.

The ticket's world rows: QuestLevel 37, MinLevel 32, Stranglethorn Vale,
previous quest 210, and one required item, Lesser Bloodstone Ore (4278) x4,
whose only source is gameobject loot entry 2653. No creature drops it and no
vendor sells it. The ledger rows hold questers.STALLED_UNSOURCED.

The quester pass opens a spawned gameobject for an item only one holds
(questers.chest_spots), so with the gameobject spawned a quester takes the
quest, opens it until the count of four is met and hands it in; a stall on it
reads STALLED. The pass writes STALLED_UNSOURCED only when the object read held
no spawn of entry 2653. The ticket says so beside the stored reason, from the
world rows alone. The giver entry, spawn guids and positions are fixture-only:
the ticket lists no giver or spawn rows.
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

KRAZEK, PREVIOUS = 627, 210
STRANGLETHORN = 33
ORE, NODE, WANTED = 4278, 2653, 4
GIVER = 9627


def node_spawn(guid):
    return {
        "guid": guid,
        "entry": NODE,
        "map_id": 0,
        "x": 100.0 + guid,
        "y": 0.0,
        "name": "Lesser Bloodstone Deposit",
        "rank": 0,
        "level": 0,
        "z": 0.0,
    }


def world(spawned=True):
    favor = quest(
        KRAZEK, STRANGLETHORN, 37, min_level=32, prev=PREVIOUS, title="Favor for Krazek"
    )
    favor["npc_count1"] = 0
    favor["item1"], favor["item_count1"] = ORE, WANTED
    before = quest(PREVIOUS, STRANGLETHORN, 37, min_level=32, title="Before")
    givers = [
        giver(q, role, 9000 + q, GIVER, 0.0, 0.0)
        for q in (KRAZEK, PREVIOUS)
        for role in ("start", "end")
    ]
    named = [ended(q, GIVER) for q in (KRAZEK, PREVIOUS)]
    return questers.catalogue(
        [before, favor],
        givers,
        [],
        [],
        named,
        named,
        chest_rows=[{"item": ORE, "entry": NODE}],
        object_rows=[node_spawn(g) for g in (1, 2)] if spawned else [],
    )


def quester(have=0, **kw):
    base = dict(
        name="Pindle",
        level=37,
        race=ORC,
        class_id=PRIEST,
        zone_id=STRANGLETHORN,
        quests_done=frozenset({PREVIOUS}),
        quest_log={KRAZEK: questers.STATUS_INCOMPLETE},
        quest_progress={KRAZEK: have},
        quest_item_objectives={KRAZEK: {ORE: have}},
    )
    base.update(kw)
    return mirra(**base)


class AQuesterOpensTheNode(unittest.TestCase):
    def test_the_item_is_one_gameobject_use(self):
        uses = world().quest(KRAZEK).uses
        self.assertEqual(
            {(u.verb, u.item, u.targets) for u in uses},
            {(classquest.USE_OBJECT, ORE, (NODE,))},
        )

    def test_a_quester_takes_it_uses_the_node_until_four_and_hands_in(self):
        cat = world()
        fresh = quester(quest_log={}, quest_progress={}, quest_item_objectives={})
        take = questers.plan(cat, fresh, questers.Clock(), 0.0)
        self.assertEqual((take.move.kind, take.move.quest), (classquest.TAKE, KRAZEK))
        for have in range(WANTED):
            member = quester(have=have)
            use = questers.plan(cat, member, questers.Clock(), 0.0)
            self.assertEqual((use.move.kind, use.move.quest), (classquest.USE, KRAZEK))
            step = questers.step_for(member, use.move, 0, cat.quest(KRAZEK))
            self.assertEqual(step.rows[0].command, "use-gameobject %d" % NODE)
        done = quester(have=WANTED, quest_log={KRAZEK: questers.STATUS_COMPLETE})
        hand_in = questers.plan(cat, done, questers.Clock(), 0.0)
        self.assertEqual(
            (hand_in.move.kind, hand_in.move.quest), (classquest.TURN_IN, KRAZEK)
        )


def stall(cat):
    member, clock = quester(), questers.Clock()
    found = []
    for minute in range(0, 135, 5):
        p = questers.plan(cat, member, clock, minute * 60.0, last_quest=KRAZEK)
        found += [b.reason for b in p.broken if b.quest == KRAZEK]
    return found


class WhenTheStoredReasonIsWritten(unittest.TestCase):
    def test_a_stall_with_a_spawned_node_claims_no_missing_source(self):
        self.assertEqual(stall(world())[:1], [questers.STALLED])

    def test_with_no_node_spawn_read_the_stall_is_unsourced(self):
        self.assertEqual(stall(world(spawned=False))[:1], [questers.STALLED_UNSOURCED])


def ticket_info():
    """questcatalogue's info for quest 627 from the ticket's world rows."""
    qc.forget()
    row = {
        "quest": KRAZEK,
        "title": "Favor for Krazek",
        "level": 37,
        "min_level": 32,
        "sort": STRANGLETHORN,
        "races": 0,
        "classes": 0,
        "follows": PREVIOUS,
        "item1": ORE,
        "item_count1": WANTED,
    }
    answers = {
        qc.QUESTS_SQL: [row],
        qc.GIVERS_SQL: [
            {"quest": KRAZEK, "role": "start", "map_id": 0},
            {"quest": KRAZEK, "role": "end", "map_id": 0},
        ],
        qc.ITEM_NAMES_SQL.format(ids=str(ORE)): [
            {"entry": ORE, "name": "Lesser Bloodstone Ore"}
        ],
        qw.OBJECT_LOOT_SQL.format(ids=str(ORE)): [{"item": ORE, "entry": NODE}],
    }

    def read(sql):
        for query, rows in answers.items():
            if sql == query or sql.startswith(query.split("{ids}")[0]):
                return rows
        return []

    return qc.load(read)[0]


class TheTicketExplainsTheStoredReason(unittest.TestCase):
    def test_the_world_rows_and_note_for_the_stored_reason(self):
        rows = [
            {
                "quest": KRAZEK,
                "guid": 7,
                "character_name": "Pindle",
                "reason": questers.STALLED_UNSOURCED,
            }
        ]
        text = qt.body(KRAZEK, ticket_info(), rows, [], "")
        self.assertIn("gameobject loot entries %d" % NODE, text)
        self.assertIn(qt.CHESTED_UNSOURCED_NOTE, text)


if __name__ == "__main__":
    unittest.main()
