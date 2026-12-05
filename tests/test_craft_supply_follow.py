"""The reagent pass looks again while its own trip is under way (wow-overseer#16).

bridge.py imports discord and cannot be imported here, so the two methods are
compiled out of its source and run against fakes, as test_family_gather_tools
does.
"""

import ast
import asyncio
import math
import os
import pathlib
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import craft_supply
import places

_TREE = ast.parse(
    (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text(
        encoding="utf-8"
    )
)


def load(name, namespace):
    node = next(
        n
        for n in ast.walk(_TREE)
        if isinstance(n, ast.AsyncFunctionDef) and n.name == name
    )
    exec(
        compile(ast.Module(body=[node], type_ignores=[]), "bridge.py", "exec"),
        namespace,
    )
    return namespace[name]


class Clock:
    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    async def sleep(self, seconds):
        self.now += seconds


class WaitingOutTheCycle(unittest.TestCase):
    def wait(self, watch, once, follow="90"):
        clock = Clock()
        looked = []

        async def look(cohort=None):
            looked.append((clock.now, cohort))
            await once(cohort)

        log = Mock()
        run = load(
            "_wait_out_craft_cycle",
            {
                "asyncio": SimpleNamespace(sleep=clock.sleep),
                "time": clock,
                "os": os,
                "log": log,
            },
        )
        owner = SimpleNamespace(_reagent_trips=watch, _craft_supply_once=look)
        with patch.dict(os.environ, {"CRAFT_SUPPLY_FOLLOW_SECONDS": follow}):
            asyncio.run(run(owner, 600.0))
        return clock.now, looked, log

    def test_a_trip_under_way_is_looked_at_again_inside_its_own_lease(self):
        watch = craft_supply.TripWatch(window=600.0)
        watch.aimed(None, None, now=0.0)
        slept, looked, _log = self.wait(watch, AsyncMock())
        self.assertEqual(600.0, slept)
        self.assertEqual([90, 180, 270, 360, 450, 540], [at for at, _ in looked])

    def test_with_no_trip_under_way_the_cycle_is_one_quiet_wait(self):
        slept, looked, _log = self.wait(
            craft_supply.TripWatch(window=600.0), AsyncMock()
        )
        self.assertEqual((600.0, []), (slept, looked))

    def test_only_the_family_on_the_trip_is_looked_at(self):
        jug = SimpleNamespace(key="Jug")
        watch = craft_supply.TripWatch(window=200.0)
        watch.aimed("Jug", jug, now=0.0)
        _slept, looked, _log = self.wait(watch, AsyncMock())
        self.assertEqual([(90, jug), (180, jug)], looked)

    def test_a_failed_look_is_logged_and_the_wait_goes_on(self):
        watch = craft_supply.TripWatch(window=200.0)
        watch.aimed(None, None, now=0.0)
        slept, looked, log = self.wait(watch, AsyncMock(side_effect=RuntimeError()))
        self.assertEqual((600.0, 2), (slept, len(looked)))
        self.assertEqual(2, log.exception.call_count)

    def test_zero_turns_the_earlier_look_off(self):
        watch = craft_supply.TripWatch(window=600.0)
        watch.aimed(None, None, now=0.0)
        slept, looked, _log = self.wait(watch, AsyncMock(), follow="0")
        self.assertEqual((600.0, []), (slept, looked))


class AimingStartsTheWatch(unittest.TestCase):
    def aim(self, taken):
        spot = {"map_id": 0, "pos_x": 0.0, "pos_y": 0.0}
        vendor = craft_supply.VendorSpawn(4561, "Daniel Bartlett", 68, 0, 310.0)
        clock = Clock()
        run = load(
            "_aim_at_reagent_vendor",
            {
                "asyncio": SimpleNamespace(
                    to_thread=lambda f, *a: asyncio.sleep(0, f(*a))
                ),
                "math": math,
                "time": clock,
                "places": places,
                "craft_supply": craft_supply,
                "log": Mock(),
                "_head_now": lambda: "Jug",
                "_fetch_positions": lambda names: {n: spot for n in names},
                "_fetch_reagent_vendors": lambda _spot, _entries: {3371: [vendor]},
            },
        )
        watch = craft_supply.TripWatch(window=600.0)
        owner = SimpleNamespace(
            _reagent_trips=watch, _claim_town_slot=AsyncMock(return_value=taken)
        )
        asyncio.run(run(owner, [craft_supply.Need("Ujja", 3371, "Empty Vial")]))
        return watch.under_way(now=1.0)

    def test_an_aim_that_was_taken_is_watched(self):
        self.assertEqual([(None, None)], self.aim(True))

    def test_an_aim_that_was_refused_is_not(self):
        self.assertEqual([], self.aim(False))


class TheLoopAndTheBridgeAreWired(unittest.TestCase):
    def test_the_loop_waits_through_the_watching_wait(self):
        source = next(
            ast.unparse(n)
            for n in ast.walk(_TREE)
            if isinstance(n, ast.AsyncFunctionDef) and n.name == "_craft_supply_loop"
        )
        self.assertTrue("await self._wait_out_craft_cycle(cycle)" in source)

    def test_the_watch_lasts_as_long_as_the_trips_firm_lease(self):
        made = (
            "self._reagent_trips = craft_supply.TripWatch("
            "TOWN_SLOT_REAGENT_TRIP_LEASE_SECONDS)"
        )
        self.assertTrue(made in ast.unparse(_TREE), made)


if __name__ == "__main__":
    unittest.main()
