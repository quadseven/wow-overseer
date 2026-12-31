"""Quester destroy/sell steps and craft-trip evaluation run off the event loop.

OFF THE LOOP. In `bridge.py`:
- `_quester_once` calls `questers.destroy_step` and `questers.sell_step` with
  `_quester_destroy_guard` and `_quester_sale_guard`, which invoke
  `_loot_policy_blocks` (blocking pymysql reads) per candidate carried stack.
- `_craft_trip_facts` calls `self._craft_trip_step`, which runs synchronous
  pymysql reads via `_craft_trip_known` and `_craft_trip_bags`.

Both call sites must dispatch through `asyncio.to_thread` so blocking database
queries cannot freeze the shared asyncio event loop.
"""

import ast
import asyncio
import pathlib
import threading
import time
import types
import unittest
from unittest import mock

import keep
import questers
from test_craft_trip_runner import KEY, _Bridge, fam, patch_reads
from test_questers_bridge import Pass, bridge
from test_questers_sell import (
    ARMOR,
    GREY,
    QUEST,
    TRADE_GOODS,
    item_facts,
    quester,
    stack,
    worn,
)

BRIDGE = pathlib.Path(__file__).resolve().parent.parent / "bridge.py"
SOURCE = BRIDGE.read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)

LEFTOVER = stack(10, 700, QUEST, price=0, quest_needed=False)
HELD_CLOTH = stack(22, 602, TRADE_GOODS, subclass=5, price=100, count=20)


def _function(name):
    (node,) = [
        n
        for n in ast.walk(TREE)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name
    ]
    return node


def _is_to_thread(call):
    func = call.func
    return (
        isinstance(func, ast.Attribute)
        and func.attr == "to_thread"
        and isinstance(func.value, ast.Name)
        and func.value.id == "asyncio"
    )


def _is_attr(expr, obj_name, attr_name):
    return (
        isinstance(expr, ast.Attribute)
        and expr.attr == attr_name
        and isinstance(expr.value, ast.Name)
        and expr.value.id == obj_name
    )


def _dispatches_attr(node, obj_name, attr_name):
    """(to_thread dispatches of `obj.attr`, direct calls of `obj.attr`)."""
    threaded, direct = 0, 0
    for child in ast.walk(node):
        if not isinstance(child, ast.Call):
            continue
        if _is_to_thread(child):
            first = child.args[0] if child.args else None
            if _is_attr(first, obj_name, attr_name):
                threaded += 1
        elif _is_attr(child.func, obj_name, attr_name):
            direct += 1
    return threaded, direct


async def _measure_loop_lag(coro, tick_interval=0.01):
    """Run `coro` alongside a 10ms heartbeat and return (result, ticks, max_lag)."""
    done = asyncio.Event()
    stamps = []

    async def heartbeat():
        stamps.append(time.perf_counter())
        while not done.is_set():
            await asyncio.sleep(tick_interval)
            stamps.append(time.perf_counter())

    ticker = asyncio.create_task(heartbeat())
    await asyncio.sleep(0)
    try:
        result = await coro
    finally:
        done.set()
        await ticker

    lags = [
        max(0.0, (stamps[i] - stamps[i - 1]) - tick_interval)
        for i in range(1, len(stamps))
    ]
    max_lag = max(lags) if lags else 0.0
    return result, len(stamps), max_lag


def _run_quester_once_with_delay(
    carried, delay_s, facts=None, now=1234.0, *, probe=None
):
    member = quester(level=2, x=0.0, free_slots=0)
    run = Pass([member])
    by_guid = facts if facts is not None else {c.guid: item_facts(c) for c in carried}
    calls = []

    def bags(_names):
        return {member.name: tuple(carried)}, {member.name: worn()}, ()

    def slow_epic_facts(guids):
        calls.append(tuple(guids))
        if probe is not None:
            probe(loop)
        time.sleep(delay_s)
        return [by_guid[int(g)] for g in guids if int(g) in by_guid]

    with (
        mock.patch.multiple(
            bridge,
            _quester_memos=lambda: (run.clock, run.broken),
            _quester_memos_write=run._write_memos,
            _quester_judged=lambda: dict(run.judged),
            _quester_judged_write=run._write_judged,
            _quester_catalogue=lambda: run.cat,
            _fetch_quester_facts=run._facts,
            _crossings_open=lambda: None,
            _crossings_held=dict,
            _fetch_quester_death_facts=run._death_facts,
            _active_guild_run_names=list,
            _roster_aims=run._roster_aims,
            _record_quest_broken=lambda b: run.recorded.append(b) or True,
            _share_family_quests=lambda *a: run.shared.append(a),
            _retry_rows=lambda _holder, _source: list(run.retry_rows),
            _death_avoid_memos=lambda: dict(run.avoid_memos),
            _quester_freed_quests=lambda: frozenset(),
            _quester_floor_relief=run.relief,
            _memo_upsert=run._avoid_upsert,
            _memo_delete=run._avoid_delete,
            _fetch_quester_bags=bags,
            _KEEP=types.SimpleNamespace(now=lambda: keep.Reservations()),
            _fetch_epic_facts=slow_epic_facts,
            _guild_classes=lambda: frozenset({5}),
            _rare_wanted_by=lambda _holder, _item: (),
            _quester_bank_plan=lambda _m, _cap: None,
        ),
        mock.patch.object(bridge.time, "time", return_value=now),
    ):
        with asyncio.Runner() as runner:
            loop = runner.get_loop()
            _, ticks, max_lag = runner.run(
                _measure_loop_lag(bridge.Bridge._quester_once(run.self))
            )
    return run, calls, ticks, max_lag


def _run_craft_trip_facts_with_delay(
    reagent_delay_s, cast_delay_s=0.0, proof_delay_s=0.0, per_entry_delay_s=0.0
):
    this = _Bridge()
    patched, _nap = patch_reads(this)
    queries = {"cast": 0, "proofs": 0, "reagent_entries": 0}

    def slow_cast_history(names, spells):
        queries["cast"] += 1
        if cast_delay_s:
            time.sleep(cast_delay_s)
        return [{"name": n, "spell": s} for n in names for s in sorted(this.known_read)]

    def slow_learn_proofs(_name, _items):
        queries["proofs"] += 1
        if proof_delay_s:
            time.sleep(proof_delay_s)
        return []

    def slow_reagent_stock(pairs):
        if reagent_delay_s:
            time.sleep(reagent_delay_s)
        out = {}
        for name, entry in pairs or []:
            queries["reagent_entries"] += 1
            if per_entry_delay_s:
                time.sleep(per_entry_delay_s)
            out[(name, entry)] = (this.bags_read.get(entry, 0), 0, 0)
        return out

    with (
        patched,
        mock.patch.multiple(
            bridge,
            _fetch_cast_history=slow_cast_history,
            _fetch_trip_learn_proofs=slow_learn_proofs,
            _fetch_reagent_stock=slow_reagent_stock,
        ),
    ):
        bridge._TRADE_TURN.clear()
        bridge._TRADE_TURN.add(KEY)
        try:
            result, ticks, max_lag = asyncio.run(
                _measure_loop_lag(this._craft_trip_facts(KEY, fam()))
            )
        finally:
            bridge._TRADE_TURN.clear()
    return result, queries, ticks, max_lag


class OffTheLoopAstTest(unittest.TestCase):
    def test_quester_once_dispatches_destroy_and_sell_steps_in_threads(self):
        fn = _function("_quester_once")
        self.assertEqual(_dispatches_attr(fn, "questers", "destroy_step"), (1, 0))
        self.assertEqual(_dispatches_attr(fn, "questers", "sell_step"), (1, 0))

    def test_craft_trip_facts_dispatches_craft_trip_step_in_a_thread(self):
        fn = _function("_craft_trip_facts")
        self.assertEqual(_dispatches_attr(fn, "self", "_craft_trip_step"), (1, 0))

    def test_no_async_function_calls_targets_on_the_loop(self):
        targets = (
            ("questers", "destroy_step"),
            ("questers", "sell_step"),
            ("self", "_craft_trip_step"),
        )
        for node in ast.walk(TREE):
            if not isinstance(node, ast.AsyncFunctionDef):
                continue
            for obj_name, attr_name in targets:
                self.assertEqual(
                    _dispatches_attr(node, obj_name, attr_name)[1],
                    0,
                    "%s.%s called directly in %s" % (obj_name, attr_name, node.name),
                )


class OffTheLoopRuntimeTest(unittest.TestCase):
    def test_quester_once_sell_step_does_not_block_event_loop(self):
        run, calls, ticks, max_lag = _run_quester_once_with_delay((GREY,), 0.15)
        self.assertEqual(len(calls), 1)
        self.assertGreaterEqual(ticks, 5)
        self.assertLess(max_lag, 0.08)
        self.assertEqual(run.started[0].action, questers.SELL_ACTION)

    def test_quester_once_destroy_step_does_not_block_event_loop(self):
        # Ask the loop to acknowledge the query while the worker is blocked.
        # A gap in wall-clock samples can also mean the runner was descheduled.
        loop_thread = threading.get_ident()
        acknowledged = threading.Event()

        def probe(loop):
            self.assertNotEqual(threading.get_ident(), loop_thread)
            loop.call_soon_threadsafe(acknowledged.set)
            self.assertTrue(acknowledged.wait(timeout=10), "loop stalled during query")

        run, calls, _, _ = _run_quester_once_with_delay((LEFTOVER,), 0, probe=probe)
        self.assertEqual(len(calls), 1)
        self.assertTrue(acknowledged.is_set())
        self.assertEqual(run.started[0].action, questers.DESTROY_ACTION)

    def test_quester_once_refused_sale_updates_unsold_on_event_loop(self):
        before = time.monotonic()
        facts = {HELD_CLOTH.guid: item_facts(HELD_CLOTH, quest_needed=1)}
        run, calls, ticks, max_lag = _run_quester_once_with_delay(
            (HELD_CLOTH,), 0.15, facts=facts
        )
        after = time.monotonic()
        self.assertEqual(len(calls), 1)
        self.assertGreaterEqual(ticks, 5)
        self.assertLess(max_lag, 0.08)
        recorded = run.self._quester_unsold.get("Mirra")
        self.assertIsNotNone(recorded)
        self.assertGreaterEqual(recorded, before)
        self.assertLessEqual(recorded, after)

    def test_craft_trip_facts_does_not_block_event_loop(self):
        result, queries, ticks, max_lag = _run_craft_trip_facts_with_delay(
            reagent_delay_s=0.15
        )
        self.assertIsNotNone(result)
        self.assertGreater(queries["reagent_entries"], 0)
        self.assertGreaterEqual(ticks, 5)
        self.assertLess(max_lag, 0.08)

    def test_benchmark_quester_and_craft_trip_stall_stays_low(self):
        five_stacks = tuple(
            stack(100 + i, 800 + i, ARMOR, quality=0, price=10 + i) for i in range(5)
        )
        _run, calls, q_ticks, q_lag = _run_quester_once_with_delay(five_stacks, 0.05)
        self.assertEqual(len(calls), 5)
        self.assertGreaterEqual(q_ticks, 10)
        self.assertLess(q_lag, 0.05)

        result, queries, c_ticks, c_lag = _run_craft_trip_facts_with_delay(
            reagent_delay_s=0.0,
            cast_delay_s=0.02,
            proof_delay_s=0.02,
            per_entry_delay_s=0.02,
        )
        self.assertIsNotNone(result)
        self.assertEqual(queries["cast"], 1)
        self.assertEqual(queries["proofs"], 1)
        self.assertGreaterEqual(queries["reagent_entries"], 13)
        self.assertGreaterEqual(c_ticks, 10)
        self.assertLess(c_lag, 0.05)


if __name__ == "__main__":
    unittest.main()
