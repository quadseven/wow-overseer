"""The bridge's half of run talk (#2153): the rows it reads, the lines it writes.

`_read_run_talk` reads the families' kills, drops, level-ups, deaths and runs
on one connection; `_plan_run_talk` turns them into party and guild rows that
go through `_insert_speak`, the one send seam.
"""

import asyncio
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, fresh_import

import chat


def _import_bridge():
    stub = types.ModuleType("discord")

    class Client:
        def __init__(self, *args, **kwargs):
            pass

    stub.Client = Client
    return fresh_import("bridge", discord=stub, pymysql=PYMYSQL)


bridge = _import_bridge()

ROSTER = [
    {"name": "Grug", "family": "Grug"},
    {"name": "Og", "family": "Grug"},
    {"name": "Ayla", "family": "Ayla"},
]
EVENTS = [
    {
        "id": 1,
        "character_name": "Grug",
        "kind": "boss_kill",
        "subject_id": 12201,
        "subject_name": "Noxxion",
        "subject_quality": 0,
        "level": 46,
        "map": 349,
        "age": 20,
    },
    {
        "id": 2,
        "character_name": "Og",
        "kind": "item_loot",
        "subject_id": 17705,
        "subject_name": "Thrash Blade",
        "subject_quality": 4,
        "level": 46,
        "map": 349,
        "age": 60,
    },
]
DEATHS = [
    {"id": 9, "character_name": "Og", "killer_name": "Razorlash", "map": 349, "age": 20}
]
RUNS = [
    {
        "id": 7,
        "leader_name": "Grug",
        "map_id": 349,
        "state": "active",
        "outcome": "",
        "members": "Grug,Og",
        "ended_age": None,
    }
]


def _rows_for(sql: str):
    table = (
        ("FROM overseer_roster", lambda: ROSTER),
        ("MIN(id) AS first_id", lambda: [{"subject_id": 12201, "first_id": 1}]),
        ("FROM overseer_event", lambda: [dict(e) for e in EVENTS]),
        ("FROM overseer_death", lambda: DEATHS),
        ("FROM overseer_dungeon_run", lambda: RUNS),
        (
            "FROM guild_member",
            lambda: [{"guildid": 3, "name": n["name"]} for n in ROSTER],
        ),
        ("InventoryType AS inventory_type", lambda: [{"inventory_type": 13}]),
        ("w.RequiredLevel", lambda: [{"entry": 2000, "name": "Old Club", "level": 20}]),
    )
    for needle, build in table:
        if needle in sql:
            return build()
    raise AssertionError(sql)


class FakeCursor:
    def __init__(self):
        self.rows = []
        self.sql = []

    def execute(self, sql, args=()):
        self.sql.append(sql)
        self.rows = _rows_for(sql)

    def fetchall(self):
        return list(self.rows)

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeConn:
    def __init__(self):
        self.cur = FakeCursor()

    def cursor(self):
        return self.cur

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class ReadAndPlanTest(unittest.TestCase):
    def setUp(self):
        bridge._RUN_TALK = chat.RunTalk()

    def read(self):
        with mock.patch.object(bridge, "_connect", FakeConn):
            return bridge._read_run_talk()

    def test_the_reader_joins_runs_guilds_firsts_and_worn_pieces(self):
        facts = self.read()
        self.assertEqual(facts["runs"][0]["door"], "Maraudon")
        self.assertEqual(facts["first_kills"], {1})
        loot = [e for e in facts["events"] if e["kind"] == "item_loot"][0]
        self.assertEqual(loot["worn"], {"name": "Old Club", "level": 20})
        self.assertEqual(
            facts["speakers"], {3: {"Grug": "Grug", "Og": "Grug", "Ayla": "Ayla"}}
        )

    def test_the_plan_speaks_the_run_in_party_and_the_news_in_guild(self):
        cmds = bridge._plan_run_talk(self.read(), 1000.0)
        party = [c for c in cmds if c.channel == "party"]
        guild = [c for c in cmds if c.channel == "guild"]
        party_text = " | ".join(c.text for c in party)
        self.assertIn("Noxxion", party_text)
        self.assertIn("Og", party_text)
        self.assertIn("[Thrash Blade]", party_text)
        self.assertIn("Old Club", party_text)
        self.assertTrue(all(c.source == chat.RUN_TALK_SOURCE for c in party))
        self.assertTrue(all(c.target_name in ("Grug", "Og") for c in party))
        # One guild line a gap: the epic drop (old enough), echoed by Ayla.
        self.assertEqual(len(guild), 1)
        self.assertEqual(guild[0].target_name, "Ayla")
        self.assertEqual(guild[0].source, chat.GUILD_TALK_SOURCE)

    def test_a_world_without_the_tables_says_nothing(self):
        class Missing(FakeCursor):
            def execute(self, sql, args=()):
                if "FROM overseer_event" in sql:
                    raise PYMYSQL.err.MySQLError(1146, "no table")
                super().execute(sql, args)

        class Conn(FakeConn):
            def __init__(self):
                self.cur = Missing()

        with mock.patch.object(bridge, "_connect", Conn):
            self.assertIsNone(bridge._read_run_talk())

    def test_the_pass_writes_through_the_send_seam(self):
        written = []
        facts = self.read()
        b = object.__new__(bridge.Bridge)
        with (
            mock.patch.object(bridge, "_read_run_talk", return_value=facts),
            mock.patch.object(bridge, "_insert_speak", side_effect=written.append),
        ):
            asyncio.run(b._run_talk_once())
        self.assertTrue(written)
        self.assertTrue(all(isinstance(c, bridge.relay.SpeakCommand) for c in written))

    def test_run_and_guild_ledgers_are_bounded(self):
        talk = chat.RunTalk()
        for run_id in range(chat.SAID_SCOPES_KEEP + 10):
            talk._party_run(run_id, [], ())
        self.assertLessEqual(len(talk.said), chat.SAID_SCOPES_KEEP)
        for guild_id in range(chat.GUILD_SPOKE_KEEP + 10):
            talk._guild_event(
                {
                    "key": f"epic-{guild_id}",
                    "kind": "epic",
                    "guild": guild_id,
                    "age": chat.GUILD_DELAY_SECONDS + 1,
                    "who": "Og",
                    "entry": 2000,
                    "name": "Thrash Blade",
                    "quality": 4,
                    "level": 45,
                },
                {"Og": "Grug", "Ayla": "Ayla"},
                1000.0 + guild_id,
            )
        self.assertLessEqual(len(talk.guild_spoke), chat.GUILD_SPOKE_KEEP)
        self.assertLessEqual(len(talk.said), chat.SAID_SCOPES_KEEP)


if __name__ == "__main__":
    unittest.main()
