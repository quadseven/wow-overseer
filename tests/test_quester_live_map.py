"""A quester is planned for from the map it stands on (#2002).

`characters.map` is saved late: a quester back from a dungeon, or just across
the sea, was read on the map it had left while its position was the live one.
The planner sent it to a creature inside the dungeon, and the module refused the
walk for good: "the spawn is on another map than the character".
"""

import re
import sqlite3
import unittest

import questers

LIVE, SAVED = 1, 429


def read(snapshot):
    """MEMBERS_SQL's own map column and snapshot join, over one quester."""
    column = re.search(r"([^\s,]+\([^)]*\)|[^\s,]+) AS map_id", questers.MEMBERS_SQL)
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE characters (name TEXT, map INT)")
    db.execute("CREATE TABLE overseer_snapshot (name TEXT, map_id INT)")
    db.execute("INSERT INTO characters VALUES ('Mirra', ?)", (SAVED,))
    if snapshot is not None:
        db.execute("INSERT INTO overseer_snapshot VALUES ('Mirra', ?)", (snapshot,))
    sql = "SELECT %s FROM characters c LEFT JOIN overseer_snapshot s ON s.name = c.name"
    return db.execute(sql % column.group(1)).fetchone()[0]


class TheMapTheQuesterStandsOn(unittest.TestCase):
    def test_a_fresh_snapshot_says_the_map(self):
        self.assertEqual(read(LIVE), LIVE)

    def test_map_zero_of_a_snapshot_is_a_map(self):
        self.assertEqual(read(0), 0)

    def test_without_a_snapshot_the_saved_map_is_kept(self):
        self.assertEqual(read(None), SAVED)


if __name__ == "__main__":
    unittest.main()
