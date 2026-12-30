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
    import classquest
    import questcatalogue as qc
    import questers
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


class SharedQuestSql(unittest.TestCase):
    """classquest, questers and the catalogue consume one questworld copy (#3768)."""

    def test_class_quest_sql_is_the_questworld_object(self):
        self.assertIs(classquest.QUESTS_SQL, qw.CLASS_QUESTS_SQL)
        self.assertIs(classquest.LATE_QUESTS_SQL, qw.LATE_CLASS_QUESTS_SQL)
        self.assertIs(classquest.GIVERS_SQL, qw.GIVERS_SQL)
        self.assertIs(classquest.GAMEOBJECT_GIVERS_SQL, qw.GAMEOBJECT_GIVERS_SQL)
        self.assertIs(classquest.STARTERS_SQL, qw.STARTERS_SQL)
        self.assertIs(classquest.CONDITIONS_SQL, qw.CONDITIONS_SQL)
        self.assertIs(classquest.TRAINED_SQL, qw.TRAINED_SQL)
        self.assertIs(classquest.USE_ITEMS_SQL, qw.USE_ITEMS_SQL)
        self.assertIs(classquest.FOCUS_OBJECTS_SQL, qw.FOCUS_OBJECTS_SQL)
        self.assertIs(classquest.SUMMONERS_SQL, qw.SUMMONERS_SQL)
        self.assertIs(classquest.HELD_SQL, qw.HELD_SQL)
        self.assertIs(classquest.OBJECT_SPAWNS_SQL, qw.OBJECT_SPAWNS_SQL)
        self.assertIs(classquest.ISLE_ORB_SQL, qw.ISLE_ORB_SQL)
        self.assertIs(classquest.SPAWNS_SQL, qw.SPAWNS_SQL)

    def test_quester_sql_is_the_questworld_object(self):
        self.assertIs(questers.QUESTS_SQL, qw.QUESTER_QUESTS_SQL)
        self.assertIs(questers.FOLLOW_ESCORTS_SQL, qw.FOLLOW_ESCORTS_SQL)
        self.assertIs(questers.LINKS_SQL, qw.LINKS_SQL)
        self.assertIs(questers.STARTERS_SQL, qw.QUESTER_STARTERS_SQL)
        self.assertIs(questers.ENDERS_SQL, qw.ENDERS_SQL)
        self.assertIs(questers.SUMMONED_NPCS_SQL, qw.SUMMONED_NPCS_SQL)
        self.assertIs(questers.TRIGGER_SPOTS_SQL, qw.TRIGGER_SPOTS_SQL)

    def test_catalogue_sql_is_the_questworld_object(self):
        self.assertIs(qc.QUESTS_SQL, qw.CATALOGUE_QUESTS_SQL)
        self.assertIs(qc.GIVERS_SQL, qw.CATALOGUE_GIVERS_SQL)
        self.assertIs(qc.ITEM_NAMES_SQL, qw.ITEM_NAMES_SQL)
        self.assertIs(qc.CREATURE_NAMES_SQL, qw.CREATURE_NAMES_SQL)
        self.assertIs(qc.OBJECT_NAMES_SQL, qw.OBJECT_NAMES_SQL)
        self.assertIs(qc.REWARD_SQL, qw.REWARD_SQL)
        self.assertIs(qc.VENDOR_SQL, qw.VENDOR_SQL)
        self.assertIs(qc.SPAWN_COUNTS_SQL, qw.SPAWN_COUNTS_SQL)
        self.assertIs(qc.OBJECT_COUNTS_SQL, qw.OBJECT_COUNTS_SQL)

    def test_spawn_eligibility_helpers_are_public(self):
        elite = type("S", (), {"rank": classquest.ELITE_RANK, "level": 12})()
        normal = type("S", (), {"rank": 0, "level": 40})()
        self.assertTrue(qw.all_spawns_elite([elite], classquest.ELITE_RANK))
        self.assertFalse(qw.all_spawns_elite([elite, normal], classquest.ELITE_RANK))
        self.assertFalse(qw.all_spawns_elite([], classquest.ELITE_RANK))
        self.assertEqual(classquest._all_elite([elite]), True)
        self.assertEqual(
            classquest._all_elite([elite, normal]),
            qw.all_spawns_elite([elite, normal], classquest.ELITE_RANK),
        )
        member = type("M", (), {"level": 10})()
        self.assertEqual(
            classquest.within_level(member, [elite, normal]),
            qw.spawns_within_level(
                [elite, normal], member.level, classquest.OVERLEVEL_MAX
            ),
        )

    def test_fact_dataclasses_are_frozen(self):
        for cls in (qw.ClassBookFacts, qw.QuesterWorldFacts):
            self.assertTrue(dataclasses.is_dataclass(cls))
            self.assertTrue(cls.__dataclass_params__.frozen)

    def test_load_class_book_issues_each_world_read(self):
        calls = []
        quest = {"id": 5, "reward": 11, "display": 0, "item1": 9}

        def job_read(what, sql):
            calls.append(("job", what, sql))
            if what == "class quests":
                return [quest]
            return []

        def class_rows(what, sql, key, values):
            calls.append(("rows", what, sql, key, tuple(values)))
            if not values:
                return []
            if what == "class quest loot":
                return [{"item": 9, "entry": 3}]
            return []

        facts = qw.load_class_book(
            job_read,
            class_rows,
            quests_sql="QUESTS",
            late_sql="LATE",
            givers_sql="GIVERS {quests}",
            gameobject_givers_sql="GO {quests}",
            drop_sql="DROP {ids}",
            trained_sql="TRAINED {spells}",
            spawns_sql="SPAWNS {entries}",
            starters_sql="START {quests}",
            conditions_sql="COND {quests}",
            isle_orb_sql="ORB",
            use_items_sql="USE {items}",
            object_loot_sql="CHEST {ids}",
            focus_objects_sql="FOCUS {focus}",
            summoners_sql="SUMMON {entries}",
            held_sql="HELD {items}",
            object_spawns_sql="OBJECTS {entries}",
            focus_items={},
            mainhand_casts={},
            scripted_entries=lambda: frozenset({8}),
            released_objects=lambda objectives: frozenset(),
        )

        self.assertIsInstance(facts, qw.ClassBookFacts)
        self.assertEqual(facts.quests, (quest,))
        self.assertEqual(facts.drops, ({"item": 9, "entry": 3},))
        issued = [(c[0], c[1], c[2]) for c in calls]
        self.assertIn(("job", "class quests", "QUESTS"), issued)
        self.assertIn(("job", "late class quests", "LATE"), issued)
        self.assertIn(("job", "class quest givers", "GIVERS 5"), issued)
        self.assertIn(("job", "class quest gameobject givers", "GO 5"), issued)
        self.assertIn(("job", "class quest other starters", "START 5"), issued)
        self.assertIn(("job", "class quest conditions", "COND 5"), issued)
        self.assertIn(("job", "class quest Undercity orb", "ORB"), issued)
        self.assertIn(("rows", "class quest loot", "DROP {ids}"), issued)
        self.assertIn(
            ("rows", "class quest spells trained", "TRAINED {spells}"), issued
        )
        self.assertIn(("rows", "class quest spawns", "SPAWNS {entries}"), issued)
        spawn_values = [c[4] for c in calls if c[1] == "class quest spawns"]
        self.assertEqual([set(v) for v in spawn_values], [{3, 8}])

    def test_load_class_book_reads_nothing_else_when_there_are_no_quests(self):
        calls = []

        def job_read(what, sql):
            calls.append(what)
            return []

        facts = qw.load_class_book(
            job_read,
            lambda *args: [],
            quests_sql="QUESTS",
            late_sql="LATE",
            givers_sql="GIVERS {quests}",
            gameobject_givers_sql="GO {quests}",
            drop_sql="DROP {ids}",
            trained_sql="TRAINED {spells}",
            spawns_sql="SPAWNS {entries}",
            starters_sql="START {quests}",
            conditions_sql="COND {quests}",
            isle_orb_sql="ORB",
            use_items_sql="USE {items}",
            object_loot_sql="CHEST {ids}",
            focus_objects_sql="FOCUS {focus}",
            summoners_sql="SUMMON {entries}",
            held_sql="HELD {items}",
            object_spawns_sql="OBJECTS {entries}",
            focus_items={},
            mainhand_casts={},
            scripted_entries=lambda: frozenset(),
            released_objects=lambda objectives: frozenset(),
        )

        self.assertIsNone(facts)
        self.assertEqual(calls, ["class quests"])

    def test_load_quester_world_issues_each_world_read(self):
        calls = []
        quest = {"id": 7, "npc1": -4}

        def job_read(what, sql):
            calls.append(("job", what, sql))
            if what == "quester quests":
                return [quest]
            if what == "quester quest starters":
                return [{"quest": 7, "kind": "creature", "entry": 2}]
            if what == "quester quest enders":
                return [{"quest": 7, "kind": "creature", "entry": 2}]
            return []

        def class_rows(what, sql, key, values):
            calls.append(("rows", what, sql, tuple(values)))
            if not values:
                return []
            return []

        facts = qw.load_quester_world(
            job_read,
            class_rows,
            quests_sql="Q",
            givers_sql="G {quests}",
            gameobject_givers_sql="GO {quests}",
            drop_sql="DROP {ids}",
            spawns_sql="SPAWNS {entries}",
            starters_sql="START {quests}",
            enders_sql="END {quests}",
            summoned_sql="SUMMON {entries}",
            triggers_sql="TRIG {quests}",
            links_sql="LINKS",
            conditions_sql="COND {quests}",
            object_loot_sql="CHEST {ids}",
            object_spawns_sql="OBJ {entries}",
            creature_npc_entries=lambda starts, ends: {2},
            giving_objects=lambda items: frozenset({4}),
        )

        self.assertIsInstance(facts, qw.QuesterWorldFacts)
        self.assertEqual(facts.quests, (quest,))
        issued = [(c[0], c[1], c[2]) for c in calls]
        self.assertIn(("job", "quester quests", "Q"), issued)
        self.assertIn(("job", "quester quest givers", "G 7"), issued)
        self.assertIn(("job", "quester quest gameobject givers", "GO 7"), issued)
        self.assertIn(("job", "quester quest starters", "START 7"), issued)
        self.assertIn(("job", "quester quest enders", "END 7"), issued)
        self.assertIn(("job", "quester quest triggers", "TRIG 7"), issued)
        self.assertIn(("job", "quester quest links", "LINKS"), issued)
        self.assertIn(("job", "quester quest conditions", "COND 7"), issued)
        self.assertIn(("rows", "quester summoned npcs", "SUMMON {entries}"), issued)
        self.assertIn(("rows", "quester quest object spawns", "OBJ {entries}"), issued)
        objects = [c[3] for c in calls if c[1] == "quester quest object spawns"]
        self.assertEqual(objects, [(4,)])

    def test_the_bridge_delegates_both_loaders(self):
        bridge = (HERE / "bridge.py").read_text(encoding="utf-8")
        book = bridge[
            bridge.index("def _class_book_reads(") : bridge.index(
                "def _class_use_reads("
            )
        ]
        catalogue = bridge[
            bridge.index("def _quester_catalogue(") : bridge.index(
                "def _fetch_quester_facts("
            )
        ]
        self.assertIn("questworld.load_class_book", book)
        self.assertIn("questworld.load_quester_world", catalogue)
        self.assertNotIn("classquest._elite_only", (HERE / "questers.py").read_text())


if __name__ == "__main__":
    unittest.main()
