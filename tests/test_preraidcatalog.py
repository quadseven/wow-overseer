"""Regressions for the cold pre-raid loot catalog on the readiness path (wow-overseer#3900).

A cold catalog build is slow and can time out. These tests pin that a
timeout never reads as a finished plan, that concurrent callers share one
build, that a failure is not stored and is retried only after its backoff,
and that the readiness handler waits for the catalog only briefly and starts
it before its base reads.
"""

import pathlib
import threading
import unittest

import preraid
from preraidcatalog import BUILDING, READY, UNAVAILABLE, CatalogFlight

HERE = pathlib.Path(__file__).resolve().parent
SERVER = (HERE.parent / "map_server.py").read_text(encoding="utf-8")


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class CatalogFlightTests(unittest.TestCase):
    def test_concurrent_callers_share_one_build(self):
        release = threading.Event()
        calls = []

        def build():
            calls.append(1)
            release.wait(5)
            return {"entry": 1}

        flight = CatalogFlight(build, wait=5)
        results = []
        threads = [
            threading.Thread(target=lambda: results.append(flight.get(5)))
            for _ in range(6)
        ]
        for t in threads:
            t.start()
        release.set()
        for t in threads:
            t.join(10)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(results), 6)
        for value, state in results:
            self.assertEqual(state, READY)
            self.assertEqual(value, {"entry": 1})

    def test_bounded_wait_reports_building_then_ready_without_rebuilding(self):
        release = threading.Event()
        calls = []

        def build():
            calls.append(1)
            release.wait(5)
            return {"entry": 2}

        flight = CatalogFlight(build, wait=0.05)
        value, state = flight.get(0.05)
        self.assertEqual((value, state), ({}, BUILDING))
        release.set()
        value, state = flight.get(5)
        self.assertEqual((value, state), ({"entry": 2}, READY))
        value, state = flight.get(5)
        self.assertEqual(state, READY)
        self.assertEqual(len(calls), 1)

    def test_start_never_blocks_the_caller(self):
        gate = threading.Event()
        flight = CatalogFlight(lambda: gate.wait(5) and {"entry": 3}, wait=1)
        started = threading.Event()

        def begin():
            flight.start()
            started.set()

        t = threading.Thread(target=begin)
        t.start()
        self.assertTrue(started.wait(2), "start() blocked on the build")
        gate.set()
        t.join(5)

    def test_failed_build_is_not_stored_and_waits_out_its_backoff(self):
        clock = FakeClock()
        calls = []

        def build():
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("cold read failed")
            return {"entry": 4}

        flight = CatalogFlight(build, wait=5, backoff=60, clock=clock)
        self.assertEqual(flight.get(5), ({}, UNAVAILABLE))
        self.assertEqual(flight.get(5), ({}, UNAVAILABLE))
        self.assertEqual(len(calls), 1, "a failure was rebuilt inside its backoff")
        clock.now += 61
        self.assertEqual(flight.get(5), ({"entry": 4}, READY))
        self.assertEqual(len(calls), 2)

    def test_empty_catalog_is_unavailable_not_a_finished_plan(self):
        calls = []

        def build():
            calls.append(1)
            return {}

        flight = CatalogFlight(build, wait=5, backoff=60, clock=FakeClock())
        self.assertEqual(flight.get(5), ({}, UNAVAILABLE))
        self.assertEqual(flight.get(5), ({}, UNAVAILABLE))
        self.assertEqual(len(calls), 1)

    def test_a_timeout_is_named_as_a_timeout(self):
        class ReadTimeout(Exception):
            pass

        def build():
            exc = ReadTimeout(
                2013, "Lost connection to MySQL server during query (timed out)"
            )
            raise exc

        flight = CatalogFlight(build, wait=5, backoff=60, clock=FakeClock())
        self.assertEqual(flight.get(5), ({}, UNAVAILABLE))
        self.assertEqual(flight.reason, "the read timed out")


class FamilyViewCatalogTests(unittest.TestCase):
    MEMBERS = [{"name": "Alpha", "level": 60}]

    def view(self, catalog):
        return preraid.family_view(
            ["Alpha"], self.MEMBERS, [], {}, [], [], [], catalog=catalog
        )

    def test_unavailable_catalog_is_explicit_and_shows_no_plan(self):
        view = self.view(preraid.CATALOG_UNAVAILABLE)
        self.assertEqual(view["catalog"], UNAVAILABLE)
        self.assertIn("could not be read just now", view["line"])
        self.assertEqual(view["members"], [])
        self.assertEqual(view["runs"], [])
        self.assertEqual(view["closed"], [])

    def test_building_catalog_is_explicit_and_shows_no_plan(self):
        view = self.view(preraid.CATALOG_BUILDING)
        self.assertEqual(view["catalog"], BUILDING)
        self.assertIn("still being read", view["line"])
        self.assertEqual(view["members"], [])

    def test_ready_catalog_with_no_items_keeps_the_realm_message(self):
        view = self.view(preraid.CATALOG_READY)
        self.assertEqual(view["catalog"], READY)
        self.assertIn("could not be read on this realm", view["line"])

    def test_timeout_never_reads_as_complete_preparation(self):
        for catalog in (preraid.CATALOG_UNAVAILABLE, preraid.CATALOG_BUILDING):
            view = self.view(catalog)
            self.assertNotEqual(view["catalog"], READY)
            self.assertFalse(view["members"])
            self.assertTrue(view["line"])

    def test_default_catalog_state_is_ready(self):
        view = preraid.family_view(["Alpha"], self.MEMBERS, [], {}, [], [], [])
        self.assertEqual(view["catalog"], READY)


class ReadinessWiringTests(unittest.TestCase):
    def fn_body(self, name, end):
        return SERVER[SERVER.index(name) : SERVER.index(end, SERVER.index(name))]

    def test_catalog_has_no_process_global_cache_left(self):
        self.assertNotIn("_PRERAID_CATALOG", SERVER)
        self.assertIn("preraidcatalog.CatalogFlight(", SERVER)

    def test_readiness_starts_the_catalog_before_its_base_reads(self):
        body = self.fn_body(
            "def _fetch_raidgoals", "# --- what the guild can make, and what it cannot"
        )
        start = body.index("_CATALOG_FLIGHT.start()")
        base = body.index("with realmread.Session(_connect) as rd:")
        self.assertLess(start, base)

    def test_preraid_reads_the_catalog_through_the_flight_only(self):
        body = self.fn_body("def _fetch_preraid", "# THE METRIC WATCHER")
        self.assertIn("_CATALOG_FLIGHT.get()", body)
        self.assertNotIn("_preraid_catalog(rd)", body)
        self.assertIn('"catalog": state', body)

    def test_catalog_builds_on_its_own_session(self):
        body = self.fn_body("def _build_preraid_catalog", "_CATALOG_FLIGHT = ")
        self.assertIn("realmread.Session(_connect)", body)

    def test_raidgoals_passes_the_catalog_state_to_the_view(self):
        body = self.fn_body("def _raidgoals", '@_get_route("loot query failed")')
        self.assertIn("preraid=preraid.family_view(", body)
        self.assertIn("**prep", body)


if __name__ == "__main__":
    unittest.main()
