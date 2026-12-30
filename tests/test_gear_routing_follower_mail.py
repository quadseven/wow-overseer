"""Tests for roster-family mailbox check priority and follower leader-walk guard (#3745)."""

from __future__ import annotations

import ast
from pathlib import Path
import types
import unittest

import guildroute
import raidteams
import townslot

BRIDGE_PATH = Path(__file__).resolve().parent.parent / "bridge.py"
BRIDGE_SRC = BRIDGE_PATH.read_text(encoding="utf-8")


def _load_bridge_funcs(*names: str, env: dict):
    tree = ast.parse(BRIDGE_SRC)
    want = set(names)
    nodes = [
        n
        for n in ast.walk(tree)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in want
    ]
    ns = dict(env)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "bridge.py", "exec"), ns)
    return ns


class _FakeCur:
    def __init__(self, rows_by_call):
        self._rows_by_call = rows_by_call
        self._idx = 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params):
        self._last = (sql, params)

    def fetchall(self):
        out = self._rows_by_call[self._idx]
        self._idx += 1
        return out


class _FakeConn:
    def __init__(self, rows_by_call):
        self._cur = _FakeCur(rows_by_call)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def cursor(self):
        return self._cur


class FollowerLeaderWalkTests(unittest.TestCase):
    def _env(self, states, busy_rows=None, roster_rows=None):
        if roster_rows is None:
            roster_rows = [
                {"name": "LeaderA", "family": "FamA", "lead": 1},
                {"name": "FollowerA", "family": "FamA", "lead": 0},
                {"name": "LeaderB", "family": "FamB", "lead": 1},
                {"name": "FollowerB", "family": "FamB", "lead": 0},
            ]
        calls = []
        if busy_rows is not None:
            calls.append(busy_rows)
        calls.append(states)
        conn = _FakeConn(calls)
        return {
            "guildroute": guildroute,
            "raidteams": raidteams,
            "townslot": townslot,
            "pymysql": types.SimpleNamespace(
                err=types.SimpleNamespace(MySQLError=RuntimeError)
            ),
            "log": types.SimpleNamespace(
                warning=lambda *a, **k: None, exception=lambda *a, **k: None
            ),
            "_ROUTE_WALKER_SQL": "SELECT * FROM overseer_snapshot WHERE name IN (%s)",
            "_roster_cohort_rows": lambda: roster_rows,
            "_connect": lambda: conn,
            "_nearest_mailbox": lambda _n: {
                "guid": 100,
                "map_id": 0,
                "x": -6673.9,
                "y": -2174.3,
                "z": 240.0,
                "d2": 400.0,
            },
        }

    def test_idle_family_leader_walks_for_follower_upgrades(self):
        # Source: #3745 -- idle leader walks for a follower's waiting upgrade mail.
        states = [
            {
                "name": "LeaderB",
                "map_id": 0,
                "zone_id": 3,
                "pos_x": -6653.9,
                "pos_y": -2174.3,
                "pos_z": 240.0,
                "in_combat": 0,
            }
        ]
        busy_rows = [{"name": "LeaderB", "job": "quest", "travel_npc": ""}]
        ns = _load_bridge_funcs(
            "_busy_family_leaders",
            "_route_walkers",
            env=self._env(states, busy_rows=busy_rows),
        )
        walkers = ns["_route_walkers"](["FollowerB"], ["LeaderA", "FollowerA"])
        w = walkers["FollowerB"]
        self.assertEqual("LeaderB", w.name)
        self.assertEqual("", w.unwalkable)
        self.assertEqual("FamB", w.cohort)
        self.assertFalse(w.by_row)

    def test_busy_leader_on_town_errand_dungeon_or_raid_does_not_walk_for_follower(
        self,
    ):
        # Source: #3745 -- leader owned by town errand, dungeon, raid, or busy_leaders stays hands-off.
        states = [
            {
                "name": "FollowerB",
                "map_id": 0,
                "zone_id": 3,
                "pos_x": -6653.9,
                "pos_y": -2174.3,
                "pos_z": 240.0,
                "in_combat": 0,
            }
        ]
        for job, travel_npc in (
            ("quest", "vendor"),
            ("dungeon:dm", ""),
            ("raid:mc", ""),
            ("run:ubrs", ""),
        ):
            ns = _load_bridge_funcs(
                "_busy_family_leaders",
                "_route_walkers",
                env=self._env(
                    states,
                    busy_rows=[
                        {"name": "LeaderB", "job": job, "travel_npc": travel_npc}
                    ],
                ),
            )
            walkers = ns["_route_walkers"](["FollowerB"], ["LeaderA", "FollowerA"])
            w = walkers["FollowerB"]
            self.assertEqual("FollowerB", w.name)
            self.assertEqual(guildroute.NOT_LEADING, w.unwalkable)

    def test_busy_leaders_from_town_slot_blocks_follower_walk(self):
        states = [
            {
                "name": "FollowerB",
                "map_id": 0,
                "zone_id": 3,
                "pos_x": -6653.9,
                "pos_y": -2174.3,
                "pos_z": 240.0,
                "in_combat": 0,
            }
        ]
        busy_rows = [{"name": "LeaderB", "job": "quest", "travel_npc": ""}]
        ns = _load_bridge_funcs(
            "_busy_family_leaders",
            "_route_walkers",
            env=self._env(states, busy_rows=busy_rows),
        )
        walkers = ns["_route_walkers"](
            ["FollowerB"], ["LeaderA", "FollowerA"], busy_leaders=frozenset({"LeaderB"})
        )
        self.assertEqual(guildroute.NOT_LEADING, walkers["FollowerB"].unwalkable)

    def test_unreadable_roster_fails_closed_for_follower_walk(self):
        env = self._env(states=[])
        env["_connect"] = lambda: (_ for _ in ()).throw(OSError("db down"))
        ns = _load_bridge_funcs("_busy_family_leaders", env=env)
        self.assertEqual({"LeaderB"}, ns["_busy_family_leaders"](["LeaderB"]))

    def test_gear_routing_once_prioritizes_family_members_before_mailbox_cap(self):
        # Source: #3745 -- a family member past index 20 in report.routes is still
        # passed to _holders_at_mailbox ahead of the GUILD_ROUTE_MAILBOX_CHECKS cap.
        import asyncio

        checked = []

        async def _to_thread(fn, *a, **k):
            return fn(*a, **k)

        routes = [
            types.SimpleNamespace(
                holder="Outsider%02d" % i, wearer="Wearer%02d" % i, guid=i, item="Item"
            )
            for i in range(25)
        ] + [
            types.SimpleNamespace(
                holder="FollowerB", wearer="Wearer99", guid=99, item="Mantle"
            )
        ]
        positions = {
            r.holder: {"map_id": 0, "pos_x": 0.0, "pos_y": 0.0} for r in routes
        }

        ns = _load_bridge_funcs(
            "_gear_routing_once",
            env={
                "asyncio": types.SimpleNamespace(to_thread=_to_thread),
                "time": types.SimpleNamespace(time=lambda: 1000.0),
                "log": types.SimpleNamespace(info=lambda *a, **k: None),
                "_log_capped": lambda *a, **k: None,
                "_roster_names": lambda: ["LeaderB", "FollowerB"],
                "_read_gear_routing": lambda _f: ([], [], []),
                "gearroomwait": types.SimpleNamespace(
                    barred_wearers=lambda _w: (),
                    barred=lambda _w: frozenset(),
                    observe=lambda w, *a: (w, ()),
                ),
                "_handed_over_guids": lambda _h: frozenset(),
                "GEAR_HANDED_HOURS": 1,
                "_routing_report": lambda *a: types.SimpleNamespace(routes=routes),
                "gearroutingexec": types.SimpleNamespace(
                    members_to_read=lambda _r, _w: list(positions),
                    carried=lambda _g: frozenset(),
                    queued=lambda _s: frozenset(),
                    World=lambda **k: types.SimpleNamespace(**k),
                    execute=lambda *a, **k: types.SimpleNamespace(steps=()),
                    decision_lines=lambda _r: (),
                    DECISIONS=(),
                    summary=lambda _r: "ok",
                ),
                "_fetch_positions": lambda _w: positions,
                "_fetch_free_slots": lambda _w: {h: 1 for h in positions},
                "GUILD_ROUTE_MAILBOX_CHECKS": 20,
                "_holders_at_mailbox": lambda hs, _pos: checked.extend(hs) or set(),
                "_recent_route_keys": lambda _m: (),
                "GIVE_RETRY_MINUTES": 10,
                "_KEEP": types.SimpleNamespace(now=lambda: frozenset()),
                "_insert_route": lambda *a, **k: False,
                "GEAR_ROUTING_PER_PASS": 10,
                "_insert_room_step": lambda *a, **k: False,
                "GEAR_ROUTING_ROOM_WAIT_MINUTES": 30,
                "GEAR_ROUTING_WALKS": False,
            },
        )
        me = types.SimpleNamespace(
            _gear_room_waits={},
            _guild_mail_runs={},
            _gear_bank_requests=lambda *a, **k: asyncio.sleep(0, result=()),
            _gear_routing_freeables=lambda *a, **k: asyncio.sleep(0, result={}),
            _gear_fetch_pass=lambda *a, **k: asyncio.sleep(0),
        )
        asyncio.run(ns["_gear_routing_once"](me, fetch=False))
        self.assertEqual(20, len(checked))
        self.assertIn("FollowerB", checked)


if __name__ == "__main__":
    unittest.main()
