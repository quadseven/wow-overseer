"""Tests for roster-family mailbox check priority and follower leader-walk guard (#3745)."""

from __future__ import annotations

import ast
import asyncio
import math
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


def _snap(name, map_id=0, x=-6653.9, y=-2174.3, in_combat=0, health=1000):
    return {
        "name": name,
        "map_id": map_id,
        "zone_id": 3,
        "pos_x": x,
        "pos_y": y,
        "pos_z": 240.0,
        "in_combat": in_combat,
        "health": health,
    }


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
            "math": math,
            "guildroute": guildroute,
            "raidteams": raidteams,
            "townslot": townslot,
            "FOLLOWER_BESIDE_LEADER_YARDS": 100.0,
            "NOT_BESIDE_LEADER": "not beside its leader",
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

    def test_default_via_leader_false_preserves_main_contract_for_other_callers(self):
        # Source: #3745 -- without via_leader=True, a follower stays NOT_LEADING
        # and the primary family's own leader stays outside leader_of (as on main).
        states = [_snap("FollowerB"), _snap("LeaderA")]
        ns = _load_bridge_funcs(
            "_busy_family_leaders",
            "_holder_beside_leader",
            "_route_walkers",
            env=self._env(states),
        )
        walkers = ns["_route_walkers"](
            ["FollowerB", "LeaderA"], ["LeaderA", "FollowerA"]
        )
        self.assertEqual("FollowerB", walkers["FollowerB"].name)
        self.assertEqual(guildroute.NOT_LEADING, walkers["FollowerB"].unwalkable)
        self.assertEqual("LeaderA", walkers["LeaderA"].name)
        self.assertEqual(guildroute.NOT_LEADING, walkers["LeaderA"].unwalkable)

    def test_idle_family_leader_walks_for_follower_standing_beside_it(self):
        # Source: #3745 -- idle leader walks for a follower that is alive, out of
        # combat, on the same map, and within 100 yards of its leader.
        states = [
            _snap("LeaderB", map_id=0, x=-6653.9, y=-2174.3),
            _snap("FollowerB", map_id=0, x=-6640.0, y=-2170.0),
        ]
        busy_rows = [{"name": "LeaderB", "job": "quest", "travel_npc": ""}]
        ns = _load_bridge_funcs(
            "_busy_family_leaders",
            "_holder_beside_leader",
            "_route_walkers",
            env=self._env(states, busy_rows=busy_rows),
        )
        walkers = ns["_route_walkers"](
            ["FollowerB"], ["LeaderA", "FollowerA"], via_leader=True
        )
        w = walkers["FollowerB"]
        self.assertEqual("LeaderB", w.name)
        self.assertEqual("", w.unwalkable)
        self.assertEqual("FamB", w.cohort)
        self.assertFalse(w.by_row)

    def test_follower_not_beside_leader_refuses_with_not_beside_reason(self):
        # Source: #3745 -- far away on same map, different map, dead, or in combat
        # must not spend a leader walk; plan_mail_runs logs "is not beside its leader".
        cases = [
            (
                "far_same_map",
                _snap("LeaderB", map_id=0, x=1929.0, y=-2660.0),
                _snap("FollowerB", map_id=0, x=-6819.0, y=-2200.0),
            ),
            (
                "different_map",
                _snap("LeaderB", map_id=1, x=-6653.9, y=-2174.3),
                _snap("FollowerB", map_id=0, x=-6653.9, y=-2174.3),
            ),
            (
                "dead_holder",
                _snap("LeaderB", map_id=0, x=-6653.9, y=-2174.3),
                _snap("FollowerB", map_id=0, x=-6653.9, y=-2174.3, health=0),
            ),
            (
                "combat_holder",
                _snap("LeaderB", map_id=0, x=-6653.9, y=-2174.3),
                _snap("FollowerB", map_id=0, x=-6653.9, y=-2174.3, in_combat=1),
            ),
        ]
        route = types.SimpleNamespace(
            holder="FollowerB",
            taker="Wearer1",
            name="Green Mantle",
            guid=1234,
            gain=42,
            family=True,
            alternates=(),
        )
        for label, leader_snap, holder_snap in cases:
            with self.subTest(label):
                busy_rows = [{"name": "LeaderB", "job": "quest", "travel_npc": ""}]
                ns = _load_bridge_funcs(
                    "_busy_family_leaders",
                    "_holder_beside_leader",
                    "_route_walkers",
                    env=self._env([leader_snap, holder_snap], busy_rows=busy_rows),
                )
                walkers = ns["_route_walkers"](
                    ["FollowerB"], ["LeaderA", "FollowerA"], via_leader=True
                )
                w = walkers["FollowerB"]
                self.assertEqual("FollowerB", w.name)
                self.assertEqual("not beside its leader", w.unwalkable)
                plan = guildroute.plan_mail_runs(
                    [route], walkers, {}, 0, family_only=False
                )
                self.assertEqual((), plan.runs)
                self.assertTrue(
                    any("FollowerB is not beside its leader" in n for n in plan.notes),
                    plan.notes,
                )

    def test_busy_leader_on_town_errand_dungeon_or_raid_does_not_walk_for_follower(
        self,
    ):
        # Source: #3745 -- leader owned by town errand, dungeon, raid, or busy_leaders stays hands-off.
        states = [_snap("FollowerB")]
        for job, travel_npc in (
            ("quest", "vendor"),
            ("dungeon:dm", ""),
            ("raid:mc", ""),
            ("run:ubrs", ""),
        ):
            ns = _load_bridge_funcs(
                "_busy_family_leaders",
                "_holder_beside_leader",
                "_route_walkers",
                env=self._env(
                    states,
                    busy_rows=[
                        {"name": "LeaderB", "job": job, "travel_npc": travel_npc}
                    ],
                ),
            )
            walkers = ns["_route_walkers"](
                ["FollowerB"], ["LeaderA", "FollowerA"], via_leader=True
            )
            w = walkers["FollowerB"]
            self.assertEqual("FollowerB", w.name)
            self.assertEqual(guildroute.NOT_LEADING, w.unwalkable)

    def test_busy_leaders_from_town_slot_blocks_follower_walk(self):
        states = [_snap("FollowerB")]
        busy_rows = [{"name": "LeaderB", "job": "quest", "travel_npc": ""}]
        ns = _load_bridge_funcs(
            "_busy_family_leaders",
            "_holder_beside_leader",
            "_route_walkers",
            env=self._env(states, busy_rows=busy_rows),
        )
        walkers = ns["_route_walkers"](
            ["FollowerB"],
            ["LeaderA", "FollowerA"],
            busy_leaders=frozenset({"LeaderB"}),
            via_leader=True,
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
                "time": types.SimpleNamespace(
                    monotonic=lambda: 1000.0, time=lambda: 1000.0
                ),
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
                    fetchable=lambda _r, _p: [],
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

    def test_walk_route_holders_prioritizes_all_roster_cohorts_before_cap(self):
        # Source: #3745 -- a second-cohort follower (not in primary family `own`)
        # past index 20 in waiting routes still reaches _route_walkers with via_leader=True.
        seen_call = {}

        async def _to_thread(fn, *a, **k):
            return fn(*a, **k)

        def _fake_route_walkers(holders, family_names, row_walks, escort, **kw):
            seen_call["holders"] = list(holders)
            seen_call["family_names"] = list(family_names)
            seen_call["via_leader"] = kw.get("via_leader")
            return {}

        waiting = [
            types.SimpleNamespace(holder="Outsider%02d" % i) for i in range(25)
        ] + [types.SimpleNamespace(holder="FollowerB")]
        ns = _load_bridge_funcs(
            "_walk_route_holders",
            env={
                "asyncio": types.SimpleNamespace(to_thread=_to_thread),
                "time": types.SimpleNamespace(monotonic=lambda: 100.0),
                "guildroute": types.SimpleNamespace(
                    MAIL_RUNS_PER_DAY=10,
                    DAY_SECONDS=86400,
                    live_runs=lambda runs, _now: dict(runs),
                    runs_today=lambda _starts, _now, posted: posted,
                    plan_mail_runs=lambda *a, **k: types.SimpleNamespace(
                        runs=(), notes=()
                    ),
                ),
                "GUILD_ROUTE_MAILBOX_CHECKS": 20,
                "_route_walkers": _fake_route_walkers,
                "_route_walks_today": lambda: 0,
                "_log_capped": lambda *a, **k: None,
            },
        )
        me = types.SimpleNamespace(
            _guild_mail_runs={},
            _guild_mail_run_starts=[],
            _mail_walk_unsupported_until=0.0,
        )
        asyncio.run(
            ns["_walk_route_holders"](
                me,
                waiting,
                ["LeaderA", "FollowerA"],
                priority_names=["LeaderA", "FollowerA", "LeaderB", "FollowerB"],
                via_leader=True,
            )
        )
        self.assertEqual(20, len(seen_call["holders"]))
        self.assertIn("FollowerB", seen_call["holders"])
        self.assertTrue(seen_call["via_leader"])


if __name__ == "__main__":
    unittest.main()
