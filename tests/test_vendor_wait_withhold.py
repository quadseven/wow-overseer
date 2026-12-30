"""Tests for the bounded vendor/bank-wait campaign withhold (#1983)."""

from __future__ import annotations

import ast
import asyncio
from pathlib import Path
import types
import unittest

import bag_pressure
import campaignqueue
import claims
import guildjobs
import guildrun
import jev_activity
import jobs
import learnaim
import raidrun
import townslot
import travel

BRIDGE_PATH = Path(__file__).resolve().parent.parent / "bridge.py"
BRIDGE_SRC = BRIDGE_PATH.read_text(encoding="utf-8")


def _load_bridge_funcs(func_names: list[str], extra: dict | None = None) -> dict:
    tree = ast.parse(BRIDGE_SRC)
    want = set(func_names)
    nodes = [
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name in want
    ]
    missing = want - {n.name for n in nodes}
    if missing:
        raise AssertionError(f"missing bridge definitions: {sorted(missing)}")
    ns: dict = {
        "asyncio": asyncio,
        "bag_pressure": bag_pressure,
        "campaignqueue": campaignqueue,
        "claims": claims,
        "guildjobs": guildjobs,
        "guildrun": guildrun,
        "jev_activity": jev_activity,
        "jobs": jobs,
        "learnaim": learnaim,
        "raidrun": raidrun,
        "townslot": townslot,
        "travel": travel,
    }
    ns.update(extra or {})
    exec(
        compile(ast.Module(body=nodes, type_ignores=[]), "bridge.py", "exec"),
        ns,
    )
    return ns


class _FakeClock:
    def __init__(self, start: float = 1000.0):
        self.now = float(start)

    def monotonic(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += float(seconds)


class _LogCapture:
    def __init__(self):
        self.lines: list[str] = []

    def info(self, fmt, *args):
        self.lines.append(fmt % args if args else str(fmt))

    def warning(self, fmt, *args):
        self.lines.append(fmt % args if args else str(fmt))

    def debug(self, fmt, *args):
        pass


class _World:
    def __init__(self):
        self.names = ["Leader", "Ally", "Mage"]
        self.free = {"Leader": 5, "Ally": 6, "Mage": 7}
        self.sellable = {"Leader": 4, "Ally": 0, "Mage": 0}
        self.vendor_wait = 0
        self.staging = ""
        self.in_run = False
        self.farming = False
        self.called_raid = frozenset()
        self.current_aim = ""
        self.released_learn = []

    def pending(self):
        return {
            "Leader": [
                {"keyword": "deadmines", "status": campaignqueue.ACTIVE},
            ]
        }

    def fams(self):
        active_job = jobs.job_for("deadmines")
        return {
            "Leader": {
                "names": list(self.names),
                "leader": {"name": "Leader", "job": active_job},
            }
        }

    def release_learn(self, leader: str) -> bool:
        self.released_learn.append(leader)
        self.current_aim = ""
        return True


def _build_harness(world: _World, clock: _FakeClock, log: _LogCapture):
    async def _to_thread(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    store: dict = {}
    bank_moves: dict = {}
    bank_since: dict = {}
    extra = {
        "time": clock,
        "log": log,
        "asyncio": types.SimpleNamespace(to_thread=_to_thread),
        "bonds": types.SimpleNamespace(head_of_family=lambda: "Leader"),
        "_cohort_of": lambda _name: "Leader",
        "_fetch_free_slots": lambda _names: dict(world.free),
        "_campaign_bags": lambda _names, free, _fn: (free, ()),
        "_bag_hold_last_stuck": lambda _names: (),
        "_staging_phase": lambda _leader: world.staging,
        "_town_first_hold": lambda _names: False,
        "_campaign_waiting": lambda _names: False,
        "_TOWN_FIRST_SINCE": {},
        "_ALONE_AIMS": {},
        "_queue_stall_floor": lambda _names: 0.0,
        "_current_travel_npc": lambda _leader: world.current_aim,
        "_release_learn_aim": world.release_learn,
        "_release_trade_errand": lambda _leader, _aim: True,
        "_VENDOR_SELLABLE": world.sellable,
        "_VENDOR_WAIT_WITHHOLD": store,
        "_BANK_PLANNED_MOVES": bank_moves,
        "_BANK_WAIT_SINCE": bank_since,
        "_fetch_vendor_wait_seconds": lambda _names: world.vendor_wait,
        "_fetch_called_raid_seats": lambda: world.called_raid,
        "_family_farming": lambda _names: world.farming,
    }
    ns = _load_bridge_funcs(
        [
            "_note_bank_planned_moves",
            "_bank_wait_seconds",
            "_note_vendor_wait_progress",
            "_note_vendor_wait_empty_trip",
            "_vendor_wait_withhold_active",
            "_vendor_wait_withholds",
            "_campaign_owns_travel",
            "_staging_campaign",
            "_held_in_town",
            "_hand_back_for_campaign",
            "_cohort_town_slot",
            "_vendor_pass_mode",
        ],
        extra,
    )
    claim_store = claims.Claims(
        lease=townslot.LEASE_SECONDS,
        releasable=lambda _aim: True,
    )
    me = types.SimpleNamespace(
        _claims=claim_store,
        _town_slot=claim_store.slot_for(None),
    )

    async def _mid_run(_names):
        return world.in_run

    me._mid_run = _mid_run
    for name in (
        "_vendor_wait_withholds",
        "_campaign_owns_travel",
        "_staging_campaign",
        "_held_in_town",
        "_hand_back_for_campaign",
        "_cohort_town_slot",
        "_vendor_pass_mode",
    ):
        fn = ns[name]
        setattr(me, name, lambda *a, _fn=fn, **k: _fn(me, *a, **k))
    me.ns = ns
    return me


class PureVendorWaitWithholdTests(unittest.TestCase):
    def test_bounds_and_floors_match_specification(self):
        # Ticket #1983 bounds: 2h withhold, 3-stack bank bar, 45m ceiling,
        # and no bag-floor changes (4 admit, 3 town run).
        self.assertEqual(2 * 3600, bag_pressure.VENDOR_WAIT_WITHHOLD_SECONDS)
        self.assertEqual(3, bag_pressure.VENDOR_WAIT_BANK_MIN_STACKS)
        self.assertEqual(45 * 60, bag_pressure.CAMPAIGN_RESUME_CEILING_SECONDS)
        self.assertEqual(4, bag_pressure.CAMPAIGN_ADMIT_FREE_SLOTS)
        self.assertEqual(3, bag_pressure.TOWN_RUN_FREE_SLOTS)

    def test_predicate_gates_on_wait_goods_bank_and_blockers(self):
        # Source: 2h wait bound (7200s), 3-stack bank threshold, 45m ceiling.
        two_hours = 2 * 3600
        self.assertFalse(
            bag_pressure.vendor_wait_withholds_campaign(
                two_hours - 1, {"Leader": 2}, False
            )
        )
        self.assertTrue(
            bag_pressure.vendor_wait_withholds_campaign(two_hours, {"Leader": 2}, False)
        )
        # Bank trip counts like a sale trip at 3+ stacks, not below 3.
        self.assertFalse(
            bag_pressure.vendor_wait_withholds_campaign(
                two_hours, {"Leader": 0}, False, bank_moves=2
            )
        )
        self.assertTrue(
            bag_pressure.vendor_wait_withholds_campaign(
                two_hours, {"Leader": 0}, False, bank_moves=3
            )
        )
        # Never while in_run, farming, raid_called, staging, past ceiling, or in cooldown.
        for kw in (
            {"in_run": True},
            {"farming": True},
            {"raid_called": True},
            {"staging": True},
            {"held_seconds": 45 * 60},
            {"cooldown_remaining": 1.0},
        ):
            in_run = kw.pop("in_run", False)
            self.assertFalse(
                bag_pressure.vendor_wait_withholds_campaign(
                    two_hours, {"Leader": 2}, in_run, **kw
                ),
                msg=f"expected False for {kw or 'in_run'}",
            )

    def test_ceiling_and_empty_trip_restart_two_hour_clock(self):
        # Source: 45m ceiling (2700s), 2h cooldown (7200s) after empty trip.
        t0 = 1000.0
        withholds, state = bag_pressure.vendor_wait_withhold_step(
            None,
            wait_seconds=10 * 3600,
            sellable_counts={"Leader": 3},
            in_run=False,
            now=t0,
        )
        self.assertTrue(withholds)
        self.assertIsNotNone(state)

        # Still active at 44m59s.
        withholds, state = bag_pressure.vendor_wait_withhold_step(
            state,
            wait_seconds=10 * 3600,
            sellable_counts={"Leader": 3},
            in_run=False,
            now=t0 + 45 * 60 - 1,
        )
        self.assertTrue(withholds)

        # At 45m ceiling, enters 2h cooldown from zero.
        t_end = t0 + 45 * 60
        withholds, state = bag_pressure.vendor_wait_withhold_step(
            state,
            wait_seconds=10 * 3600,
            sellable_counts={"Leader": 3},
            in_run=False,
            now=t_end,
        )
        self.assertFalse(withholds)
        self.assertEqual(t_end + 2 * 3600, state.cooldown_until)

        # Remains in cooldown through 1h59m59s even with a 10h no_vendor age.
        withholds, state = bag_pressure.vendor_wait_withhold_step(
            state,
            wait_seconds=10 * 3600,
            sellable_counts={"Leader": 3},
            in_run=False,
            now=t_end + 2 * 3600 - 1,
        )
        self.assertFalse(withholds)

        # At +2h, a fresh 45m trip window starts.
        withholds, state = bag_pressure.vendor_wait_withhold_step(
            state,
            wait_seconds=10 * 3600,
            sellable_counts={"Leader": 3},
            in_run=False,
            now=t_end + 2 * 3600,
        )
        self.assertTrue(withholds)

        # Empty trip ending early (e.g. 10m in) restarts the 2h clock from zero.
        t_empty = t_end + 2 * 3600 + 600
        state = bag_pressure.vendor_wait_after_empty_trip(state, t_empty)
        self.assertEqual(t_empty + 2 * 3600, state.cooldown_until)
        withholds, state = bag_pressure.vendor_wait_withhold_step(
            state,
            wait_seconds=10 * 3600,
            sellable_counts={"Leader": 3},
            in_run=False,
            now=t_empty + 10,
        )
        self.assertFalse(withholds)

    def test_productive_trip_is_not_penalized_by_empty_trip_hook(self):
        withholds, state = bag_pressure.vendor_wait_withhold_step(
            None,
            wait_seconds=2 * 3600,
            sellable_counts={"Leader": 3},
            in_run=False,
            now=1000.0,
        )
        self.assertTrue(withholds)
        progressed = bag_pressure.vendor_wait_mark_progress(state)
        self.assertTrue(progressed.progressed)
        after = bag_pressure.vendor_wait_after_empty_trip(progressed, 1300.0)
        self.assertEqual(progressed, after)

    def test_unprogressed_open_window_ending_for_any_reason_starts_cooldown(self):
        # Source: lead 10:44:48Z mend — an open window that ends without
        # progressing (e.g. a pass with sellable 0, raid call, staging, or run)
        # gets the 2h cooldown from now so the next pass cannot open a fresh 45m.
        for label, end_kw in (
            ("sellable 0", {"sellable_counts": {"Leader": 0}}),
            ("raid called", {"raid_called": True}),
            ("staging", {"staging": True}),
            ("in run", {"in_run": True}),
        ):
            with self.subTest(case=label):
                t0 = 1000.0
                withholds, state = bag_pressure.vendor_wait_withhold_step(
                    None,
                    wait_seconds=2 * 3600,
                    sellable_counts={"Leader": 1},
                    in_run=False,
                    now=t0,
                )
                self.assertTrue(withholds)

                t1 = t0 + 300.0
                step_kw = {
                    "wait_seconds": 2 * 3600,
                    "sellable_counts": {"Leader": 1},
                    "in_run": False,
                    "now": t1,
                }
                step_kw.update(end_kw)
                withholds, state = bag_pressure.vendor_wait_withhold_step(
                    state, **step_kw
                )
                self.assertFalse(withholds)
                self.assertIsNotNone(state)
                self.assertEqual(t1 + 2 * 3600, state.cooldown_until)

                # Next pass with sellable 1 answers False during the 2h cooldown.
                withholds, state = bag_pressure.vendor_wait_withhold_step(
                    state,
                    wait_seconds=2 * 3600,
                    sellable_counts={"Leader": 1},
                    in_run=False,
                    now=t1 + 60.0,
                )
                self.assertFalse(withholds)


class OneAnswerInOnePassTests(unittest.TestCase):
    """Bound (3): _vendor_pass_mode and the town slot agree on the same facts."""

    def _run_both(self, me, world, clock, claimant="economy", aim="vendor"):
        asyncio.run(me._campaign_owns_travel(world.pending(), world.fams()))
        slot = me._town_slot
        mode = asyncio.run(
            me._vendor_pass_mode(
                world.names,
                world.free,
                world.sellable,
                world.in_run,
                campaign_owns=bool(slot.campaign),
            )
        )
        decision = slot.want(
            claimant=claimant,
            character="Leader",
            aim=aim,
            leader="Leader",
            column="",
            now=clock.monotonic(),
            retaskable=True,
            urgent=(claimant == "economy"),
        )
        return slot, mode, decision

    def test_under_two_hours_both_wait_and_no_trip_logged(self):
        world = _World()
        world.vendor_wait = 3600  # 1h: above 30m vendor_wait_trip, below 2h withhold
        clock = _FakeClock()
        log = _LogCapture()
        me = _build_harness(world, clock, log)

        slot, mode, decision = self._run_both(me, world, clock)
        self.assertTrue(slot.campaign)
        self.assertEqual(bag_pressure.VENDOR_MODE_COUNTER, mode)
        self.assertEqual(townslot.SLOT_WAIT, decision.verdict)
        self.assertFalse(
            any("takes an ordinary sale trip" in line for line in log.lines)
        )

    def test_at_two_hours_sale_trip_both_go_and_learn_trips_wait(self):
        world = _World()
        world.vendor_wait = 2 * 3600
        world.current_aim = learnaim.TRAINER_ROLE
        clock = _FakeClock()
        log = _LogCapture()
        me = _build_harness(world, clock, log)

        slot, mode, decision = self._run_both(me, world, clock)
        self.assertEqual("", slot.campaign)
        self.assertTrue(slot.town_first)
        self.assertEqual(["Leader"], world.released_learn)
        self.assertEqual(bag_pressure.VENDOR_MODE_TRIP, mode)
        self.assertEqual(townslot.SLOT_TAKE, decision.verdict)

    def test_bank_trip_counts_like_sale_trip_at_three_or_more_stacks(self):
        world = _World()
        world.sellable = {"Leader": 0, "Ally": 0, "Mage": 0}
        world.vendor_wait = 0
        clock = _FakeClock(start=1000.0)
        log = _LogCapture()
        me = _build_harness(world, clock, log)

        # Two stacks is below the 3-stack bar: campaign keeps the traveller.
        me.ns["_note_bank_planned_moves"](world.names, 2, clock.monotonic())
        clock.advance(2 * 3600)
        slot, _mode, decision = self._run_both(
            me, world, clock, claimant="bank", aim="banker"
        )
        self.assertTrue(slot.campaign)
        self.assertEqual(townslot.SLOT_WAIT, decision.verdict)

        # Three stacks waiting 2h yields the campaign for the bank trip.
        me.ns["_note_bank_planned_moves"](world.names, 3, clock.monotonic())
        clock.advance(2 * 3600)
        slot, _mode, decision = self._run_both(
            me, world, clock, claimant="bank", aim="banker"
        )
        self.assertEqual("", slot.campaign)
        self.assertEqual(townslot.SLOT_TAKE, decision.verdict)

    def test_raid_call_staging_and_in_run_keep_campaign_in_charge(self):
        for label, mutate, expected_mode in (
            (
                "raid called",
                lambda w: setattr(w, "called_raid", frozenset({"Ally"})),
                bag_pressure.VENDOR_MODE_COUNTER,
            ),
            (
                "staging phase",
                lambda w: setattr(w, "staging", "GATHERING"),
                bag_pressure.VENDOR_MODE_COUNTER,
            ),
            (
                "inside run",
                lambda w: setattr(w, "in_run", True),
                bag_pressure.VENDOR_MODE_NONE,
            ),
        ):
            with self.subTest(case=label):
                world = _World()
                world.vendor_wait = 4 * 3600
                mutate(world)
                clock = _FakeClock()
                log = _LogCapture()
                me = _build_harness(world, clock, log)

                slot, mode, decision = self._run_both(me, world, clock)
                self.assertTrue(slot.campaign)
                self.assertEqual(expected_mode, mode)
                self.assertEqual(townslot.SLOT_WAIT, decision.verdict)

    def test_empty_trip_restarts_two_hour_clock_and_both_wait_again(self):
        world = _World()
        world.vendor_wait = 10 * 3600
        clock = _FakeClock(start=1000.0)
        log = _LogCapture()
        me = _build_harness(world, clock, log)

        # Trip begins at t=1000.
        slot, mode, decision = self._run_both(me, world, clock)
        self.assertEqual("", slot.campaign)
        self.assertEqual(bag_pressure.VENDOR_MODE_TRIP, mode)
        self.assertEqual(townslot.SLOT_TAKE, decision.verdict)

        # Trip ends at +10m having sold nothing -> clock restarts from zero.
        clock.advance(600.0)
        me.ns["_note_vendor_wait_empty_trip"](world.names, clock.monotonic())
        slot, mode, decision = self._run_both(me, world, clock)
        self.assertTrue(slot.campaign)
        self.assertEqual(bag_pressure.VENDOR_MODE_COUNTER, mode)
        self.assertEqual(townslot.SLOT_WAIT, decision.verdict)

        # Still waiting at +1h59m.
        clock.advance(2 * 3600 - 60.0)
        slot, mode, decision = self._run_both(me, world, clock)
        self.assertTrue(slot.campaign)
        self.assertEqual(bag_pressure.VENDOR_MODE_COUNTER, mode)
        self.assertEqual(townslot.SLOT_WAIT, decision.verdict)

        # Allowed again at +2h.
        clock.advance(60.0)
        slot, mode, decision = self._run_both(me, world, clock)
        self.assertEqual("", slot.campaign)
        self.assertEqual(bag_pressure.VENDOR_MODE_TRIP, mode)
        self.assertEqual(townslot.SLOT_TAKE, decision.verdict)


if __name__ == "__main__":
    unittest.main()
