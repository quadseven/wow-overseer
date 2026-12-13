"""The watch wall words an Idle member as the roster does (#2192)."""

import pathlib
import sys
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

    import watchwall
    from apiv2 import members
    import realmread
    from test_idle_reread_leader import session
    from test_members_v2 import FakeConn
    from test_roster_idle_reading import NOW, HOUR, roster, rules

MEMBER = {"name": "Grug", "present": True, "broadcast_url": "x", "playable": True}


def reread(name, now):
    return dict(now, doing="Stalled", line="Stalled.", seen=name)


class TheWallReread(unittest.TestCase):
    def test_a_reread_changes_an_idle_tile(self):
        wall = watchwall.build_wall([MEMBER], facts={}, reread=reread)
        self.assertEqual(wall["tiles"][0]["now"]["doing"], "Stalled")
        self.assertEqual(wall["tiles"][0]["now"]["seen"], "Grug")

    def test_no_reread_leaves_the_composed_sentence(self):
        wall = watchwall.build_wall([MEMBER], facts={})
        self.assertEqual(wall["tiles"][0]["now"]["doing"], "Idle")

    def test_heads_pass_the_reread_to_the_wall(self):
        built = [("a", {"members": [MEMBER]})]
        got = watchwall.build_heads(built, facts={}, reread=reread)
        self.assertEqual(got["wall"]["tiles"][0]["now"]["doing"], "Stalled")

    def test_the_wall_and_the_banner_word_a_moved_member_the_same(self):
        facts = {}
        with session(30) as rd:
            composed = watchwall.nowstatus.compose(MEMBER, {})
            banner = members.reread_idle(rd, "Grug", composed)
            wall = watchwall.build_wall(
                [MEMBER],
                facts=facts,
                reread=lambda name, now: members.reread_idle(rd, name, now),
            )
        self.assertNotEqual(banner["doing"], "Idle")
        self.assertEqual(wall["tiles"][0]["now"], banner)

    def test_the_roster_the_banner_and_the_wall_word_a_moved_member_the_same(self):
        levelled = [("Reed", NOW - 30 * HOUR)]
        by, _ = roster(levelled=levelled)
        member = dict(MEMBER, name="Reed")
        with realmread.Session(lambda: FakeConn(rules(levelled=levelled), [])) as rd:

            def reread(name, now):
                return members.reread_idle(rd, name, now)

            composed = watchwall.nowstatus.compose(member, {})
            banner = reread("Reed", composed)
            wall = watchwall.build_wall([member], facts={}, reread=reread)
        tile = wall["tiles"][0]["now"]
        self.assertEqual(tile, banner)
        for key in ("doing", "stalled_s"):
            self.assertEqual(by["Reed"][key], banner[key])
            self.assertEqual(by["Reed"][key], tile[key])

    def test_the_map_server_words_a_moved_member_as_the_banner_does(self):
        with stub_modules(pymysql=PYMYSQL):
            import map_server
        with session(30) as rd:
            composed = watchwall.nowstatus.compose(
                {"present": False, "condition": "ok", "combat": False, "life": None},
                None,
                None,
            )
            banner = members.reread_idle(rd, "Grug", composed)
        rules = [
            (("FROM characters",), [{"name": "Grug", "level": 30}]),
            (("overseer_level",), []),
            (("UNIX_TIMESTAMP() AS now_at",), [{"now_at": 1_800_000_000}]),
        ]
        with (
            mock.patch.object(map_server, "fetch_now_facts", lambda names: {}),
            mock.patch.object(map_server.v2_presence, "of", lambda rd, names: {}),
            mock.patch.object(map_server, "_connect", lambda: FakeConn(rules, [])),
        ):
            served = map_server._leader_now("Grug")
        self.assertNotEqual(banner["doing"], "Idle")
        self.assertEqual(served, banner)


class TheWallSharedSession(unittest.TestCase):
    """_wall reuses ctx.read across all reads and degrades on schema gaps."""

    def _rules(
        self, *, missing_intent=False, missing_steps=False, missing_roster=False
    ):
        with stub_modules(pymysql=PYMYSQL):
            import map_server

        def fail_1146(_params):
            raise map_server.pymysql.err.ProgrammingError(1146, "table missing")

        return [
            (
                ("SELECT name, family, `lead` FROM overseer_roster",),
                [{"name": "Grug", "family": "Grug", "lead": 1}],
            ),
            (
                ("FROM overseer_roster",),
                fail_1146
                if missing_roster
                else [
                    {
                        "name": "Grug",
                        "family": "Grug",
                        "lead": 1,
                        "enabled": 1,
                        "job": "",
                        "travel_npc": "",
                        "learn_skill": "",
                        "dungeon_runs_wanted": 0,
                        "dungeon_runs_done": 0,
                    }
                ],
            ),
            (
                ("FROM overseer_snapshot",),
                [
                    {
                        "guid": 1,
                        "name": "Grug",
                        "level": 30,
                        "race": 1,
                        "class": 1,
                        "health": 100,
                        "max_health": 100,
                        "in_combat": 0,
                        "is_bot": 1,
                        "group_leader": 1,
                        "map_id": 0,
                        "zone_id": 12,
                        "pos_x": 0.0,
                        "pos_y": 0.0,
                        "age_seconds": 1,
                    }
                ],
            ),
            (
                ("SELECT name, class, race FROM characters",),
                [{"name": "Grug", "class": 1, "race": 1}],
            ),
            (
                ("FROM characters",),
                [{"name": "Grug", "level": 30}],
            ),
            (
                ("FROM overseer_family_intent",),
                fail_1146 if missing_intent else [],
            ),
            (
                ("overseer_steps",),
                fail_1146 if missing_steps else [],
            ),
            (("FROM overseer_level",), []),
            (("FROM overseer_guild_run",), []),
            (("FROM overseer_command",), []),
            (("FROM overseer_bridge_memo",), []),
            (("UNIX_TIMESTAMP() AS now_at",), [{"now_at": 1_800_000_000}]),
        ]

    def _call_wall(self, rules, *, with_ctx=True):
        with stub_modules(pymysql=PYMYSQL):
            import families as families_mod
            import map_server
            from apiv2._context import Context

        connects = []
        sql_log = []

        def connect():
            connects.append(1)
            return FakeConn(rules, sql_log)

        fams = families_mod.Families(
            families_mod.SqlStore(connect), fallback=lambda: []
        )
        with (
            mock.patch.object(map_server, "_connect", connect),
            mock.patch.object(map_server, "FAMILIES", fams),
            mock.patch.object(map_server, "_with_client_state", lambda rows: None),
        ):
            with fams.request():
                if with_ctx:
                    with realmread.Session(connect) as rd:
                        ctx = Context(read=rd, server=map_server, families=fams)
                        code, payload = map_server.Handler._wall.__wrapped__({}, ctx)
                else:
                    code, payload = map_server.Handler._wall.__wrapped__({}, None)
        return code, payload, len(connects)

    def test_wall_shares_ctx_read_and_opens_at_most_two_connections(self):
        rules = self._rules()
        code_shared, payload_shared, shared_conns = self._call_wall(
            rules, with_ctx=True
        )
        code_direct, payload_direct, direct_conns = self._call_wall(
            rules, with_ctx=False
        )
        self.assertEqual(code_shared, 200)
        self.assertEqual(code_direct, 200)
        self.assertLessEqual(shared_conns, 2)
        self.assertGreater(direct_conns, shared_conns)
        self.assertEqual(payload_shared, payload_direct)

    def test_wall_degrades_identically_on_missing_intent_or_steps_table(self):
        for flag in ("missing_intent", "missing_steps"):
            with self.subTest(flag=flag):
                rules = self._rules(**{flag: True})
                code_shared, payload_shared, shared_conns = self._call_wall(
                    rules, with_ctx=True
                )
                code_direct, payload_direct, _ = self._call_wall(rules, with_ctx=False)
                self.assertEqual(code_shared, 200)
                self.assertEqual(code_direct, 200)
                self.assertLessEqual(shared_conns, 2)
                self.assertEqual(payload_shared, payload_direct)

    def test_wall_catches_gap_when_roster_table_is_missing_in_now_facts(self):
        with stub_modules(pymysql=PYMYSQL):
            import map_server

        rules = self._rules(missing_roster=True)
        with self.assertLogs(map_server.log, "ERROR") as logs:
            code, payload, shared_conns = self._call_wall(rules, with_ctx=True)
        self.assertEqual(code, 200)
        self.assertLessEqual(shared_conns, 2)
        self.assertIn("wall status feed failed", logs.output[0])
        self.assertIn("wall", payload)


if __name__ == "__main__":
    unittest.main()
