"""Tests for sale-walk transient retry, fair sale turn order, due-seat floor,
and in-combat equip skip (#1813)."""

from __future__ import annotations

import ast
import asyncio
from dataclasses import replace
import json
from pathlib import Path
import types
import unittest

import guildjobs
import itemplan
from test_guildjobs import member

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


def _sale_item(guid: int) -> guildjobs.Carried:
    return guildjobs.Carried(
        guid=guid, entry=1000 + guid, name="Vendor Item %d" % guid, sell_price=500
    )


def _raider(name: str, free: int = 2, plan_sales=(), plan_destroy=(), guild="GuildA"):
    carried = tuple(plan_sales) + tuple(plan_destroy)
    return member(
        name,
        role=guildjobs.RAIDER,
        guild=guild,
        level=60,
        alive=True,
        free_slots=free,
        carried=carried,
        plan_sales=tuple(plan_sales),
        plan_destroy=tuple(plan_destroy),
    )


class SaleWalkTransientRetryTests(unittest.TestCase):
    def test_sale_walk_actions_waive_passing_reasons_in_retry_gate(self):
        # Source: #1813 -- combat, flight, and realm-full refusals on sale walks
        # must not trip retrygate backoff for hours.
        for action in ("sell-walk", "seat-sell-walk", "room-walk"):
            source = guildjobs.source_for(action, "Alpha")
            self.assertEqual(
                guildjobs.PASSING_SALE_REASONS, guildjobs.retry_passing(source)
            )
            for reason in (
                "character is in combat",
                "character is on a flight path",
                "the realm has as many far walks under way as it allows",
            ):
                rows = [
                    {
                        "source": source,
                        "command": "walk-to-vendor any max:20000",
                        "status": "error",
                        "result": json.dumps({"reason": reason}),
                        "age": age,
                    }
                    for age in (1, 3, 5, 7, 9)
                ]
                self.assertIsNone(
                    guildjobs.retry_hold(source, "walk-to-vendor any max:20000", rows),
                    "%s + %s" % (action, reason),
                )

    def test_sell_seat_sell_and_room_use_ten_minute_transient_wait(self):
        # Source: #1813 -- combat/flight/cap refusal cools for 10m, not 20m or 120m.
        m = _raider("Alpha", free=0)
        for action in ("sell", guildjobs.SEAT_SELL_ACTION, "room"):
            for reason in (
                "character is in combat",
                "character is on a flight path",
                "the realm has as many far walks under way as it allows",
            ):
                recent_9 = (
                    guildjobs.Recent(
                        "Alpha",
                        action,
                        9,
                        status="error",
                        walk=True,
                        refusal=reason,
                        reason=reason,
                        command="walk-to-vendor any max:20000",
                    ),
                )
                recent_10 = (
                    guildjobs.Recent(
                        "Alpha",
                        action,
                        10,
                        status="error",
                        walk=True,
                        refusal=reason,
                        reason=reason,
                        command="walk-to-vendor any max:20000",
                    ),
                )
                self.assertTrue(guildjobs._cooling(m, action, recent_9))
                self.assertFalse(guildjobs._cooling(m, action, recent_10))


class FairSaleOrderAndDueFloorTests(unittest.TestCase):
    def test_seat_bag_floor_matches_itemplan_bag_floor(self):
        self.assertEqual(guildjobs.SEAT_BAG_FLOOR, itemplan.BAG_FLOOR)

    def test_longest_since_arrived_sale_goes_first_regardless_of_name(self):
        # Source: #1813 -- S-Z seats are never starved behind A-F seats that
        # already arrived at a vendor more recently.
        sales = (_sale_item(1), _sale_item(2), _sale_item(3))
        early = [
            _raider(n, free=0, plan_sales=sales)
            for n in ("Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot")
        ]
        late_never = _raider("Zeta", free=0, plan_sales=sales)
        recent = [
            guildjobs.Recent(m.name, guildjobs.SEAT_SELL_ACTION, 30, status="applied")
            for m in early
        ]
        result = guildjobs.plan(early + [late_never], recent=recent)
        holders = [
            s.holder for s in result.steps if s.action == guildjobs.SEAT_SELL_ACTION
        ]
        self.assertEqual(6, len(holders))
        self.assertEqual("Zeta", holders[0])

    def test_refused_sale_walk_does_not_reset_arrived_sale_turn_order(self):
        # Source: #1813 -- a refused sale walk does not count as ARRIVED, so
        # Zeta stays ahead of Alpha-Foxtrot whose sales arrived 30m ago.
        sales = (_sale_item(1), _sale_item(2), _sale_item(3))
        early = [
            _raider(n, free=0, plan_sales=sales)
            for n in ("Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot")
        ]
        zeta = _raider("Zeta", free=0, plan_sales=sales)
        recent = [
            guildjobs.Recent(m.name, guildjobs.SEAT_SELL_ACTION, 30, status="applied")
            for m in early
        ] + [
            guildjobs.Recent(
                "Zeta",
                guildjobs.SEAT_SELL_ACTION,
                15,
                status="error",
                walk=True,
                refusal="character is in combat",
                reason="character is in combat",
            )
        ]
        result = guildjobs.plan(early + [zeta], recent=recent)
        holders = [
            s.holder for s in result.steps if s.action == guildjobs.SEAT_SELL_ACTION
        ]
        self.assertEqual("Zeta", holders[0])

    def test_seat_under_bag_floor_with_three_planned_sales_counts_as_due(self):
        # Source: #1813 -- free < BAG_FLOOR (8) with >= 3 planned sales reserves
        # one of the six turns ahead of non-due seats, just like free == 0.
        filler = [
            _raider(
                "Seat%d" % i,
                free=2,
                plan_destroy=(
                    guildjobs.Carried(guid=10 + i, entry=2000 + i, name="Trash"),
                ),
            )
            for i in range(6)
        ]
        due_three = _raider(
            "Zeta", free=1, plan_sales=(_sale_item(1), _sale_item(2), _sale_item(3))
        )
        result = guildjobs.plan(filler + [due_three])
        holders = [
            s.holder for s in result.steps if s.action in guildjobs.SEAT_BAG_ACTIONS
        ]
        self.assertIn("Zeta", holders)
        self.assertEqual(6, len(holders))

        # Under floor with only 2 planned sales does NOT reserve a slot ahead of 6 fillers.
        only_two = replace(due_three, plan_sales=(_sale_item(1), _sale_item(2)))
        result_two = guildjobs.plan(filler + [only_two])
        holders_two = [
            s.holder for s in result_two.steps if s.action in guildjobs.SEAT_BAG_ACTIONS
        ]
        self.assertNotIn("Zeta", holders_two)

        # At BAG_FLOOR (8) with 3 planned sales does NOT reserve a slot.
        at_floor = replace(due_three, free_slots=guildjobs.SEAT_BAG_FLOOR)
        result_floor = guildjobs.plan(filler + [at_floor])
        holders_floor = [
            s.holder
            for s in result_floor.steps
            if s.action in guildjobs.SEAT_BAG_ACTIONS
        ]
        self.assertNotIn("Zeta", holders_floor)


class EquipSkipsInCombatTests(unittest.TestCase):
    def test_in_combat_of_reads_combat_snapshot_and_handles_missing_column(self):
        class _Cur:
            def __init__(self, rows, err=None):
                self._rows = rows
                self._err = err

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def execute(self, sql, params):
                self.sql = sql
                self.params = params
                if self._err:
                    raise self._err

            def fetchall(self):
                return self._rows

        class _Conn:
            def __init__(self, cur):
                self._cur = cur

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def cursor(self):
                return self._cur

        class _MySQLError(Exception):
            pass

        cur = _Cur([{"name": "Fighter"}])
        ns = _load_bridge_funcs(
            "_in_combat_of",
            env={
                "_connect": lambda: _Conn(cur),
                "pymysql": types.SimpleNamespace(
                    err=types.SimpleNamespace(MySQLError=_MySQLError)
                ),
            },
        )
        self.assertEqual({"Fighter"}, ns["_in_combat_of"](["Fighter", "Calm"]))
        self.assertIn("in_combat", cur.sql)

        cur_err = _Cur([], err=_MySQLError(1054, "Unknown column"))
        ns_err = _load_bridge_funcs(
            "_in_combat_of",
            env={
                "_connect": lambda: _Conn(cur_err),
                "pymysql": types.SimpleNamespace(
                    err=types.SimpleNamespace(MySQLError=_MySQLError)
                ),
            },
        )
        self.assertEqual(set(), ns_err["_in_combat_of"](["Fighter"]))

    def test_equip_upgrades_and_guild_equip_once_exclude_in_combat_holders(self):
        # Source: #1813 -- characters in combat are left out of _equip_upgrades
        # and _guild_equip_once so InventoryResult 60 is not spammed every pass.
        written = []

        async def _to_thread(fn, *a, **k):
            return fn(*a, **k)

        async def _write_equips(wanted, current, **kw):
            written.append(([e.holder for e in wanted], kw))

        equip_fighter = types.SimpleNamespace(
            holder="Fighter", entry=13129, name="Helm"
        )
        equip_calm = types.SimpleNamespace(holder="Calm", entry=13130, name="Boots")

        ns = _load_bridge_funcs(
            "_equip_upgrades",
            "_guild_equip_once",
            env={
                "asyncio": types.SimpleNamespace(to_thread=_to_thread),
                "pymysql": types.SimpleNamespace(
                    err=types.SimpleNamespace(MySQLError=RuntimeError)
                ),
                "log": types.SimpleNamespace(
                    info=lambda *a, **k: None, warning=lambda *a, **k: None
                ),
                "EQUIP_MEMORY_HOURS": 24,
                "EQUIP_TRY_WINDOW_HOURS": 4,
                "OWNER_KEEPS": frozenset(),
                "item_plan": types.SimpleNamespace(OPEN_STATUSES=frozenset()),
                "equipscore": types.SimpleNamespace(DRIVE_WEAR="wear"),
                "weaponskill": types.SimpleNamespace(
                    reopen_equip_attempts=lambda h, t, g: (h, 0)
                ),
                "bag_pressure": types.SimpleNamespace(
                    since_level_change=lambda h, c: h,
                    equip_entry=lambda cmd: 0,
                    holder_equips=lambda *a, **k: (equip_fighter, equip_calm),
                    jev_equips=lambda w, *a, **k: w,
                    guild_equips=lambda *a, **k: (equip_fighter, equip_calm),
                ),
                "_equip_history": lambda *a: [],
                "_weapon_skill_changes": lambda _n: {},
                "_level_changes": lambda _n: {},
                "_fetch_enabled_roster_names": lambda: set(),
                "_drive_verdicts": lambda _n: {},
                "_in_world_of": lambda _n: {"Fighter", "Calm"},
                "_in_combat_of": lambda _n: {"Fighter"},
                "_names_of": lambda _c: ["Lead"],
                "_fetch_guild_roster": lambda _n: [
                    types.SimpleNamespace(name="Lead", online=True),
                    types.SimpleNamespace(name="Fighter", online=True),
                    types.SimpleNamespace(name="Calm", online=True),
                ],
                "_fetch_surplus_gear": lambda _m: [],
                "_fetch_family_equipped": lambda _m: [],
                "_fetch_shield_tanks": lambda _m: frozenset(),
            },
        )

        async def _scored(wanted, *a, **k):
            return wanted

        me = types.SimpleNamespace(
            _equip_reported=set(),
            _scored_equips=_scored,
            _write_equips=_write_equips,
        )
        asyncio.run(ns["_equip_upgrades"](me, [], [], ["Fighter", "Calm"]))
        asyncio.run(ns["_guild_equip_once"](me))
        self.assertEqual(2, len(written))
        self.assertEqual(["Calm"], written[0][0])
        self.assertEqual(["Calm"], written[1][0])


if __name__ == "__main__":
    unittest.main()
