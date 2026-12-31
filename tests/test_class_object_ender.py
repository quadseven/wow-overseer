"""A class quest that only an object ends is handed in there (#4431).

Call of Fire (1526) ends at the Brazier of the Dormant Flame, gameobject 61934,
and no creature ends it. The class book read what an object starts and never what
one ends, so two raid shamans held the quest complete on 2026-12-31 under "Call of
Fire has no ender creature in the world data".

The database here is SQLite holding the world tables' own columns, so the read the
bridge makes is run and not only looked at.
"""

import sqlite3
import unittest
from unittest import mock

import classquest
import guildjobs
from test_classquest import who
from test_classquest_gameobject_starters import qrow
from test_guildsocial_bridge import bridge

SHAMAN, ORC = 7, 2
FIRE, FIRE_NEXT = 1526, 1527
SEARING_TOTEM = 3599
KALIMDOR = 1
# acore_world on 2026-12-31: gameobject guid 12353 of entry 61934, and the
# creatures 5900 that gives 1526 and 5907 that ends 1527.
BRAZIER = (12353, 61934, KALIMDOR, -244.0, -4022.0, 187.0)
KRANAL = {
    "guid": 7,
    "entry": 5907,
    "map_id": KALIMDOR,
    "x": 270.0,
    "y": -3000.0,
    "name": "Kranal Fiss",
    "quest": FIRE_NEXT,
    "role": "end",
}
GIVER = dict(KRANAL, guid=8, entry=5900, name="Telf Joolam", quest=FIRE, role="start")


def object_rows(quests):
    """What the class book's object read returns from the world's own tables."""
    sent = {}

    def job_read(_cur, what, sql, _params=()):
        sent[what] = sql
        return (
            [qrow(q, "Call of Fire") for q in quests] if what == "class quests" else []
        )

    with (
        mock.patch.object(bridge, "_job_read", job_read),
        mock.patch.object(bridge, "_class_rows", lambda *_a, **_k: []),
    ):
        bridge._class_book_reads(None)
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("ATTACH ':memory:' AS acore_world")
    db.execute(
        "CREATE TABLE acore_world.gameobject "
        "(guid, id, map, position_x, position_y, position_z)"
    )
    db.execute("CREATE TABLE acore_world.gameobject_template (entry, name)")
    db.execute("CREATE TABLE acore_world.gameobject_queststarter (id, quest)")
    db.execute("CREATE TABLE acore_world.gameobject_questender (id, quest)")
    db.execute("INSERT INTO acore_world.gameobject VALUES (?,?,?,?,?,?)", BRAZIER)
    db.execute(
        "INSERT INTO acore_world.gameobject_template VALUES "
        "(61934, 'Brazier of the Dormant Flame')"
    )
    db.execute("INSERT INTO acore_world.gameobject_queststarter VALUES (61934, 1527)")
    db.execute("INSERT INTO acore_world.gameobject_questender VALUES (61934, 1526)")
    return [dict(r) for r in db.execute(sent["class quest gameobject givers"])]


def book():
    shaman = {"sort": -82, "races": 1 << (ORC - 1), "classes": 1 << (SHAMAN - 1)}
    return classquest.build(
        quest_rows=[
            qrow(FIRE, "Call of Fire", **shaman),
            qrow(FIRE_NEXT, "Call of Fire", prev=FIRE, display=SEARING_TOTEM, **shaman),
        ],
        giver_rows=[KRANAL, GIVER, *object_rows((FIRE, FIRE_NEXT))],
        spawn_rows=[],
        loot_rows=[],
        start_rows=[{"quest": FIRE_NEXT, "kind": "gameobject", "entry": 61934}],
        condition_rows=[],
        isle_orb_rows=[],
    )


def shaman(**over):
    member = dict(
        class_id=SHAMAN,
        race=ORC,
        level=60,
        map_id=KALIMDOR,
        x=-200.0,
        y=-4000.0,
        quest_log={FIRE: 1},
        quests_done=frozenset(),
        known=frozenset(),
    )
    member.update(over)
    return who("Test Shaman", **member)


class ObjectEnder(unittest.TestCase):
    def test_the_read_returns_both_ends_of_the_brazier(self):
        self.assertEqual(
            {
                (r["quest"], r["role"], r["guid"], r["creature"])
                for r in object_rows((FIRE, FIRE_NEXT))
            },
            {(FIRE, "end", 12353, 0), (FIRE_NEXT, "start", 12353, 0)},
        )

    def test_a_complete_quest_is_handed_in_at_the_object(self):
        move, _blocked = classquest.next_move(book(), shaman())
        self.assertEqual((move.kind, move.quest), (classquest.TURN_IN, FIRE))
        self.assertEqual(move.spot.guid, 12353)
        self.assertEqual(guildjobs._class_spot(move).kind, "gameobject")

    def test_the_owed_hand_in_names_the_object_too(self):
        (move,) = classquest.handins(book(), shaman())
        self.assertEqual((move.kind, move.spot.guid), (classquest.TURN_IN, 12353))

    def test_the_step_hands_in_and_takes_the_next_part_there(self):
        move, _blocked = classquest.next_move(book(), shaman())
        rows = guildjobs._rows_after_turnin(shaman(), move)
        self.assertEqual([r.command for r in rows], ["take quest:%d" % FIRE_NEXT])

    def test_the_questers_read_is_left_as_it_was(self):
        # questers.py reads its object enders with ENDERS_SQL of its own.
        self.assertNotIn("questender", classquest.GAMEOBJECT_GIVERS_SQL)


if __name__ == "__main__":
    unittest.main()
