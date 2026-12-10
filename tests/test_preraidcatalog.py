"""Regressions for the cold pre-raid loot catalog on the readiness path (wow-overseer#3900).

A cold catalog build is slow and can time out. These tests pin that a
timeout never reads as a finished plan, that concurrent callers share one
build, that a failure is not stored and is retried only after its backoff,
and that the readiness handler waits for the catalog only briefly and starts
it before its base reads.

The fixture tests at the bottom drive the real map_server._fetch_preraid over
the in-memory realm reader, the seam of test_get_handlers.py: a cold, a
timed-out and a warm catalog, and two cold requests sharing one build.
"""

import pathlib
import sys
import threading
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

import preraid
from preraidcatalog import BUILDING, READY, UNAVAILABLE, CatalogFlight

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent
SERVER = (REPO / "map_server.py").read_text(encoding="utf-8")

sys.path.insert(0, str(REPO))
# The fixture tests below drive the real map_server fetch, so map_server is
# imported the way test_get_handlers.py imports it: with the driver stubbed.
with stub_modules(pymysql=PYMYSQL):
    import map_server
    import realmread

    # The rows the in-memory realm answers, shared with test_preraid's own
    # fixtures so the warm scenario plans exactly the loot that file pins.
    import test_preraid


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

    def test_a_build_dying_on_anything_still_releases_its_waiters(self):
        """A build that raises past `Exception` (a fixture escape, a kill
        signal) must leave the same answer as any failure: the flight is
        cleared, the waiters are told, and the backoff applies. A wedged
        flight would hold readiness at `building` until the process restarts."""

        class NotAnError(BaseException):
            pass

        clock = FakeClock()
        calls = []

        def build():
            calls.append(1)
            if len(calls) == 1:
                raise NotAnError("not an Exception subclass")
            return {"entry": 9}

        flight = CatalogFlight(build, wait=5, backoff=60, clock=clock)
        self.assertEqual(flight.get(5), ({}, UNAVAILABLE))
        self.assertEqual(flight.get(5), ({}, UNAVAILABLE))
        self.assertEqual(len(calls), 1, "rebuilt inside the backoff")
        clock.now += 61
        self.assertEqual(flight.get(5), ({"entry": 9}, READY))
        self.assertEqual(len(calls), 2)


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


class ReadinessFetchFixtureTests(unittest.TestCase):
    """GET /api/raidgoals's fetch over the in-memory realm reader.

    The seam of test_get_handlers.py and test_apiv2_goal.py: the real
    map_server._fetch_preraid runs against realmread.Memory, and the catalog
    comes from a CatalogFlight the test controls. A cold, a timed-out and a
    warm build then show what a request on the readiness path would see,
    which the source-shape wiring tests above cannot say.
    """

    NAMES = ["Grug", "Ugga", "Og"]

    @classmethod
    def setUpClass(cls):
        # Keyed by the SQL constants themselves: every one is a template
        # with {holes}, which realmread.Memory matches on any filling.
        cls.answers = {
            preraid.MEMBERS_SQL: test_preraid.member_rows(),
            preraid.WORN_SQL: test_preraid.worn_rows(),
            preraid.PROGRESS_REWARDED_SQL: [],
            preraid.PROGRESS_LOG_SQL: [],
            preraid.PROGRESS_ITEMS_SQL: [],
        }

    def reader(self):
        return realmread.Memory(dict(self.answers))

    def fetch(self, flight, rd):
        with mock.patch.object(map_server, "_CATALOG_FLIGHT", flight):
            return map_server._fetch_preraid(rd, list(self.NAMES))

    def test_a_cold_catalog_answers_the_reads_and_names_the_plan_unready(self):
        gate = threading.Event()

        def build():
            gate.wait(5)
            return test_preraid.catalog()

        rd = self.reader()
        flight = CatalogFlight(build, wait=0.05)
        prep = self.fetch(flight, rd)
        self.assertEqual(prep["catalog"], BUILDING)
        self.assertEqual(prep["items"], {})
        # THE BASE READS STILL RAN while the catalog built: the readiness
        # answer does not wait on the catalog for its own data.
        self.assertEqual(len(rd.asked), 5)
        self.assertTrue(prep["member_rows"], "the roster read did not answer")
        view = preraid.family_view(list(self.NAMES), **prep)
        self.assertIn("still being read", view["line"])
        self.assertEqual(view["members"], [])
        gate.set()

    def test_a_timed_out_catalog_keeps_the_reads_and_never_reads_complete(self):
        def build():
            raise PYMYSQL.err.OperationalError(
                2013, "Lost connection to MySQL server during query (timed out)"
            )

        rd = self.reader()
        flight = CatalogFlight(build, wait=0.05)
        prep = self.fetch(flight, rd)
        self.assertEqual(prep["catalog"], UNAVAILABLE)
        self.assertEqual(prep["items"], {})
        self.assertEqual(flight.reason, "the read timed out")
        self.assertEqual(len(rd.asked), 5)
        self.assertTrue(prep["member_rows"], "the roster read did not answer")
        view = preraid.family_view(list(self.NAMES), **prep)
        self.assertIn("could not be read just now", view["line"])
        self.assertEqual(view["members"], [])
        self.assertNotEqual(view["catalog"], READY)

    def test_a_ready_catalog_reaches_the_view_with_its_loot_and_sources(self):
        found = test_preraid.catalog()
        rd = self.reader()
        flight = CatalogFlight(lambda: dict(found), wait=0.05)
        prep = self.fetch(flight, rd)
        self.assertEqual(prep["catalog"], READY)
        self.assertEqual(prep["items"], found)
        view = preraid.family_view(list(self.NAMES), **prep)
        self.assertIn("Dire Maul", view["line"])
        grug = next(m for m in view["members"] if m["name"] == "Grug")
        # The plan's own loot and its source, the same catalog the flight
        # built, not a view recomputed from anything else.
        self.assertIn("Breastplate of Valor", grug["line"])
        self.assertIn("General Drakkisath", grug["line"])

    def test_two_cold_requests_share_one_build_and_both_land_ready(self):
        gate = threading.Event()
        calls = []

        def build():
            calls.append(1)
            gate.wait(5)
            return test_preraid.catalog()

        flight = CatalogFlight(build, wait=5)
        preps = []

        def request():
            rd = self.reader()
            preps.append(self.fetch(flight, rd))

        threads = [threading.Thread(target=request) for _ in range(2)]
        for t in threads:
            t.start()
        gate.set()
        for t in threads:
            t.join(10)
        self.assertEqual(len(calls), 1, "two cold requests built twice")
        self.assertEqual(len(preps), 2)
        for prep in preps:
            self.assertEqual(prep["catalog"], READY)
            self.assertTrue(prep["items"], "the shared catalog did not land")
            self.assertEqual(len(prep["member_rows"]), 3)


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
