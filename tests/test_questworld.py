"""questworld owns the acore_world loot and chest reads of the quest catalogue (#3768).

The catalogue used to keep its own copy of the drop and chest SQL. These tests
pin the loader contract: load(read, scope) issues the two reads once with the
item ids, returns frozen facts, and never touches the world for an empty scope.
The drop read keeps the creature_questitem branch that #1931 added. They also
fail if questcatalogue grows a second copy of either query back.
"""

import dataclasses
import pathlib
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from _stub_modules import PYMYSQL, stub_modules  # noqa: E402

with stub_modules(pymysql=PYMYSQL):
    import questcatalogue as qc
    import questworld as qw


class LoadContract(unittest.TestCase):
    def test_reads_drops_and_object_loot_once_with_the_ids(self):
        calls = []
        drop_row = {"item": 7, "entry": 11}
        chest_row = {"item": 7, "entry": 3}

        def read(sql):
            calls.append(sql)
            if qw.DROP_SQL.split("{ids}")[0] in sql:
                return [drop_row]
            if qw.OBJECT_LOOT_SQL.split("{ids}")[0] in sql:
                return [chest_row]
            raise AssertionError("unexpected read: " + sql)

        facts = qw.load(read, [7, 9])

        self.assertEqual(len(calls), 2)
        self.assertEqual(facts.drops, (drop_row,))
        self.assertEqual(facts.object_loot, (chest_row,))
        for sql in calls:
            self.assertIn("IN (7, 9)", sql)

    def test_empty_scope_never_reads_the_world(self):
        def read(sql):
            raise AssertionError("empty scope must not read: " + sql)

        facts = qw.load(read, [])

        self.assertEqual(facts, qw.LootFacts(drops=(), object_loot=()))

    def test_facts_are_frozen(self):
        facts = qw.LootFacts(drops=(), object_loot=())
        with self.assertRaises(dataclasses.FrozenInstanceError):
            facts.drops = ({"item": 1},)

    def test_drop_sql_keeps_the_questitem_branch(self):
        # #1931: a quest-only drop listed in creature_questitem has no loot row.
        self.assertIn("creature_questitem", qw.DROP_SQL)
        self.assertIn("reference_loot_template", qw.DROP_SQL)
        self.assertIn("creature_loot_template", qw.DROP_SQL)

    def test_chest_sql_reads_gameobject_loot(self):
        self.assertIn("gameobject_loot_template", qw.OBJECT_LOOT_SQL)
        self.assertIn("{ids}", qw.OBJECT_LOOT_SQL)


class NoSecondCopy(unittest.TestCase):
    def test_questcatalogue_no_longer_defines_the_moved_queries(self):
        self.assertFalse(hasattr(qc, "DROP_SQL"))
        self.assertFalse(hasattr(qc, "OBJECT_LOOT_SQL"))


if __name__ == "__main__":
    unittest.main()
