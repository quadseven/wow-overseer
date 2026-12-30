"""The quest test of a carried stack reads the quest table once (#4473).

`bag_pressure.STACK_QUEST_NEEDED_SQL` used to scan every quest in the world
again for each carried stack, so a guild's bag read ran past its time limit.
These tests run the expression itself over SQLite. The expected answers come
from the rules in bag_pressure's comments (#144, #233, #2607), worked by hand
for each invented stack below.
"""

import sqlite3
import unittest

import bag_pressure
import fireplan

try:
    import sqlglot
    from sqlglot import exp
except ImportError:  # a plain python3; CI installs it
    sqlglot = None

HOLDER = 1
HUMAN = 1
ORC = 2
HUMAN_BIT = 1
ORC_BIT = 2

# The eleven columns in which a quest names an item (quest_template).
COLUMNS = (
    "RequiredItemId1",
    "RequiredItemId2",
    "RequiredItemId3",
    "RequiredItemId4",
    "RequiredItemId5",
    "RequiredItemId6",
    "ItemDrop1",
    "ItemDrop2",
    "ItemDrop3",
    "ItemDrop4",
    "StartItem",
)


class World:
    """One holder's bags beside a quest table, with the realm's column names."""

    def __init__(self, race=HUMAN, level=60):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("ATTACH DATABASE ':memory:' AS acore_world")
        columns = ", ".join(f"{c} INTEGER NOT NULL DEFAULT 0" for c in COLUMNS)
        self.db.executescript(
            "CREATE TABLE acore_world.item_template "
            "(entry INTEGER PRIMARY KEY, class INTEGER, startquest INTEGER, "
            "Quality INTEGER, SellPrice INTEGER);"
            "CREATE TABLE acore_world.quest_template (ID INTEGER PRIMARY KEY, "
            f"AllowableRaces INTEGER NOT NULL DEFAULT 0, {columns});"
            "CREATE TABLE item_instance (guid INTEGER PRIMARY KEY, itemEntry INTEGER);"
            "CREATE TABLE character_inventory (guid INTEGER, item INTEGER PRIMARY KEY);"
            "CREATE TABLE character_queststatus (guid, quest, status);"
            "CREATE TABLE character_queststatus_rewarded "
            "(guid, quest, PRIMARY KEY (guid, quest));"
            "CREATE TABLE characters "
            "(guid INTEGER PRIMARY KEY, race INTEGER, level INTEGER);"
        )
        self.db.execute(
            "INSERT INTO characters VALUES (?, ?, ?)", (HOLDER, race, level)
        )

    def carry(self, entry, item_class=12, starts=0, quality=1, price=0):
        self.db.execute(
            "INSERT INTO acore_world.item_template VALUES (?, ?, ?, ?, ?)",
            (entry, item_class, starts, quality, price),
        )
        self.db.execute("INSERT INTO item_instance VALUES (?, ?)", (entry, entry))
        self.db.execute(
            "INSERT INTO character_inventory VALUES (?, ?)", (HOLDER, entry)
        )

    def quest(self, quest, races=0, **items):
        names = ["ID", "AllowableRaces", *items]
        marks = ", ".join("?" * len(names))
        self.db.execute(
            f"INSERT INTO acore_world.quest_template ({', '.join(names)}) "  # noqa: S608 - column names from this file
            f"VALUES ({marks})",
            (quest, races, *items.values()),
        )

    def log(self, quest, status):
        self.db.execute(
            "INSERT INTO character_queststatus VALUES (?, ?, ?)",
            (HOLDER, quest, status),
        )

    def reward(self, quest):
        self.db.execute(
            "INSERT INTO character_queststatus_rewarded VALUES (?, ?)", (HOLDER, quest)
        )

    def needed(self, expression=bag_pressure.QUEST_NEEDED_SQL):
        """entry -> the expression's answer for that carried stack."""
        return dict(
            self.db.execute(
                f"SELECT ii.itemEntry, {expression} FROM character_inventory ci "  # noqa: S608 - the expression under test
                "JOIN item_instance ii ON ii.guid = ci.item "
                "JOIN acore_world.item_template it ON it.entry = ii.itemEntry"
            ).fetchall()
        )


class AQuestNotTakenYet(unittest.TestCase):
    def test_every_column_that_names_the_item_keeps_it(self):
        for column in COLUMNS:
            with self.subTest(column=column):
                world = World()
                world.carry(700)
                world.quest(1, **{column: 700})
                self.assertEqual(world.needed(), {700: 1})

    def test_an_item_no_quest_names_is_let_go(self):
        world = World()
        world.carry(700)
        world.quest(1, RequiredItemId1=701)
        self.assertEqual(world.needed(), {700: 0})

    def test_a_world_with_no_quests_answers_no_and_not_unknown(self):
        world = World()
        world.carry(700)
        self.assertEqual(world.needed(), {700: 0})

    def test_a_rewarded_quest_no_longer_keeps_it(self):
        world = World()
        world.carry(700)
        world.quest(1, RequiredItemId1=700)
        world.reward(1)
        self.assertEqual(world.needed(), {700: 0})

    def test_one_open_quest_is_enough_beside_a_rewarded_one(self):
        world = World()
        world.carry(700)
        world.quest(1, RequiredItemId1=700)
        world.quest(2, ItemDrop1=700)
        world.reward(1)
        self.assertEqual(world.needed(), {700: 1})

    def test_the_race_gate_is_the_holders_own(self):
        for race, races, kept in (
            (HUMAN, HUMAN_BIT, 1),
            (HUMAN, ORC_BIT, 0),
            (ORC, ORC_BIT, 1),
            (ORC, HUMAN_BIT | ORC_BIT, 1),
        ):
            with self.subTest(race=race, races=races):
                world = World(race=race)
                world.carry(700)
                world.quest(1, races=races, RequiredItemId1=700)
                self.assertEqual(world.needed(), {700: kept})

    def test_a_closed_quest_does_not_hide_an_open_one(self):
        world = World()
        world.carry(700)
        world.quest(1, races=ORC_BIT, RequiredItemId1=700)
        world.quest(2, races=HUMAN_BIT, RequiredItemId1=700)
        self.assertEqual(world.needed(), {700: 1})

    def test_a_holder_with_no_race_on_record_keeps_only_what_every_race_may(self):
        # The guild job read never joins `characters`, so the race can be
        # absent: AllowableRaces 0 is every race (#2607), and a gate that
        # cannot be tested keeps nothing. The answer is 0, never unknown.
        for races, kept in ((0, 1), (HUMAN_BIT, 0)):
            with self.subTest(races=races):
                world = World()
                world.db.execute("DELETE FROM characters")
                world.carry(700)
                world.quest(1, races=races, RequiredItemId1=700)
                self.assertEqual(world.needed(), {700: kept})


class ATurnInNobodyIsOn(unittest.TestCase):
    """At the level cap a priced white quest item waits for no quest the holder
    never took: those stacks kept class quests and runs waiting for room."""

    def answer(self, level=60, entry=700, logged=False, **item):
        world = World(level=level)
        world.carry(entry, **{"price": 200, **item})
        world.quest(1, RequiredItemId1=entry)
        if logged:
            world.log(1, status=3)
        return world.needed()[entry]

    def test_at_the_cap_it_is_let_go(self):
        self.assertEqual(self.answer(), 0)

    def test_what_is_kept_as_before(self):
        for why, kw in (
            ("a quest in the log", {"logged": True}),
            ("a quest it starts", {"starts": 5}),
            ("no vendor price", {"price": 0}),
            ("uncommon", {"quality": 2}),
            ("still levelling", {"level": 59}),
            ("a level not read", {"level": None}),
            ("Incendosaur Scale", {"entry": fireplan.INCENDOSAUR_SCALE}),
            ("Dark Iron Residue", {"entry": fireplan.DARK_IRON_RESIDUE}),
        ):
            with self.subTest(why=why):
                self.assertEqual(self.answer(**kw), 1)

    def test_a_consumable_a_quest_names_is_kept(self):
        world = World()
        world.carry(700, item_class=0, price=200)
        world.quest(1, RequiredItemId1=700)
        self.assertEqual(world.needed(bag_pressure.STACK_QUEST_NEEDED_SQL), {700: 1})


class TheOtherClausesStillDecide(unittest.TestCase):
    def test_a_starter_stays_until_its_quest_is_rewarded(self):
        world = World()
        world.carry(700, starts=5)
        self.assertEqual(world.needed(), {700: 1})
        world.reward(5)
        self.assertEqual(world.needed(), {700: 0})

    def test_a_quest_in_the_log_keeps_it_whatever_its_race_gate(self):
        world = World()
        world.carry(700)
        world.quest(1, races=ORC_BIT, RequiredItemId1=700)
        self.assertEqual(world.needed(), {700: 0})
        # Status 0 is QUEST_STATUS_NONE: the quest is not in the log.
        world.log(1, status=0)
        self.assertEqual(world.needed(), {700: 0})
        world.log(1, status=3)
        self.assertEqual(world.needed(), {700: 1})

    def test_the_class_gate_is_the_vendor_reads_and_not_the_guild_sales(self):
        world = World()
        world.carry(700, item_class=0)
        world.quest(1, RequiredItemId1=700)
        self.assertEqual(world.needed(), {700: 0})
        self.assertEqual(world.needed(bag_pressure.STACK_QUEST_NEEDED_SQL), {700: 1})


@unittest.skipIf(sqlglot is None, "needs sqlglot; CI installs it")
class TheQuestTableIsReadOnce(unittest.TestCase):
    """The shape MySQL needs to read the quests once and find items by key.

    SQLite plans this statement its own way, so the read count itself is not
    provable here. These hold the three properties of the statement that the
    realm's plan showed to matter (#4473).
    """

    def setUp(self):
        tree = sqlglot.parse_one(
            f"SELECT {bag_pressure.STACK_QUEST_NEEDED_SQL}", read="mysql"
        )
        # The log clause reaches a quest by its key (qt.ID = qs.quest). The
        # other read of the table is the one that has to look at every quest.
        (self.table,) = [
            t
            for t in tree.find_all(exp.Table)
            if t.name == "quest_template" and t.alias != "qt"
        ]
        self.pairs = self.table.find_ancestor(exp.Select)

    def test_the_read_does_not_depend_on_the_stack(self):
        aliases = {column.table for column in self.pairs.find_all(exp.Column)}
        self.assertEqual(aliases, {"q", "n"})

    def test_it_is_a_distinct_derived_table_so_mysql_keeps_its_result(self):
        self.assertIsInstance(self.pairs.parent, exp.Subquery)
        self.assertIsInstance(self.pairs.parent.parent, exp.From)
        self.assertIsNotNone(self.pairs.args.get("distinct"))

    def test_the_item_is_the_only_condition_on_the_lookup(self):
        lookup = self.pairs.parent.find_ancestor(exp.Select)
        self.assertEqual(
            lookup.args["where"].this.sql(dialect="mysql"), "qt2.item = ii.itemEntry"
        )


if __name__ == "__main__":
    unittest.main()
