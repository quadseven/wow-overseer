"""Exercise the dungeon quest inventory query with carried and bank slot fixtures."""

import sqlite3
import unittest
from contextlib import closing

import dungeonquests


class DungeonQuestInventoryTest(unittest.TestCase):
    def test_only_backpack_and_equipped_bag_librams_count(self):
        with closing(sqlite3.connect(":memory:")) as conn:
            conn.executescript("""
                CREATE TABLE characters (guid INTEGER, name TEXT);
                CREATE TABLE character_inventory (
                    guid INTEGER, bag INTEGER, slot INTEGER, item INTEGER
                );
                CREATE TABLE item_instance (guid INTEGER, itemEntry INTEGER, count INTEGER);

                INSERT INTO characters VALUES (1, 'Oz'), (2, 'Og');
                INSERT INTO character_inventory VALUES
                    (1, 0, 19, 100),
                    (1, 0, 37, 101),
                    (1, 100, 1, 102),
                    (1, 0, 40, 103),
                    (1, 0, 67, 104),
                    (1, 104, 1, 105),
                    (2, 0, 40, 201);
                INSERT INTO item_instance VALUES
                    (101, 18332, 1),
                    (102, 18332, 1),
                    (103, 18332, 1),
                    (105, 18332, 1),
                    (201, 18332, 1);
                """)
            sql = dungeonquests.CARRIED_LIBRAMS_SQL.format(holes="?, ?", librams="?")
            self.assertEqual(
                conn.execute(sql, ("Oz", "Og", 18332)).fetchall(),
                [("Oz", 18332, 2)],
            )
