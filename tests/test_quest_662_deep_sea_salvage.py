"""Quest 662 Deep Sea Salvage: why its questers stalled, from the world rows.

The ticket's world rows: QuestLevel 40, MinLevel 35, Arathi Highlands,
previous quest 663, and four required items, one each, whose only source is
gameobject loot: 4487 (entry 2707), 4489 (2709), 4488 (2708) and 4490 (2710).
No creature drops them and no vendor sells them. Its two ledger rows hold
questers.STALLED_UNSOURCED, written by bridge._record_quest_broken.

The quester pass opens a spawned chest for an item only a chest holds
(questers.chest_spots), so with the chests spawned a quester takes the quest,
opens the four chests and hands it in, and a stall on it says STALLED, not
STALLED_UNSOURCED. The pass writes STALLED_UNSOURCED for this quest only when
the chest read it made held no spawn of any of the four chests. The ticket now
says so beside the stored reason, from the world rows alone.

The chest rows use classquest.CHEST_SQL's shape and the spawn rows
classquest.OBJECT_SPAWNS_SQL's; the ticket's rows use questcatalogue's read
shapes. The giver entry, every spawn guid and every position are fixture-only:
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
    import questledger
    import questers
    import questtickets as qt

from test_questers import ORC, PRIEST, ended, giver, mirra, quest  # noqa: E402

DEEP_SEA_SALVAGE, LAND_HO = 662, 663
ARATHI = 45
# Required item -> the gameobject loot entry the world rows name for it.
CHESTS = {4487: 2707, 4489: 2709, 4488: 2708, 4490: 2710}
# Fixture-only: the ticket names no giver or spawn rows.
SALVAGE_GIVER = 9662


def chest_spawn(entry):
    return {
        "guid": entry * 10,
        "entry": entry,
        "map_id": 0,
        "x": 100.0 + (entry - 2700) * 10.0,
        "y": 0.0,
        "name": "Salvage chest %d" % entry,
        "rank": 0,
        "level": 0,
        "z": 0.0,
    }


def salvage_world(spawned=True):
    salvage = quest(
        DEEP_SEA_SALVAGE,
        ARATHI,
        40,
        min_level=35,
        prev=LAND_HO,
        title="Deep Sea Salvage",
    )
    salvage["npc_count1"] = 0
    for i, item in enumerate(CHESTS, 1):
        salvage["item%d" % i] = item
        salvage["item_count%d" % i] = 1
    land_ho = quest(LAND_HO, ARATHI, 40, min_level=35, title="Land Ho!")
    givers = [
        giver(q, role, 9000 + q, SALVAGE_GIVER, 0.0, 0.0)
        for q in (DEEP_SEA_SALVAGE, LAND_HO)
        for role in ("start", "end")
    ]
    named = [ended(q, SALVAGE_GIVER) for q in (DEEP_SEA_SALVAGE, LAND_HO)]
    return questers.catalogue(
        [land_ho, salvage],
        givers,
        [],
        [],
        named,
        named,
        chest_rows=[{"item": i, "entry": e} for i, e in CHESTS.items()],
        object_rows=[chest_spawn(e) for e in CHESTS.values()] if spawned else [],
    )


def quester(have=(), **kw):
    base = dict(
        name="Kellan",
        level=40,
        race=ORC,
        class_id=PRIEST,
        zone_id=ARATHI,
        quests_done=frozenset({LAND_HO}),
        quest_log={DEEP_SEA_SALVAGE: questers.STATUS_INCOMPLETE},
        quest_progress={DEEP_SEA_SALVAGE: len(have)},
        quest_item_objectives={
            DEEP_SEA_SALVAGE: {item: int(item in have) for item in CHESTS}
        },
    )
    base.update(kw)
    return mirra(**base)


class AQuesterOpensTheFourChests(unittest.TestCase):
    def test_each_required_item_is_a_chest_use(self):
        uses = salvage_world().quest(DEEP_SEA_SALVAGE).uses
        self.assertEqual(
            {(u.verb, u.item, u.targets) for u in uses},
            {(classquest.USE_OBJECT, i, (e,)) for i, e in CHESTS.items()},
        )

    def test_a_quester_takes_opens_each_chest_and_hands_it_in(self):
        cat = salvage_world()
        fresh = quester(quest_log={}, quest_progress={}, quest_item_objectives={})
        take = questers.plan(cat, fresh, questers.Clock(), 0.0)
        self.assertEqual(
            (take.move.kind, take.move.quest), (classquest.TAKE, DEEP_SEA_SALVAGE)
        )

        have, opened = set(), []
        for _ in CHESTS:
            member = quester(have=frozenset(have))
            use = questers.plan(cat, member, questers.Clock(), 0.0)
            self.assertEqual(
                (use.move.kind, use.move.quest), (classquest.USE, DEEP_SEA_SALVAGE)
            )
            step = questers.step_for(member, use.move, 0, cat.quest(DEEP_SEA_SALVAGE))
            entry = use.move.spot.entry
            self.assertEqual(step.rows[0].command, "use-gameobject %d" % entry)
            opened.append(entry)
            have |= {i for i, e in CHESTS.items() if e == entry}
        self.assertEqual(sorted(opened), sorted(CHESTS.values()))

        done = quester(
            have=frozenset(CHESTS),
            quest_log={DEEP_SEA_SALVAGE: questers.STATUS_COMPLETE},
        )
        hand_in = questers.plan(cat, done, questers.Clock(), 0.0)
        self.assertEqual(
            (hand_in.move.kind, hand_in.move.quest),
            (classquest.TURN_IN, DEEP_SEA_SALVAGE),
        )


def stall(cat):
    member, clock = quester(), questers.Clock()
    found = []
    for minute in range(0, 135, 5):
        p = questers.plan(
            cat, member, clock, minute * 60.0, last_quest=DEEP_SEA_SALVAGE
        )
        found += [b.reason for b in p.broken if b.quest == DEEP_SEA_SALVAGE]
    return found


class WhenTheStoredReasonIsWritten(unittest.TestCase):
    def test_a_stall_with_spawned_chests_claims_no_missing_source(self):
        self.assertEqual(stall(salvage_world())[:1], [questers.STALLED])

    def test_with_no_chest_spawn_read_the_stall_is_unsourced(self):
        self.assertEqual(
            stall(salvage_world(spawned=False))[:1], [questers.STALLED_UNSOURCED]
        )

    def test_with_no_chest_spawn_read_no_quester_takes_it(self):
        cat = salvage_world(spawned=False)
        fresh = quester(quest_log={}, quest_progress={}, quest_item_objectives={})
        self.assertFalse(questers.open_to(cat, fresh, DEEP_SEA_SALVAGE))


def ticket_info():
    """questcatalogue's info for quest 662 from the ticket's world rows."""
    qc.forget()
    items = ", ".join(str(i) for i in sorted(CHESTS))
    row = {
        "quest": DEEP_SEA_SALVAGE,
        "title": "Deep Sea Salvage",
        "level": 40,
        "min_level": 35,
        "sort": ARATHI,
        "races": 0,
        "classes": 0,
        "follows": LAND_HO,
    }
    for i, item in enumerate(CHESTS, 1):
        row["item%d" % i] = item
        row["item_count%d" % i] = 1
    answers = {
        qc.QUESTS_SQL: [row],
        qc.GIVERS_SQL: [
            {"quest": DEEP_SEA_SALVAGE, "role": "start", "map_id": 0},
            {"quest": DEEP_SEA_SALVAGE, "role": "end", "map_id": 0},
        ],
        qc.ITEM_NAMES_SQL.format(ids=items): [
            {"entry": 4487, "name": "Maiden's Folly Charts"},
            {"entry": 4488, "name": "Spirit of Silverpine Charts"},
            {"entry": 4489, "name": "Maiden's Folly Log"},
            {"entry": 4490, "name": "Spirit of Silverpine Log"},
        ],
        qw.OBJECT_LOOT_SQL.format(ids=items): [
            {"item": i, "entry": e} for i, e in CHESTS.items()
        ],
    }

    def read(sql):
        for query, rows in answers.items():
            if sql == query or sql.startswith(query.split("{ids}")[0]):
                return rows
        return []

    return qc.load(read)[0]


def ledger_rows(reason):
    return [
        {"quest": DEEP_SEA_SALVAGE, "guid": g, "character_name": n, "reason": reason}
        for g, n in ((7, "Kellan"), (8, "Fizzik"))
    ]


class TheTicketExplainsTheStoredReason(unittest.TestCase):
    def test_the_ticket_reason_is_the_quester_pass_reason(self):
        self.assertEqual(
            questledger.format_reason(questledger.BrokenKind.STALLED_UNSOURCED),
            questers.STALLED_UNSOURCED,
        )

    def test_the_world_rows_name_a_chest_for_every_item(self):
        text = qt.body(
            DEEP_SEA_SALVAGE,
            ticket_info(),
            ledger_rows(questers.STALLED_UNSOURCED),
            [],
            "",
        )
        for entry in CHESTS.values():
            self.assertIn("gameobject loot entries %d" % entry, text)
        self.assertIn(qt.CHESTED_UNSOURCED_NOTE, text)

    def test_a_bare_stall_carries_no_chest_note(self):
        text = qt.body(
            DEEP_SEA_SALVAGE, ticket_info(), ledger_rows(questers.STALLED), [], ""
        )
        self.assertNotIn(qt.CHESTED_UNSOURCED_NOTE, text)

    def test_an_item_with_no_chest_carries_no_chest_note(self):
        info = ticket_info()
        info.items[0]["objects"] = []
        text = qt.body(
            DEEP_SEA_SALVAGE, info, ledger_rows(questers.STALLED_UNSOURCED), [], ""
        )
        self.assertNotIn(qt.CHESTED_UNSOURCED_NOTE, text)


if __name__ == "__main__":
    unittest.main()
