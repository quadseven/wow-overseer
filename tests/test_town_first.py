"""Town first, then the dungeon (#265).

Measured on wow-dev 2026-09-23. Grug's family had Zul'Farrak active with
free slots Grug 9, Bork 3, Og 11, Grog 6, Ugga 2. The campaign was withheld
at a floor of three free slots and let go again at four, and the withhold
wrote nothing: a campaign already on the family kept its job while the town
passes were meant to own the head. One sale is enough to open a run that the
first loot then evacuates.

Pinned here, running bridge._drive_dungeon for real against fakes:

  * An armed campaign at the floor is handed to town: its job is taken off
    every member with the town-first source.
  * A campaign that is not armed waits until every member has
    CAMPAIGN_ADMIT_FREE_SLOTS free, and says who is short. That was 8 until
    #2116 and is the module's own start floor plus one now: the walk-out the
    wide band guarded against ended with mod-overseer#1443.
  * The band has a ceiling, so a member nobody can lift does not hold the
    campaign in town for ever.
  * An armed campaign at or above the floor is not held.
"""

import ast
import contextlib
import copy
import pathlib
import unittest
from unittest import mock

import bag_pressure
import jobs

BRIDGE = (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text(
    encoding="utf-8"
)
# Parse the bridge once; _function selects from this cached list instead of
# re-parsing the full source for every extracted function.
_BRIDGE_FUNCTIONS = [
    node
    for node in ast.walk(ast.parse(BRIDGE))
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
]

NAMES = ["Grug", "Bork", "Og", "Grog", "Ugga"]
ZF = "dungeon:zulfarrak"
# Free slots at 23:30 on the day.
MEASURED = {"Grug": 9, "Bork": 3, "Og": 11, "Grog": 6, "Ugga": 2}


def _function(name):
    for node in _BRIDGE_FUNCTIONS:
        if node.name == name:
            # A fresh copy per caller, as a per-call parse gave, so no test
            # shares a mutable node with another.
            return copy.deepcopy(node)
    raise AssertionError("%s not found in bridge.py" % name)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now


class Log:
    def __init__(self):
        self.lines = []

    def info(self, msg, *a, **k):
        self.lines.append(msg % a if a else msg)

    warning = exception = info


class World:
    """The roster's jobs and bags, and every write the drive makes."""

    def __init__(self, free, job, waiting=True):
        self.free = dict(free)
        self.jobs = {n: job for n in NAMES}
        self.inserted = []
        # Whether a queued campaign waits on the family (_campaign_waiting).
        self.waiting = waiting

    def insert_job(self, name, mode, source):
        self.inserted.append((name, mode, source))
        self.jobs[name] = mode


def _drive(world, clock, log, since):
    class Cursor:
        rowcount = 1

        def execute(self, sql, args):
            pass

    class Conn:
        def cursor(self):
            return contextlib.nullcontext(Cursor())

    ns = {
        "jobs": jobs,
        "bag_pressure": bag_pressure,
        "time": clock,
        "log": log,
        "TOWN_FIRST_SOURCE": "overseer:town-first",
        "_TOWN_FIRST_SINCE": since,
        "_fetch_enabled_names": lambda: list(NAMES),
        "_fetch_free_slots": lambda names: {n: world.free[n] for n in names},
        "_jobs_of": lambda names: {n: world.jobs[n] for n in names},
        "_queue_stall_floor": lambda names: 0.0,
        "_insert_job": world.insert_job,
        "_campaign_waiting": lambda names: world.waiting,
        "_connect": lambda: contextlib.nullcontext(Conn()),
        "pymysql": None,
    }
    module = ast.Module(
        body=[
            _function(n)
            for n in (
                "_withheld",
                "_hand_to_town",
                "_keep_in_town",
                "_town_first",
                "_insert_family_jobs",
                "_campaign_bags",
                "_drive_dungeon",
            )
        ],
        type_ignores=[],
    )
    exec(compile(module, "bridge.py", "exec"), ns)  # noqa: S102 - bridge.py's own source

    def drive(withheld):
        return ns["_drive_dungeon"](
            "zulfarrak", 50, list(NAMES), "overseer:queue", withheld=withheld
        )

    return drive


class TheResumeFloor(unittest.TestCase):
    def test_who_is_short(self):
        self.assertEqual(("Bork", "Ugga"), bag_pressure.campaign_resume_short(MEASURED))

    def test_nobody_short_when_everyone_has_room(self):
        self.assertEqual((), bag_pressure.campaign_resume_short({"Grug": 8, "Og": 30}))

    def test_four_free_slots_is_room_enough(self):
        self.assertEqual(
            (), bag_pressure.campaign_resume_short({"Zrog": 7, "Zug": 4, "Oz": 12})
        )
        self.assertEqual(("Zug",), bag_pressure.campaign_resume_short({"Zug": 3}))

    def test_the_wait_asks_for_the_modules_floor_plus_one(self):
        self.assertEqual(
            bag_pressure.TOWN_RUN_FREE_SLOTS + 1, bag_pressure.CAMPAIGN_ADMIT_FREE_SLOTS
        )

    def test_an_unknown_reading_holds_nothing(self):
        self.assertEqual(
            (), bag_pressure.campaign_resume_short({"Grug": None, "Og": -1})
        )

    def test_the_ceiling_lets_it_go(self):
        self.assertEqual(
            (),
            bag_pressure.campaign_resume_short(
                MEASURED, held_seconds=bag_pressure.CAMPAIGN_RESUME_CEILING_SECONDS
            ),
        )

    def test_the_run_room_other_passes_keep_is_still_wider(self):
        self.assertGreater(
            bag_pressure.CAMPAIGN_RESUME_FREE_SLOTS,
            bag_pressure.CAMPAIGN_ADMIT_FREE_SLOTS,
        )


class TownFirstThenTheDungeon(unittest.TestCase):
    def setUp(self):
        self.clock, self.log, self.since = Clock(), Log(), {}

    def drive(self, world):
        withheld = []
        result = _drive(world, self.clock, self.log, self.since)(withheld)
        return result, withheld

    def test_an_armed_campaign_at_the_floor_is_handed_to_town(self):
        world = World(MEASURED, ZF)
        result, withheld = self.drive(world)
        self.assertEqual((0, 0), result)
        self.assertIn("bags are near full", withheld[0])
        self.assertEqual(
            [(n, jobs.TOWN_RUN, "overseer:town-first") for n in NAMES], world.inserted
        )
        self.assertTrue(
            [
                ln
                for ln in self.log.lines
                if ln.startswith("town first: dungeon:zulfarrak")
            ],
            self.log.lines,
        )

    def test_a_campaign_already_in_town_is_not_handed_twice(self):
        world = World(MEASURED, jobs.TOWN_RUN)
        self.drive(world)
        self.assertEqual([], world.inserted)

    def test_one_member_still_at_the_floor_keeps_it_in_town(self):
        world = World(MEASURED, ZF)
        self.drive(world)
        world.inserted.clear()
        # Town upkeep lifted Bork past the floor; Ugga is still on it.
        world.free.update({"Bork": 4, "Ugga": 3})
        result, withheld = self.drive(world)
        self.assertEqual((0, 0), result)
        self.assertEqual([], world.inserted)
        self.assertIn("bags are near full", withheld[0])

    def test_four_free_slots_each_sends_it_back_in(self):
        """#2116: the run no longer waits for the wide band, because the
        module no longer walks a family out for a full bag."""
        world = World(MEASURED, ZF)
        self.drive(world)
        world.inserted.clear()
        world.free.update({"Bork": 4, "Ugga": 4})
        result, withheld = self.drive(world)
        self.assertEqual((5, 5), result)
        self.assertEqual([], withheld)

    def test_room_for_a_run_sends_it_back_in(self):
        world = World(MEASURED, ZF)
        self.drive(world)
        world.inserted.clear()
        world.free = {n: 12 for n in NAMES}
        result, withheld = self.drive(world)
        self.assertEqual((5, 5), result)
        self.assertEqual([], withheld)
        self.assertEqual({ZF}, {mode for _, mode, _ in world.inserted})
        self.assertEqual({}, self.since)

    def test_a_fresh_start_waits_for_room_too(self):
        world = World({n: 3 for n in NAMES}, jobs.TOWN_RUN)
        result, withheld = self.drive(world)
        self.assertEqual((0, 0), result)
        self.assertEqual([], world.inserted)
        self.assertIn("bags are near full", withheld[0])

    def test_a_fresh_start_with_four_free_slots_each_goes_in(self):
        world = World({n: 4 for n in NAMES}, jobs.TOWN_RUN)
        result, withheld = self.drive(world)
        self.assertEqual((5, 5), result)
        self.assertEqual([], withheld)

    def test_an_armed_campaign_between_the_floor_and_the_band_is_not_held(self):
        world = World({n: 5 for n in NAMES}, ZF)
        result, withheld = self.drive(world)
        self.assertEqual((5, 5), result)
        self.assertEqual([], withheld)


class TheWaitIsSpentInTown(unittest.TestCase):
    """mod-overseer#659. A campaign waiting in town used to leave the family on
    the default `quest` job, and on wow-dev 2026-09-24 the questing rules flew
    the Alliance leader 13,000 yards from his members and sent four Horde
    members off to three zones while their campaigns waited on a vendor."""

    def setUp(self):
        self.clock, self.log, self.since = Clock(), Log(), {}

    def drive(self, world):
        withheld = []
        result = _drive(world, self.clock, self.log, self.since)(withheld)
        return result, withheld

    def test_the_hand_off_writes_town_run_not_quest(self):
        world = World(MEASURED, ZF)
        self.drive(world)
        self.assertEqual({jobs.TOWN_RUN}, {mode for _, mode, _ in world.inserted})
        self.assertNotIn(jobs.DEFAULT, {mode for _, mode, _ in world.inserted})

    def test_a_wait_that_began_on_quest_moves_to_town(self):
        """The measured state: the hold began before this change, on quest."""
        world = World(MEASURED, jobs.DEFAULT)
        result, withheld = self.drive(world)
        self.assertEqual((0, 0), result)
        self.assertEqual(1, len(withheld))
        self.assertEqual(
            [(n, jobs.TOWN_RUN, "overseer:town-first") for n in NAMES], world.inserted
        )
        self.assertTrue(
            [ln for ln in self.log.lines if "wait in town for the campaign" in ln],
            self.log.lines,
        )

    def test_a_fresh_start_short_of_room_waits_in_town(self):
        world = World({n: 3 for n in NAMES}, jobs.DEFAULT)
        self.drive(world)
        self.assertEqual({jobs.TOWN_RUN}, {mode for _, mode, _ in world.inserted})

    def test_only_the_default_job_is_moved(self):
        world = World(MEASURED, jobs.DEFAULT)
        world.jobs.update({"Og": "craft", "Grog": "fish", "Ugga": ""})
        self.drive(world)
        self.assertEqual(
            [("Grug", jobs.TOWN_RUN), ("Bork", jobs.TOWN_RUN), ("Ugga", jobs.TOWN_RUN)],
            [(n, mode) for n, mode, _ in world.inserted],
        )

    def test_no_queued_campaign_no_town_run(self):
        """A council goal withheld with no queue row keeps the old behavior,
        so the release below cannot undo it every cycle."""
        world = World(MEASURED, jobs.DEFAULT, waiting=False)
        self.drive(world)
        self.assertEqual([], world.inserted)


def _leave(world, last_source):
    """bridge._leave_town, run for real against `world`. `last_source` is
    every member's last job source, or a dict of them by name."""
    log = Log()
    sources = last_source if isinstance(last_source, dict) else {}
    ns = {
        "jobs": jobs,
        "log": log,
        "TOWN_FIRST_SOURCE": "overseer:town-first",
        "_campaign_waiting": lambda names: world.waiting,
        "_jobs_of": lambda names: {n: world.jobs[n] for n in names},
        "_queue_stall_floor": lambda names: 0.0,
        "_last_job_source": lambda name: (
            sources.get(name, last_source) if sources else last_source
        ),
        "_insert_job": world.insert_job,
    }
    module = ast.Module(body=[_function("_leave_town")], type_ignores=[])
    exec(compile(module, "bridge.py", "exec"), ns)  # noqa: S102 - bridge.py's own source
    return ns["_leave_town"](list(NAMES), "Grug"), log


class TheFamilyLeavesTownWhenNothingWaits(unittest.TestCase):
    def test_a_finished_campaign_sends_the_family_back_to_quest(self):
        world = World(MEASURED, jobs.TOWN_RUN, waiting=False)
        written, log = _leave(world, "overseer:town-first")
        self.assertEqual(5, written)
        self.assertEqual({jobs.DEFAULT}, set(world.jobs.values()))
        self.assertTrue([ln for ln in log.lines if "no campaign waits" in ln])

    def test_a_waiting_campaign_keeps_it_in_town(self):
        world = World(MEASURED, jobs.TOWN_RUN, waiting=True)
        self.assertEqual(0, _leave(world, "overseer:town-first")[0])
        self.assertEqual([], world.inserted)

    def test_an_operators_town_run_stands(self):
        world = World(MEASURED, jobs.TOWN_RUN, waiting=False)
        self.assertEqual(0, _leave(world, "discord:operator")[0])
        self.assertEqual([], world.inserted)

    def test_an_operators_town_run_on_one_member_stands(self):
        """The leader's order was the bridge's; Og was ordered by a person."""
        world = World(MEASURED, jobs.TOWN_RUN, waiting=False)
        sources = {n: "overseer:town-first" for n in NAMES}
        sources["Og"] = "discord:operator"
        written, _ = _leave(world, sources)
        self.assertEqual(4, written)
        self.assertEqual(jobs.TOWN_RUN, world.jobs["Og"])
        self.assertNotIn("Og", [n for n, _, _ in world.inserted])

    def test_only_the_town_run_rows_go_back(self):
        world = World(MEASURED, jobs.TOWN_RUN, waiting=False)
        world.jobs["Og"] = "craft"
        _leave(world, "overseer:town-first")
        self.assertEqual("craft", world.jobs["Og"])
        self.assertNotIn("Og", [n for n, _, _ in world.inserted])

    def test_the_queue_pass_asks_for_the_release(self):
        body = ast.get_source_segment(BRIDGE, _function("_campaign_queue_once"))
        self.assertIn("await self._leave_town_when_done(fams)", body)
        self.assertLess(
            body.index("_campaign_owns_travel("), body.index("_leave_town_when_done(")
        )
        self.assertLess(
            body.index("_leave_town_when_done("), body.index("if not pending:")
        )


class TheBridgeIsParsedOnce(unittest.TestCase):
    """The bridge source is parsed once, not again for each extracted function."""

    def test_function_selects_without_reparsing_bridge(self):
        with mock.patch.object(
            ast, "parse", side_effect=AssertionError("bridge re-parsed")
        ):
            first = _function("_campaign_queue_once")
            second = _function("_campaign_queue_once")
        self.assertEqual("_campaign_queue_once", first.name)
        self.assertIsNot(first, second)


if __name__ == "__main__":
    unittest.main()
