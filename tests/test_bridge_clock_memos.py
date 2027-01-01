"""The vendor, banker and borrowed-lead clocks survive a bridge restart (#817).

Each bounds a stall, and each was in memory only, so every deploy counted a
stuck trip or a borrowed lead from zero; with deploys closer together than
the bound, the give-up never fired. `bridge._ClockMemo` keeps them in the
bridge memo store. These tests run its real source against a fake store and a
fake clock whose monotonic time starts over at the restart, as a new process's
does, while wall time carries on.
"""

import ast
import json
import logging
import pathlib
import re
import types
import unittest

import asyncio
import dataclasses

import attunestep
import bank
import campaignqueue
import craft_rhythm
import guildpost
import guildroute
import guildrun
import hydraxian
import jev_movement
import townerrand
import tradechoice
import vendor_stall


SOURCE = (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text()
TREE = ast.parse(SOURCE)

LEADER = "Leader"
NAMES = ("Leader", "Member")


class Clock:
    """Wall time that carries on, monotonic time that a restart starts over."""

    def __init__(self, wall=1_000_000.0, boot=50.0):
        self.wall, self.base = wall, wall - boot

    def time(self):
        return self.wall

    def monotonic(self):
        return self.wall - self.base

    def tick(self, seconds):
        self.wall += seconds

    def restart(self, down_seconds, boot=3.0):
        self.wall += down_seconds
        self.base = self.wall - boot


class Store:
    """overseer_bridge_memo, as _memo_upsert, _memo_read and _memo_delete see it."""

    def __init__(self):
        self.rows, self.writes, self.deletes = {}, [], []

    def upsert(self, kind, subject, value, since, expires):
        # The real store keeps the value as JSON.
        self.rows[kind, subject] = (json.loads(json.dumps(value)), since)
        self.writes.append((kind, subject, since, expires))

    def read(self, kind):
        return {s: v for (k, s), v in self.rows.items() if k == kind}

    def delete(self, kind, subject):
        self.rows.pop((kind, subject), None)
        self.deletes.append((kind, subject))


def _bridge_nodes(*names):
    return [n for n in TREE.body if getattr(n, "name", None) in names] + [
        n
        for n in TREE.body
        if isinstance(n, ast.Assign)
        and any(getattr(t, "id", None) in names for t in n.targets)
    ]


def _bridge_nodes_annotated(name):
    """The value the module-level `name: type = value` in bridge.py gives."""
    return next(
        n.value
        for n in TREE.body
        if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", None) == name
    )


class _Log:
    def __init__(self):
        self.lines = []

    def info(self, msg, *args):
        self.lines.append(msg % args)

    def exception(self, msg, *args):
        self.lines.append("EXC " + msg % args)


def _memo_module(clock, store):
    """The bridge's real _ClockMemo and constants, with the store and clock faked."""
    log = _Log()
    ns = {
        "time": types.SimpleNamespace(time=clock.time, monotonic=clock.monotonic),
        "log": log,
        "_memo_upsert": store.upsert,
        "_memo_read": store.read,
        "_memo_delete": store.delete,
        # One synchronous writer: the order the real single-thread pool keeps.
        "_MEMO_WRITER": types.SimpleNamespace(submit=lambda fn, *a: fn(*a)),
        "vendor_stall": vendor_stall,
        "tradechoice": tradechoice,
        "craft_rhythm": craft_rhythm,
        "jev_movement": jev_movement,
        "townerrand": townerrand,
    }
    nodes = _bridge_nodes(
        "_memo_job",
        "_ClockMemo",
        "_trip_clock",
        "TRIP_CLOCK_MEMO_SECONDS",
        "LEAD_CLOCK_MEMO_SECONDS",
        "MATERIAL_REQUEST_MEMO_SECONDS",
    )
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "bridge.py", "exec"), ns)  # noqa: S102 - bridge.py's own source
    ns["log_lines"] = log.lines
    return types.SimpleNamespace(**ns)


def _init_call(attribute):
    """The constructor call Bridge.__init__ assigns to `attribute`."""
    bridge = next(
        n for n in TREE.body if isinstance(n, ast.ClassDef) and n.name == "Bridge"
    )
    init = next(n for n in bridge.body if getattr(n, "name", "") == "__init__")
    for node in ast.walk(init):
        targets = (
            [node.target]
            if isinstance(node, ast.AnnAssign)
            else node.targets
            if isinstance(node, ast.Assign)
            else []
        )
        if any(getattr(t, "attr", None) == attribute for t in targets):
            return node.value
    raise AssertionError(f"Bridge.__init__ never assigns {attribute}")


def _clocks(memo, attribute):
    """A fresh store for `attribute`, built by the very call Bridge.__init__ makes."""
    call = _init_call(attribute)
    ns = dict(vars(memo))
    return eval(compile(ast.Expression(call), "bridge.py", "eval"), ns)  # noqa: S307 - bridge.py's own source


class Process:
    """One bridge process: its own clock stores, restored from the memo store."""

    def __init__(self, clock, store):
        self.memo = _memo_module(clock, store)
        self.clock = clock
        self.vendor = _clocks(self.memo, "_vendor_movement")
        self.vendor_family = _clocks(self.memo, "_vendor_family_movement")
        self.bank_family = _clocks(self.memo, "_bank_family_movement")
        self.lead = _clocks(self.memo, "_family_lead_since")
        for clocks in (self.vendor, self.vendor_family, self.bank_family, self.lead):
            clocks.restore()

    def vendor_poll(self, position):
        """What _settle_vendor_errand does with one vendor observation."""
        stall = vendor_stall.progress(
            self.vendor.get(LEADER), position, self.clock.monotonic()
        )
        if stall.current is not None:
            self.vendor[LEADER] = stall.current
        return stall

    def bank_poll(self, positions):
        """What _bank_family_progress does with one banker observation."""
        progress = vendor_stall.family_progress(
            self.bank_family.get(LEADER), positions, NAMES, self.clock.monotonic()
        )
        if progress.current is not None:
            self.bank_family[LEADER] = progress.current
        return progress


STUCK = (0, 100.0, 50.0, 0.0)
SPLIT = {
    "Leader": {"map_id": 0, "pos_x": 0.0, "pos_y": 0.0},
    "Member": {"map_id": 1, "pos_x": 0.0, "pos_y": 0.0},
}


def _vendor_decision(stall):
    return vendor_stall.decide(
        pressure=True,
        at_counter=False,
        sales_outstanding=0,
        movement_readable=stall.readable,
        movement_progressed=stall.progressed,
        stalled_seconds=stall.stalled_seconds,
    )


class AHubNoWalkReachedStaysReleased(unittest.TestCase):
    """#4106: the four hours a town errand passes over a hub its walk never
    reached were kept in memory, so a deploy an hour cut them to one."""

    HUB = {"map_id": 0, "x": -8815.2, "y": 652.9, "z": 94.9, "place": "the auctioneer"}

    def _released(self, memo):
        # The very statement bridge.py builds it with.
        node = _bridge_nodes_annotated("_TOWN_ERRAND_RELEASED")
        ns = dict(vars(memo))
        return eval(compile(ast.Expression(node), "bridge.py", "eval"), ns)  # noqa: S307 - bridge.py's own source

    def _hours_passed_over(self, deploys):
        clock, store = Clock(), Store()
        subject = townerrand.released_key(["Member", "Leader"])
        kept = self._released(_memo_module(clock, store))
        kept[subject] = townerrand.remember_released(
            kept.get(subject), self.HUB, clock.monotonic()
        )
        for hour in range(1, 7):
            clock.tick(3600.0)
            if deploys:
                clock.restart(0.0)
                kept = self._released(_memo_module(clock, store))
                kept.restore()
            if not townerrand._was_released(
                self.HUB, kept.get(subject), clock.monotonic()
            ):
                return hour
        return None

    def test_a_deploy_an_hour_does_not_shorten_it(self):
        self.assertEqual(4, self._hours_passed_over(deploys=False))
        self.assertEqual(4, self._hours_passed_over(deploys=True))

    def test_the_bridge_reads_it_back_at_start(self):
        self.assertIn("asyncio.to_thread(_TOWN_ERRAND_RELEASED.restore)", SOURCE)


class AStuckVendorTripKeepsItsTime(unittest.TestCase):
    def _run(self, restart_at):
        """Poll a stuck leader every minute; the minute the trip is given up."""
        clock, store = Clock(), Store()
        process = Process(clock, store)
        for minute in range(0, 60):
            if minute == restart_at:
                clock.restart(60.0)
                process = Process(clock, store)
            elif minute:
                clock.tick(60.0)
            stall = process.vendor_poll(STUCK)
            if _vendor_decision(stall).action == vendor_stall.RELEASE:
                return minute, stall, process
        self.fail("the stuck vendor trip was never given up")

    def test_the_give_up_fires_at_the_same_minute_with_a_deploy_as_without(self):
        without, _, _ = self._run(restart_at=None)
        self.assertEqual(vendor_stall.STALL_AFTER_SECONDS // 60, without)
        for restart_at in (5, 15, 19, 20):
            with self.subTest(restart_at=restart_at):
                minute, _, _ = self._run(restart_at=restart_at)
                self.assertEqual(without, minute)

    def test_the_restored_clock_is_named_in_the_log(self):
        _, stall, process = self._run(restart_at=15)
        restored = [
            line
            for line in process.memo.log_lines
            if "restored the vendor trip stall" in line
        ]
        self.assertEqual(1, len(restored), process.memo.log_lines)
        self.assertIn(LEADER, restored[0])
        # Fourteen minutes of polls and the minute the bridge was down.
        self.assertIn("900 seconds already spent", restored[0])

    def test_a_trip_that_keeps_moving_is_not_given_up_after_a_deploy(self):
        clock, store = Clock(), Store()
        process = Process(clock, store)
        for minute in range(40):
            if minute == 10:
                clock.restart(60.0)
                process = Process(clock, store)
            else:
                clock.tick(60.0)
            stall = process.vendor_poll((0, 100.0 + 10 * minute, 50.0, 0.0))
            self.assertEqual(vendor_stall.HOLD, _vendor_decision(stall).action)

    def test_a_stopped_trip_writes_nothing_while_it_waits(self):
        clock, store = Clock(), Store()
        process = Process(clock, store)
        for _ in range(10):
            process.vendor_poll(STUCK)
            clock.tick(60.0)
        self.assertEqual(1, len(store.writes), store.writes)

    def test_a_released_trip_leaves_no_memo(self):
        clock, store = Clock(), Store()
        process = Process(clock, store)
        process.vendor_poll(STUCK)
        process.vendor.pop(LEADER, None)
        process.vendor.pop("Nobody", None)
        self.assertEqual({}, store.read("vendor_move"))
        with self.assertRaises(KeyError):
            process.vendor.pop("Nobody")
        clock.restart(60.0)
        self.assertNotIn(LEADER, Process(clock, store).vendor)


class TheFamilySplitClocksKeepTheirTime(unittest.TestCase):
    def test_a_banker_split_reads_the_same_seconds_after_a_deploy(self):
        clock, store = Clock(), Store()
        process = Process(clock, store)
        process.bank_poll(SPLIT)
        clock.tick(600.0)
        before = process.bank_poll(SPLIT).split_seconds
        clock.restart(120.0)
        after = Process(clock, store).bank_poll(SPLIT)
        self.assertEqual(before + 120.0, after.split_seconds)
        self.assertTrue(after.split)
        self.assertFalse(after.progressed)

    def test_the_banker_give_up_fires_when_it_would_have_without_a_deploy(self):
        clock, store = Clock(), Store()
        process = Process(clock, store)
        process.bank_poll(SPLIT)
        clock.tick(bank.BANK_SPLIT_RECOVERY_SECONDS - 300)
        process.bank_poll(SPLIT)
        clock.restart(300.0)
        restored = Process(clock, store).bank_poll(SPLIT)
        self.assertGreaterEqual(
            restored.split_seconds, bank.BANK_SPLIT_RECOVERY_SECONDS
        )

    def test_the_vendor_family_clock_round_trips_with_tuples(self):
        clock, store = Clock(), Store()
        process = Process(clock, store)
        current = vendor_stall.family_progress(
            None, SPLIT, NAMES, clock.monotonic()
        ).current
        process.vendor_family[LEADER] = current
        restored = Process(clock, store).vendor_family[LEADER]
        self.assertEqual(current, restored)
        self.assertIsInstance(restored.positions[0], tuple)

    def test_a_cohesive_family_restores_its_steady_clock(self):
        clock, store = Clock(), Store()
        together = vendor_stall.FamilyMovement(
            (("Leader", 0, 1.0, 2.0), ("Member", 0, 3.0, 4.0)),
            clock.monotonic() - 30.0,
            None,
        )
        Process(clock, store).vendor_family[LEADER] = together
        clock.restart(10.0)
        restored = Process(clock, store).vendor_family[LEADER]
        self.assertIsNone(restored.split_since)
        self.assertEqual(clock.monotonic() - 40.0, restored.steady_since)


class ABorrowedLeadKeepsItsTime(unittest.TestCase):
    def test_the_lead_bound_expires_at_the_same_wall_time_after_a_deploy(self):
        clock, store = Clock(), Store()
        process = Process(clock, store)
        process.lead["Family"] = {"Trainee": clock.monotonic()}
        limit = 6 * 3600
        clock.tick(limit - 600)
        clock.restart(300.0)
        restarted = Process(clock, store)
        since = restarted.lead["Family"]
        self.assertFalse(tradechoice.expired(since, clock.monotonic(), limit))
        clock.tick(301.0)
        self.assertEqual(
            frozenset({"Trainee"}), tradechoice.expired(since, clock.monotonic(), limit)
        )
        lines = [line for line in restarted.memo.log_lines if "borrowed lead" in line]
        self.assertEqual(1, len(lines), restarted.memo.log_lines)
        self.assertIn("Family", lines[0])

    def test_an_emptied_borrow_clock_is_deleted_not_stored(self):
        clock, store = Clock(), Store()
        process = Process(clock, store)
        process.lead["Family"] = {"Trainee": clock.monotonic()}
        process.lead["Family"] = {}
        self.assertEqual({}, store.read("lead_borrow"))
        self.assertNotIn("Family", Process(clock, store).lead)

    def test_the_lead_memo_outlives_the_lead_bound(self):
        clock, store = Clock(), Store()
        Process(clock, store).lead["Family"] = {"Trainee": clock.monotonic()}
        _kind, _subject, since, expires = store.writes[-1]
        self.assertGreater(expires - since, 6 * 3600)


class RestoreIsSafe(unittest.TestCase):
    def test_an_invalid_memo_is_dropped_and_said(self):
        clock, store = Clock(), Store()
        store.rows["vendor_move", LEADER] = ({"map_id": 0}, 1.0)
        process = Process(clock, store)
        self.assertNotIn(LEADER, process.vendor)
        self.assertTrue(any(line.startswith("EXC") for line in process.memo.log_lines))

    def test_a_second_restore_keeps_what_memory_already_observes(self):
        clock, store = Clock(), Store()
        process = Process(clock, store)
        fresh = vendor_stall.Movement(0, 1.0, 2.0, 3.0, clock.monotonic())
        process.vendor[LEADER] = fresh
        store.rows["vendor_move", LEADER] = (
            vendor_stall.movement_memo(fresh, -1e6),
            0.0,
        )
        process.vendor.restore()
        self.assertEqual(fresh, process.vendor[LEADER])


class Wiring(unittest.TestCase):
    def test_bridge_keeps_the_four_clocks_in_the_memo_store(self):
        for attribute in (
            "_vendor_movement",
            "_vendor_family_movement",
            "_bank_family_movement",
            "_family_lead_since",
        ):
            with self.subTest(attribute=attribute):
                call = _init_call(attribute)
                self.assertEqual("_ClockMemo", getattr(call.func, "id", None))

    def test_start_up_restores_them(self):
        bridge = next(
            n for n in TREE.body if isinstance(n, ast.ClassDef) and n.name == "Bridge"
        )
        ensure = next(
            n for n in bridge.body if getattr(n, "name", "") == "_ensure_stores"
        )
        text = ast.get_source_segment(SOURCE, ensure)
        self.assertIn("asyncio.to_thread(restore)", text)
        for attribute in (
            "_vendor_movement",
            "_vendor_family_movement",
            "_bank_family_movement",
            "_family_lead_since",
            "_material_requests",
            "_tool_requests",
            "_bag_room_since",
            "_attune_hold_since",
            "_sale_hold_since",
            "_still_hold_since",
            "_class_hold_since",
            "_leader_stands",
            "_attune_since",
            "_hydraxian_since",
            "_post_died",
            "_slot_pauses",
            "_slot_waits",
            "_level_skip",
        ):
            self.assertIn(f'"{attribute}"', text)

    def test_the_memo_kinds_fit_the_store(self):
        kinds = re.findall(r'_ClockMemo\(\s*"([^"]+)"', SOURCE)
        self.assertEqual(
            {
                "vendor_move",
                "vendor_family",
                "bank_family",
                "lead_borrow",
                "material_request",
                "tool_request",
                "bag_room",
                "sale_hold",
                "attune_hold",
                "still_hold",
                "class_hold",
                "errand_released",
                "leader_stand",
                "attune_walk",
                "hydraxian_walk",
                "post_died",
                "slot_pause",
                "slot_wait",
                "level_skip",
                "raid_bag_wait",
            },
            set(kinds),
        )
        self.assertTrue(all(len(kind) <= 32 for kind in kinds))


class ExpiringStore(Store):
    """The store with its expiry: _memo_read drops a row past its `expires`."""

    def __init__(self, clock):
        super().__init__()
        self.clock, self.expires = clock, {}

    def upsert(self, kind, subject, value, since, expires):
        super().upsert(kind, subject, value, since, expires)
        self.expires[kind, subject] = expires

    def read(self, kind):
        now = self.clock.time()
        return {
            s: v
            for (k, s), v in self.rows.items()
            if k == kind and self.expires.get((k, s), now + 1) > now
        }


def _bag_room_module(clock, store):
    """The bridge's real bag-room wait: its memo, its codec and _bag_room_short."""
    memo = _memo_module(clock, store)
    ns = dict(vars(memo))
    ns["guildrun"] = guildrun
    nodes = _bridge_nodes(
        "BAG_WAIT_MEMO_SECONDS",
        "BAG_WAIT_RENEW_SECONDS",
        "_bag_wait_memo",
        "_bag_wait_from_memo",
        "_bag_wait_clock",
        "_bag_room_short",
    )
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "bridge.py", "exec"), ns)  # noqa: S102 - bridge.py's own source
    return types.SimpleNamespace(**ns)


class ALongShortageOutlivesTheMemo(unittest.TestCase):
    """On 2026-12-11 a deploy held 42 Bonkers and 34 Cave seats "short of bag
    room" for 20 minutes, though most had been short for hours: the memo row
    was written once, when the shortage began, and expired 6 hours later, so a
    seat short for longer came back from a restart with no clock (#2597)."""

    FACTS = {"bag_room": {"Full": 0}, "rows": []}

    def _bridge(self, clock, store):
        module = _bag_room_module(clock, store)
        owner = types.SimpleNamespace()
        owner._bag_room_since = _clocks(module, "_bag_room_since")
        owner._bag_room_since.restore()
        return module, owner

    def test_a_seat_short_for_seven_hours_is_free_after_a_restart(self):
        clock = Clock()
        store = ExpiringStore(clock)
        module, owner = self._bridge(clock, store)
        for _minute in range(7 * 60):
            module._bag_room_short(owner, self.FACTS)
            clock.tick(60.0)
        self.assertEqual(frozenset(), module._bag_room_short(owner, self.FACTS))
        clock.restart(60.0)
        module, owner = self._bridge(clock, store)
        self.assertEqual(
            frozenset(),
            module._bag_room_short(owner, self.FACTS),
            "a restart must not hold a seat that has waited out its bag-room wait",
        )

    def test_the_renewal_writes_once_an_hour_not_every_pass(self):
        clock = Clock()
        store = ExpiringStore(clock)
        module, owner = self._bridge(clock, store)
        for _minute in range(3 * 60):
            module._bag_room_short(owner, self.FACTS)
            clock.tick(60.0)
        writes = [w for w in store.writes if w[0] == "bag_room"]
        self.assertLessEqual(len(writes), 4, writes)

    def test_a_restored_row_is_renewed_on_the_first_pass(self):
        clock = Clock()
        store = ExpiringStore(clock)
        module, owner = self._bridge(clock, store)
        module._bag_room_short(owner, self.FACTS)
        clock.tick(5 * 3600)
        clock.restart(60.0)
        module, owner = self._bridge(clock, store)
        module._bag_room_short(owner, self.FACTS)
        clock.tick(2 * 3600)
        clock.restart(60.0)
        module, owner = self._bridge(clock, store)
        self.assertEqual(frozenset(), module._bag_room_short(owner, self.FACTS))

    def test_room_made_still_deletes_the_row(self):
        clock = Clock()
        store = ExpiringStore(clock)
        module, owner = self._bridge(clock, store)
        module._bag_room_short(owner, self.FACTS)
        module._bag_room_short(owner, {"bag_room": {"Full": 10}, "rows": []})
        self.assertEqual({}, store.read("bag_room"))


class TheMailRunCapReadsTheSameDay(unittest.TestCase):
    """`_guild_mail_run_starts` stays in memory (#817): the cap also reads the
    command log, and that read must cover the window the starts are kept for."""

    def test_the_log_read_and_the_memory_cover_one_day(self):
        self.assertEqual(24 * 3600, guildroute.DAY_SECONDS)
        name = "_route_walks_today"
        node = next(n for n in TREE.body if getattr(n, "name", None) == name)
        self.assertIn(
            "created_at > NOW() - INTERVAL 1 DAY",
            ast.get_source_segment(SOURCE, node),
        )

    def test_a_restart_spends_the_runs_the_log_holds(self):
        self.assertEqual(3, guildroute.runs_today([], 100.0, posted=3))


if __name__ == "__main__":
    logging.basicConfig()
    unittest.main()


class ToolRequestRestart(unittest.TestCase):
    def test_real_tool_memo_restores_occurrence_and_clock_after_restart(self):
        clock, store = Clock(), Store()
        original = _clocks(_memo_module(clock, store), "_tool_requests")
        request = craft_rhythm.MaterialRequest(
            "Smith", 2666, 5956, "Blacksmith Hammer", 1, 1, 11, 2
        )
        original["11:2"] = craft_rhythm.Route(
            request,
            "tool",
            "Smith",
            "no reachable vendor",
            clock.monotonic(),
            seen=clock.monotonic(),
        )
        clock.restart(60)
        restored = _clocks(_memo_module(clock, store), "_tool_requests")
        restored.restore()
        self.assertEqual(restored["11:2"].request, request)
        self.assertEqual(restored["11:2"].why, "no reachable vendor")
        self.assertFalse(restored["11:2"].closed)
        self.assertEqual(clock.monotonic() - restored["11:2"].seen, 60)
        self.assertEqual(len(store.writes), 1)


def _bridge_method(space, name):
    """One of class Bridge's own methods, compiled into `space`."""
    bridge = next(
        n for n in TREE.body if isinstance(n, ast.ClassDef) and n.name == "Bridge"
    )
    node = next(n for n in bridge.body if getattr(n, "name", "") == name)
    exec(compile(ast.Module(body=[node], type_ignores=[]), "bridge.py", "exec"), space)  # noqa: S102 - bridge.py's own method
    return space[name]


def _walk_hold(clock, store):
    """One bridge process: its two planner holds for a walk, restored."""
    space = dict(vars(_memo_module(clock, store)))
    space.update(
        attunestep=attunestep,
        campaignqueue=campaignqueue,
        hydraxian=hydraxian,
        dataclasses=dataclasses,
        asyncio=asyncio,
        _release_trade_errand=lambda leader, aim: True,
    )
    space["log"].warning = space["log"].info
    nodes = _bridge_nodes(
        "BAG_WAIT_RENEW_SECONDS",
        "PLANNER_HOLD_MEMO_SECONDS",
        "_bag_wait_memo",
        "_bag_wait_from_memo",
        "_bag_wait_clock",
    )
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "bridge.py", "exec"), space)  # noqa: S102 - bridge.py's own source
    module = types.SimpleNamespace(**space)
    owner = types.SimpleNamespace(_attune_said={}, _hydraxian_spent=set())
    for attribute in ("_attune_since", "_hydraxian_since"):
        clocks = _clocks(module, attribute)
        # As _ensure_stores does: a plain dict has nothing to restore.
        getattr(clocks, "restore", lambda: None)()
        setattr(owner, attribute, clocks)
    for name in ("_attune_hold_spent", "_hydraxian_hold_step", "_hydraxian_clear_hold"):
        setattr(owner, name, types.MethodType(_bridge_method(space, name), owner))
    return owner


class AWalkThatNeverLandsGivesThePlannerBack(unittest.TestCase):
    """A family whose walk to a quest giver keeps failing gets its dungeons
    back after HOLD_LIMIT_SECONDS, also when the bridge starts again every
    hour. The hold's clock was in memory only, so it never came to the limit.
    """

    LIMIT = attunestep.HOLD_LIMIT_SECONDS

    def _attuning(self, owner, holds=True, verdict=attunestep.GO):
        step = attunestep.Step(verdict, "Leader walks", hold_planner=holds)
        return owner._attune_hold_spent("Family", "Family's family", step)

    def _hydraxian(self, owner):
        step = hydraxian.Step(hold_planner=True, aim=13278)
        held = asyncio.run(owner._hydraxian_hold_step("Family", LEADER, step))
        return not held.hold_planner

    def _hours(self, ask, hours):
        """`ask` once a minute, the bridge starting again each hour; the answers."""
        clock = Clock()
        store = ExpiringStore(clock)
        answers = []
        for _hour in range(hours):
            owner = _walk_hold(clock, store)
            for _minute in range(59):
                answers.append(ask(owner))
                clock.tick(60.0)
            clock.restart(60.0)
        return answers

    def test_the_walk_to_lothos_is_given_back_over_hourly_restarts(self):
        answers = self._hours(self._attuning, 4)
        self.assertFalse(any(answers[: 59 * 2]))
        self.assertTrue(all(answers[59 * 2 + 1 :]), answers.count(True))

    def test_a_spent_hold_stays_spent_for_ten_hours_of_restarts(self):
        self.assertTrue(all(self._hours(self._attuning, 10)[59 * 3 :]))

    def test_the_hydraxian_walk_is_given_back_the_same_way(self):
        answers = self._hours(self._hydraxian, 10)
        self.assertFalse(any(answers[: 59 * 2]))
        self.assertTrue(all(answers[59 * 3 :]))

    def test_the_wait_and_the_walk_keep_their_own_clocks_over_a_restart(self):
        clock, store = Clock(), Store()
        owner = _walk_hold(clock, store)
        self._attuning(owner, verdict=attunestep.WAIT)
        clock.tick(self.LIMIT - 600)
        self._attuning(owner)
        clock.restart(1200.0)
        owner = _walk_hold(clock, store)
        self.assertTrue(self._attuning(owner, verdict=attunestep.WAIT))
        self.assertFalse(self._attuning(owner))

    def test_a_stretch_that_ended_is_not_brought_back(self):
        clock, store = Clock(), Store()
        owner = _walk_hold(clock, store)
        self._attuning(owner)
        self._attuning(owner, holds=False)
        clock.restart(self.LIMIT + 600.0)
        self.assertFalse(self._attuning(_walk_hold(clock, store)))


class ADeathOnTheMailRoadIsRememberedOverADeploy(unittest.TestCase):
    """The hold of a day after a death on the way to the mailbox was kept in
    memory only, so with a deploy an hour the member set out again at once."""

    def _process(self, clock, store):
        space = dict(vars(_memo_module(clock, store)))
        space["guildpost"] = guildpost
        died = _clocks(types.SimpleNamespace(**space), "_post_died")
        getattr(died, "restore", lambda: None)()
        return died

    def _held(self, died, clock, level=60):
        return guildpost.died_names(died, {"Runner": level}, clock.monotonic())

    def test_the_hold_lasts_its_day_over_hourly_restarts(self):
        clock = Clock()
        store = ExpiringStore(clock)
        died = self._process(clock, store)
        died["Runner"] = (60, clock.monotonic() + guildpost.DIED_HOLD_SECONDS)
        for hour in range(1, 24):
            clock.restart(3600.0)
            died = self._process(clock, store)
            self.assertEqual({"Runner"}, self._held(died, clock), hour)
        clock.restart(3600.0)
        self.assertEqual(frozenset(), self._held(self._process(clock, store), clock))

    def test_a_new_level_still_ends_the_hold_after_a_restart(self):
        clock = Clock()
        store = ExpiringStore(clock)
        died = self._process(clock, store)
        died["Runner"] = (48, clock.monotonic() + guildpost.DIED_HOLD_SECONDS)
        clock.restart(60.0)
        died = self._process(clock, store)
        self.assertEqual({"Runner"}, self._held(died, clock, level=48))
        self.assertEqual(frozenset(), self._held(died, clock, level=49))

    def test_a_level_that_was_not_read_is_kept_as_unread(self):
        clock = Clock()
        store = ExpiringStore(clock)
        died = self._process(clock, store)
        died["Runner"] = (None, clock.monotonic() + guildpost.DIED_HOLD_SECONDS)
        clock.restart(60.0)
        self.assertIsNone(self._process(clock, store)["Runner"][0])

    def test_a_hold_that_ended_is_taken_out_of_the_store(self):
        clock = Clock()
        store = ExpiringStore(clock)
        died = self._process(clock, store)
        died["Runner"] = (60, clock.monotonic() + guildpost.DIED_HOLD_SECONDS)
        died.pop("Runner", None)
        self.assertEqual({}, store.read("post_died"))
