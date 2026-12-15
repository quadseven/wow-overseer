"""The schema snapshot, the read-only SQL checker, and anchors.yaml validation."""

import unittest

from ephemeral import anchors as anchors_mod
from ephemeral import dbschema

SCHEMA = dbschema.Schema.load()


class SnapshotTest(unittest.TestCase):
    def test_real_names_are_present(self):
        self.assertTrue(SCHEMA.has_column("creature", "id", "acore_world"))
        self.assertFalse(SCHEMA.has_column("creature", "id1", "acore_world"))
        self.assertTrue(SCHEMA.has_column("creature_respawn", "instanceId"))
        self.assertTrue(SCHEMA.has_table("overseer_dungeon_run"))
        self.assertFalse(SCHEMA.has_table("overseer_dungeon_event"))

    def test_from_rows(self):
        s = dbschema.Schema.from_rows(
            [("acore_characters", "t", "a"), ("acore_characters", "t", "b")]
        )
        self.assertEqual(s.columns("t"), ["a", "b"])


class CheckSelectTest(unittest.TestCase):
    def check(self, sql, known=None):
        return dbschema.check_select(sql, SCHEMA, known)

    def test_good_join(self):
        self.assertEqual(
            self.check(
                "SELECT t.name, r.guid FROM creature_respawn r JOIN acore_world.creature c ON c.guid = r.guid "
                "JOIN acore_world.creature_template t ON t.entry = c.id WHERE r.instanceId = @x AND t.name IN ('A', 'B')"
            ),
            [],
        )

    def test_bad_qualified_column(self):
        self.assertTrue(self.check("SELECT c.id1 FROM acore_world.creature c"))

    def test_bad_bare_column(self):
        self.assertTrue(self.check("SELECT nothing FROM characters"))

    def test_select_alias_is_not_a_column(self):
        self.assertEqual(
            self.check("SELECT COUNT(*) AS n FROM characters WHERE level > 1"), []
        )

    def test_strings_are_not_identifiers(self):
        self.assertEqual(
            self.check("SELECT guid FROM characters WHERE name = 'no_such_column'"), []
        )

    def test_comment_is_rejected(self):
        self.assertTrue(self.check("SELECT 1 -- hi"))

    def test_into_outfile_is_rejected(self):
        self.assertTrue(self.check("SELECT guid FROM characters INTO OUTFILE 'x'"))

    def test_other_database_is_rejected(self):
        self.assertTrue(self.check("SELECT * FROM mysql.user"))

    def test_a_derived_table_is_refused_not_trusted(self):
        for sql in (
            "SELECT not_a_column FROM (SELECT guid FROM characters) q",
            "SELECT x FROM (SELECT x FROM missing_table) q",
            "SELECT guid FROM (SELECT guid FROM characters) q",
        ):
            self.assertTrue(any("derived table" in p for p in self.check(sql)), sql)

    def test_an_unknown_outer_column_is_not_hidden_by_a_later_subquery(self):
        sql = "SELECT not_a_column FROM characters WHERE guid IN (SELECT guid FROM character_skills)"
        self.assertTrue(self.check(sql))

    def test_a_database_qualifier_must_lead_to_a_table_and_column(self):
        self.assertTrue(self.check("SELECT acore_world.no_such_column FROM characters"))
        self.assertTrue(self.check("SELECT acore_characters.guid FROM characters"))
        self.assertEqual(
            self.check("SELECT acore_characters.characters.guid FROM characters"), []
        )

    def test_a_query_that_reads_nothing_is_refused(self):
        for sql in ("SELECT 1", "SELECT 1 = 1", "SELECT COUNT(*)", "SELECT @t0 > 0"):
            self.assertTrue(
                any("cannot fail" in p or "no FROM" in p for p in self.check(sql)), sql
            )

    def test_a_query_over_seeded_state_or_a_table_is_allowed(self):
        self.assertEqual(self.check("SELECT @seed_skill_value = 75"), [])
        self.assertEqual(self.check("SELECT COUNT(*) FROM characters"), [])

    def test_a_three_part_name_is_checked_down_to_the_column(self):
        self.assertTrue(self.check("SELECT acore_world.not_a_table.some_column"))
        self.assertTrue(
            self.check("SELECT acore_world.creature.nothing FROM acore_world.creature")
        )
        self.assertEqual(
            self.check("SELECT acore_world.creature.guid FROM acore_world.creature"), []
        )

    def test_variable_vocabulary(self):
        self.assertTrue(
            self.check(
                "SELECT guid FROM characters WHERE guid = @bad", lambda n: n == "ok"
            )
        )
        self.assertEqual(
            self.check(
                "SELECT guid FROM characters WHERE guid = @ok", lambda n: n == "ok"
            ),
            [],
        )

    def test_repeated_check_select_returns_fresh_list(self):
        schema = dbschema.Schema.from_rows([("acore_characters", "t", "a")])
        bad_sql = "SELECT missing FROM t"
        first = dbschema.check_select(bad_sql, schema)
        self.assertEqual(len(first), 1)
        first.append("caller mutation")
        second = dbschema.check_select(bad_sql, schema)
        self.assertIsNot(first, second)
        self.assertEqual(second, ["no referenced table has a column 'missing'"])

        good_sql = "SELECT a FROM t"
        clean_first = dbschema.check_select(good_sql, schema)
        self.assertEqual(clean_first, [])
        clean_first.append("caller mutation")
        clean_second = dbschema.check_select(good_sql, schema)
        self.assertIsNot(clean_first, clean_second)
        self.assertEqual(clean_second, [])

    def test_cache_respects_changing_known_vars_for_same_sql(self):
        schema = dbschema.Schema.from_rows([("acore_characters", "t", "a")])
        sql = "SELECT a FROM t WHERE a = @x"
        self.assertEqual(dbschema.check_select(sql, schema), [])
        self.assertEqual(dbschema.check_select(sql, schema, lambda n: n == "x"), [])
        self.assertEqual(
            dbschema.check_select(sql, schema, lambda n: n == "other"),
            ["unknown variable @x"],
        )
        self.assertEqual(dbschema.check_select(sql, schema, lambda n: n == "x"), [])

        mixed_sql = "SELECT missing FROM t WHERE a = @x"
        self.assertEqual(
            dbschema.check_select(mixed_sql, schema, lambda n: n == "other"),
            [
                "no referenced table has a column 'missing'",
                "unknown variable @x",
            ],
        )
        self.assertEqual(
            dbschema.check_select(mixed_sql, schema, lambda n: n == "x"),
            ["no referenced table has a column 'missing'"],
        )

    def test_cache_is_isolated_across_schema_instances(self):
        schema_a = dbschema.Schema.from_rows([("acore_characters", "t", "a")])
        schema_b = dbschema.Schema.from_rows([("acore_characters", "t", "b")])
        sql = "SELECT a FROM t"
        self.assertEqual(dbschema.check_select(sql, schema_a), [])
        self.assertEqual(
            dbschema.check_select(sql, schema_b),
            ["no referenced table has a column 'a'"],
        )
        self.assertEqual(dbschema.check_select(sql, schema_a), [])

    def test_schema_subclass_bypasses_cache_when_tables_mutate(self):
        class MutableSchema(dbschema.Schema):
            pass

        schema = MutableSchema({"acore_characters": {"t": ["a"]}})
        sql = "SELECT a FROM t"
        self.assertEqual(dbschema.check_select(sql, schema), [])
        schema.tables["acore_characters"]["t"] = ["b"]
        self.assertEqual(
            dbschema.check_select(sql, schema),
            ["no referenced table has a column 'a'"],
        )


class AnchorsTest(unittest.TestCase):
    GOOD = {
        "map": 0, "zone": 1, "x": 1.0, "y": 2.0, "z": 3.0, "o": 0.0,
        "provenance": {"source": "overseer_death", "ref": "row 9", "observed": "2026-01-02"},
    }  # fmt: skip

    def problems(self, entries):
        return anchors_mod.validate({"anchors": entries})

    def test_good_entry(self):
        self.assertEqual(self.problems({"a-spot": self.GOOD}), [])

    def test_entry_without_provenance_is_rejected(self):
        bad = {k: v for k, v in self.GOOD.items() if k != "provenance"}
        self.assertTrue(self.problems({"a-spot": bad}))

    def test_partial_provenance_is_rejected(self):
        bad = dict(self.GOOD, provenance={"source": "overseer_death"})
        self.assertTrue(self.problems({"a-spot": bad}))

    def test_missing_coordinate_is_rejected(self):
        bad = {k: v for k, v in self.GOOD.items() if k != "z"}
        self.assertTrue(self.problems({"a-spot": bad}))

    def test_pending_needs_a_todo_and_no_position(self):
        self.assertEqual(
            self.problems({"a-spot": {"pending": True, "todo": "copy it"}}), []
        )
        self.assertTrue(self.problems({"a-spot": {"pending": True}}))
        self.assertTrue(
            self.problems({"a-spot": {"pending": True, "todo": "x", "x": 1}})
        )

    def test_key_must_be_kebab(self):
        self.assertTrue(self.problems({"Bad_Key": self.GOOD}))

    def test_position_of_pending_is_none(self):
        a = anchors_mod.Anchors({"p": {"pending": True, "todo": "x"}, "g": self.GOOD})
        self.assertIsNone(a.position("p"))
        self.assertEqual(a.position("g"), (0, 1, 1.0, 2.0, 3.0, 0.0))


class TablesReadTest(unittest.TestCase):
    def test_only_tables_in_from_or_join_count(self):
        schema = dbschema.Schema.load()
        read = dbschema.tables_read
        self.assertEqual(
            read("SELECT COUNT(*) FROM log_encounter WHERE map = 1", schema),
            {("acore_characters", "log_encounter")},
        )
        self.assertEqual(
            read(
                "SELECT 1 FROM characters c JOIN acore_world.creature_template t ON t.entry = c.guid",
                schema,
            ),
            {("acore_characters", "characters"), ("acore_world", "creature_template")},
        )
        self.assertEqual(
            read("SELECT COUNT('log_encounter') FROM characters", schema),
            {("acore_characters", "characters")},
        )


class TableRefsTest(unittest.TestCase):
    def test_every_reference_is_listed_with_its_alias(self):
        schema = dbschema.Schema.load()
        refs = dbschema.table_refs(
            "SELECT 1 FROM log_encounter e JOIN log_encounter AS n ON n.map = e.map "
            "JOIN characters ON 1 = 1",
            schema,
        )
        self.assertEqual(
            refs,
            [
                ("e", "acore_characters", "log_encounter"),
                ("n", "acore_characters", "log_encounter"),
                ("characters", "acore_characters", "characters"),
            ],
        )


if __name__ == "__main__":
    unittest.main()
