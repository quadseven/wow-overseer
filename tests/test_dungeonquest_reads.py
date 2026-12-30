"""Tests for #4473: dungeon quests stage reads (QUEST_SQL, world cache, RECENT_SQL)."""

from __future__ import annotations

import contextlib
import sqlite3
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import attunestep
    import dungeonquests
    import hydraxian
    from test_guildsocial_bridge import bridge

NOW = 1_000_000


def _sqlite_world_sql(sql: str) -> str:
    return (
        sql.replace("acore_world.", "")
        .replace("NOT LIKE '<%%'", "NOT LIKE '<%'")
        .replace("INTERVAL %s SECOND", "%s")
        .replace("%s", "?")
    )


def _world_db() -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript(
        """
        CREATE TABLE quest_template (
            ID INTEGER PRIMARY KEY,
            QuestSortID INTEGER,
            MinLevel INTEGER,
            AllowableRaces INTEGER,
            LogTitle TEXT,
            RequiredItemId1 INTEGER DEFAULT 0,
            RequiredItemCount1 INTEGER DEFAULT 0,
            RequiredItemId2 INTEGER DEFAULT 0,
            RequiredItemCount2 INTEGER DEFAULT 0,
            RequiredItemId3 INTEGER DEFAULT 0,
            RequiredItemCount3 INTEGER DEFAULT 0,
            RequiredItemId4 INTEGER DEFAULT 0,
            RequiredItemCount4 INTEGER DEFAULT 0,
            RequiredItemId5 INTEGER DEFAULT 0,
            RequiredItemCount5 INTEGER DEFAULT 0,
            RequiredItemId6 INTEGER DEFAULT 0,
            RequiredItemCount6 INTEGER DEFAULT 0
        );
        CREATE TABLE quest_template_addon (
            ID INTEGER PRIMARY KEY,
            PrevQuestID INTEGER
        );
        CREATE TABLE creature_queststarter (
            id INTEGER,
            quest INTEGER,
            PRIMARY KEY (id, quest)
        );
        CREATE TABLE creature_questender (
            id INTEGER,
            quest INTEGER,
            PRIMARY KEY (id, quest)
        );
        """
    )
    # 101: valid quest in zone 1584 with two starters and two enders + prev_quest
    db.execute(
        "INSERT INTO quest_template (ID, QuestSortID, MinLevel, AllowableRaces, LogTitle, RequiredItemId1, RequiredItemCount1) "
        "VALUES (101, 1584, 52, 0, 'Dark Iron Legacy', 1111, 2)"
    )
    db.execute("INSERT INTO quest_template_addon VALUES (101, 99)")
    db.executemany(
        "INSERT INTO creature_queststarter VALUES (?, ?)", [(500, 101), (300, 101)]
    )
    db.executemany(
        "INSERT INTO creature_questender VALUES (?, ?)", [(600, 101), (400, 101)]
    )
    # 102: missing ender -> must be excluded
    db.execute(
        "INSERT INTO quest_template (ID, QuestSortID, MinLevel, AllowableRaces, LogTitle) "
        "VALUES (102, 1584, 52, 0, 'No Ender')"
    )
    db.execute("INSERT INTO creature_queststarter VALUES (301, 102)")
    # 103: <unused> title -> must be excluded
    db.execute(
        "INSERT INTO quest_template (ID, QuestSortID, MinLevel, AllowableRaces, LogTitle) "
        "VALUES (103, 1584, 52, 0, '<UNUSED> Old')"
    )
    db.execute("INSERT INTO creature_queststarter VALUES (302, 103)")
    db.execute("INSERT INTO creature_questender VALUES (402, 103)")
    # 104: different zone -> must be excluded
    db.execute(
        "INSERT INTO quest_template (ID, QuestSortID, MinLevel, AllowableRaces, LogTitle) "
        "VALUES (104, 9999, 52, 0, 'Other Zone')"
    )
    db.execute("INSERT INTO creature_queststarter VALUES (303, 104)")
    db.execute("INSERT INTO creature_questender VALUES (403, 104)")
    return db


class TestDungeonQuestSql(unittest.TestCase):
    def test_quest_sql_uses_no_correlated_subqueries_and_matches_rows(self):
        db = _world_db()
        self.addCleanup(db.close)
        sql = _sqlite_world_sql(dungeonquests.QUEST_SQL.format(zones="1584"))
        plan = " | ".join(
            row["detail"] for row in db.execute("EXPLAIN QUERY PLAN " + sql).fetchall()
        )
        self.assertNotIn("CORRELATED SCALAR SUBQUERY", plan)
        rows = [dict(r) for r in db.execute(sql).fetchall()]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["quest"], 101)
        self.assertEqual(rows[0]["starter"], 300)
        self.assertEqual(rows[0]["ender"], 400)
        self.assertEqual(rows[0]["prev_quest"], 99)
        self.assertEqual(rows[0]["req_item1"], 1111)
        self.assertEqual(rows[0]["req_count1"], 2)


class TestDungeonQuestWorldCache(unittest.TestCase):
    def test_world_cache_reads_quests_and_givers_once_across_families(self):
        executed = []

        class FakeCursor:
            def __init__(self):
                self._rows = []

            def execute(self, sql, args=()):
                executed.append(sql)
                if "quest_template" in sql:
                    self._rows = [
                        {
                            "quest": 101,
                            "zone": 1584,
                            "min_level": 52,
                            "races": 0,
                            "prev_quest": 0,
                            "starter": 300,
                            "ender": 400,
                        }
                    ]
                elif "acore_world.creature " in sql:
                    self._rows = [
                        {
                            "id": 300,
                            "map_id": 0,
                            "pos_x": 1.0,
                            "pos_y": 2.0,
                            "pos_z": 3.0,
                        },
                        {
                            "id": 400,
                            "map_id": 0,
                            "pos_x": 1.0,
                            "pos_y": 2.0,
                            "pos_z": 3.0,
                        },
                    ]
                else:
                    self._rows = []

            def fetchall(self):
                return list(self._rows)

        class FakeConn:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def cursor(self):
                return contextlib.nullcontext(FakeCursor())

        bridge._DUNGEON_QUEST_WORLD_CACHE.clear()
        with mock.patch.object(bridge, "_connect", lambda: FakeConn()):
            for fam_name in ("Oak", "Ash", "Elm", "Fir"):
                bridge._dungeonquest_facts(
                    {"names": [fam_name]},
                    "blackrock-depths",
                    fam_name,
                    True,
                    False,
                )

        quest_reads = [s for s in executed if "quest_template" in s]
        giver_reads = [s for s in executed if "acore_world.creature " in s]
        self.assertEqual(len(quest_reads), 1)
        self.assertEqual(len(giver_reads), 1)


class TestRecentQuestCommandReads(unittest.TestCase):
    def _make_db(self, with_source_index: bool = False) -> sqlite3.Connection:
        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        db.create_function("NOW", 0, lambda: NOW)
        db.executescript(
            "CREATE TABLE overseer_command (id INTEGER PRIMARY KEY, target_name, "
            "command, kind, source, status, created_at INTEGER, updated_at INTEGER);"
            "CREATE INDEX idx_kind_status_updated "
            "ON overseer_command (kind, status, updated_at);"
        )
        if with_source_index:
            db.execute(
                "CREATE INDEX idx_source_created "
                "ON overseer_command (source, created_at);"
            )
        return db

    def test_recent_sql_uses_kind_status_updated_index_and_respects_created_at(self):
        for label, sql, source in (
            ("dungeonquests", dungeonquests.RECENT_SQL, "overseer:dungeon-quests"),
            ("attunestep", attunestep.RECENT_SQL, attunestep.SOURCE),
            ("hydraxian", hydraxian.RECENT_SQL, hydraxian.SOURCE),
        ):
            with self.subTest(module=label):
                db = self._make_db(with_source_index=False)
                self.addCleanup(db.close)
                # Inside window (created 100s ago)
                db.execute(
                    "INSERT INTO overseer_command VALUES (1, 'Oak', 'take quest:101', "
                    "'quest', ?, 'applied', ?, ?)",
                    (source, NOW - 100, NOW - 90),
                )
                # Outside created_at window even though updated_at is recent
                db.execute(
                    "INSERT INTO overseer_command VALUES (2, 'Ash', 'take quest:102', "
                    "'quest', ?, 'applied', ?, ?)",
                    (source, NOW - 900, NOW - 50),
                )
                # Different source
                db.execute(
                    "INSERT INTO overseer_command VALUES (3, 'Elm', 'take quest:103', "
                    "'quest', 'other:source', 'applied', ?, ?)",
                    (NOW - 50, NOW - 50),
                )
                q = _sqlite_world_sql(sql)
                plan = " | ".join(
                    r["detail"]
                    for r in db.execute(
                        "EXPLAIN QUERY PLAN " + q, (source, 600, 600)
                    ).fetchall()
                )
                self.assertIn(
                    "idx_kind_status_updated (kind=? AND status=? AND updated_at>?)",
                    plan,
                )
                rows = [
                    (r["target_name"], r["command"])
                    for r in db.execute(q, (source, 600, 600)).fetchall()
                ]
                self.assertEqual(rows, [("Oak", "take quest:101")])


if __name__ == "__main__":
    unittest.main()
