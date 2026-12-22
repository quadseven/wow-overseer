"""The queue asks the module's door before it sends a family in (#4500).

The module opens no run while a member with three or fewer free slots carries
anything a vendor buys. The bridge lets go of a member no vendor can relieve, by
its own stricter rules, and sent the family to a door that stayed shut. The rule
pinned here is the module's own (its CarriesSomethingAVendorBuys): a gray or
white item with a price that is no quest item.
"""

from __future__ import annotations

import sqlite3
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, fresh_import

RUN = "dungeon:blackrock-depths"
QUEUE = "overseer:queue"
LEAD, MULE = "Zug", "Oz"
NAMES = [MULE, LEAD]


class Cursor:
    """The driver's cursor over SQLite: %s placeholders, dict rows."""

    def __init__(self, db):
        self.db, self.rows = db, []

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def cursor(self):
        return self

    def execute(self, sql, params=()):
        self.rows = [dict(r) for r in self.db.execute(sql.replace("%s", "?"), params)]

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class Realm(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        discord = types.ModuleType("discord")
        discord.Client = object
        cls.bridge = fresh_import("bridge", discord=discord, pymysql=PYMYSQL)

    def setUp(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.executescript(
            "ATTACH ':memory:' AS acore_world;"
            "CREATE TABLE characters (guid, name);"
            "CREATE TABLE character_inventory (guid, bag, slot, item);"
            "CREATE TABLE item_instance (guid, itemEntry);"
            "CREATE TABLE acore_world.item_template"
            " (entry, name, Quality, SellPrice, class);"
            "INSERT INTO characters VALUES (1, 'Zug'), (2, 'Oz');"
        )
        self.db = db
        self.patch(_connect=mock.Mock(return_value=Cursor(db)))

    def patch(self, **fakes):
        patcher = mock.patch.multiple(self.bridge, **fakes)
        patcher.start()
        self.addCleanup(patcher.stop)

    def carry(self, owner, item, slot, bag=0, **facts):
        entry = dict(name="White Shield", Quality=1, SellPrice=8725)
        entry.update(facts)
        self.db.execute(
            "INSERT INTO character_inventory VALUES (?, ?, ?, ?)",
            (owner, bag, slot, item),
        )
        self.db.execute("INSERT INTO item_instance VALUES (?, ?)", (item, item))
        self.db.execute(
            "INSERT INTO acore_world.item_template VALUES (?, ?, ?, ?, ?)",
            (
                item,
                entry["name"],
                entry["Quality"],
                entry["SellPrice"],
                entry.get("item_class", 4),
            ),
        )


class TheModulesDoor(Realm):
    """Which member keeps it shut: the module's own rule, over the same bags."""

    def refuses(self, free=3):
        return self.bridge._door_refuses(NAMES, {LEAD: 20, MULE: free})

    def test_a_white_item_with_a_price_at_the_floor(self):
        self.carry(2, 501, slot=23)
        self.assertEqual(self.refuses(), {MULE: "White Shield"})
        self.assertEqual(self.refuses(free=0), {MULE: "White Shield"})

    def test_in_a_worn_bag_too(self):
        self.carry(2, 500, slot=19, SellPrice=0, item_class=1)
        self.carry(2, 501, slot=4, bag=500)
        self.assertEqual(self.refuses(), {MULE: "White Shield"})

    def test_a_member_with_four_free_slots_is_not_asked_about(self):
        self.carry(2, 501, slot=23)
        self.assertEqual(self.refuses(free=4), {})

    def test_what_the_door_does_not_count(self):
        self.carry(2, 501, slot=23, Quality=2)  # uncommon
        self.carry(2, 502, slot=24, SellPrice=0)
        self.carry(2, 503, slot=25, item_class=12)  # a quest item
        self.carry(2, 504, slot=16)  # worn
        self.carry(2, 505, slot=40)  # in the personal bank
        self.carry(1, 506, slot=23)  # the leader's, who has room
        self.assertEqual(self.refuses(), {})


class TheQueueAtAShutDoor(Realm):
    def drive(self, free):
        self.jobs, self.questing = [], []
        withheld = []
        self.patch(
            _admission_shadow=lambda *a: lambda gate: None,
            _craft_window_withholds=lambda *a: None,
            _gear_gate=lambda *a: None,
            _fetch_free_slots=lambda names: {LEAD: 20, MULE: free},
            # The member is let go of: no vendor can relieve it.
            _floor_release=lambda names, slots: {LEAD: slots[LEAD]},
            _bag_hold_stuck=lambda *a: (),
            _town_first=lambda *a: "",
            _quest_while_stuck=lambda names, mode, who: self.questing.append(who),
            _clear_aims_for_run=lambda names: None,
            _insert_job=lambda name, mode, source: self.jobs.append((name, mode)),
        )
        self.db.execute("CREATE TABLE overseer_roster (name, dungeon_runs_wanted)")
        self.bridge._drive_dungeon(
            "blackrock-depths", 1, NAMES, QUEUE, withheld=withheld
        )
        return withheld

    def test_the_family_is_not_sent_and_told_why(self):
        self.carry(2, 501, slot=23)
        (why,) = self.drive(free=3)
        self.assertEqual(self.jobs, [])
        self.assertEqual(self.questing, [(MULE,)])
        self.assertIn("Oz (3 free slots, carries White Shield", why)

    def test_with_nothing_the_door_counts_it_goes(self):
        self.carry(2, 501, slot=23, Quality=3)
        with mock.patch.object(Cursor, "rowcount", 1, create=True):
            self.assertEqual(self.drive(free=3), [])
        self.assertEqual(self.jobs, [(MULE, RUN), (LEAD, RUN)])


if __name__ == "__main__":
    unittest.main()
