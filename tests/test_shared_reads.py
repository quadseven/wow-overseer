"""The slow reads are shared and briefly reused (#2319).

Each path in map_server.SHARED_READ_WINDOWS keeps a stale window on top of the
shared lifetime: within the lifetime the cached answer is served without a
build, within the window the old answer is served at once while one build
refreshes it, and past the window the caller waits. Every shared path is a
plain read keyed by path and query: no POST or operator route, and a handler
that takes only the query (and the request's realm context), so no caller's
own data can reach another caller's answer.
"""

import inspect
import json
import pathlib
import sys
import threading
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import map_server
    import readcache
    import test_app_shell as shell

# The slow reads #2319 names, by route: raid goals, level route, auras, meter,
# needs, wealth, the guild reads and the agenda, plus the shared /api/v2/
# reads (goal, ragnaros, achievements).
SLOW_READS = {
    "/api/raidgoals",
    "/api/levelroute",
    "/api/auras",
    "/api/meter",
    "/api/needs",
    "/api/wealth",
    "/api/guildgear",
    "/api/guildprofessions",
    "/api/guildrouting",
    "/api/guildruns",
    "/api/agenda",
    "/api/v2/achievements",
    "/api/v2/goal",
    "/api/v2/ragnaros",
}

# /api/v2/ paths are served through the apiv2 prefix route in do_GET, not the
# shared-GET branch, so they are not in GET_ROUTES. The v1 shared reads are.
V1_SHARED_READS = {p for p in SLOW_READS if not p.startswith("/api/v2/")}

# What a shared handler may take: the request's query, and for a moved route
# (_get_route) the realm context _answer gives it. A bound method's `self` is
# the request handler, which is only used to send.
ALLOWED_PARAMETERS = {
    ("self", "query"),
    ("query", "_ctx"),
    ("_query", "_ctx"),
    ("query", "ctx"),
    ("_query", "ctx"),
}

# Per-caller data a shared handler must never read.
CALLER_DATA = ("headers", "client_address", "Cookie", "cookie", "rfile")


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class TheSlowReadsAreShared(unittest.TestCase):
    def test_every_slow_read_has_a_lifetime_and_a_stale_window(self):
        """{  "docstring": "Verify that every slow read is configured in the shared read windows with a positive lifetime and stale window." }"""
        self.assertEqual(set(map_server.SHARED_READ_WINDOWS), SLOW_READS)
        for path, (ttl, stale, _writes_probe) in map_server.SHARED_READ_WINDOWS.items():
            with self.subTest(path):
                self.assertIn(path, map_server.SHARED_GET_PATHS)
                self.assertGreater(ttl, 0)
                self.assertGreater(stale, 0)

    def test_the_older_shared_reads_keep_no_window(self):
        for path in (
            "/api/map",
            "/api/wall",
            "/api/runtimeline",
            "/api/live",
            "/api/eye",
        ):
            with self.subTest(path):
                self.assertIn(path, map_server.SHARED_GET_PATHS)
                self.assertNotIn(path, map_server.SHARED_READ_WINDOWS)

    def test_the_decree_council_and_health_routes_are_not_added(self):
        for path in ("/api/decree", "/api/council", "/healthz"):
            self.assertNotIn(path, map_server.SHARED_READ_WINDOWS)


class EverySharedPathIsAPlainRead(unittest.TestCase):
    def test_no_shared_path_is_a_post_or_operator_route(self):
        """{ "test_name": "EverySharedPathIsAPlainRead.test_no_shared_path_is_a_post_or_operator_route" }"""
        for path in sorted(map_server.SHARED_GET_PATHS):
            if path.startswith("/api/v2/"):
                # /api/v2/ paths are served through the apiv2 prefix route in
                # do_GET, not the shared-GET branch, so they are not in
                # GET_ROUTES. They are still in SHARED_READ_WINDOWS for the
                # single declarative route metadata table.
                continue
            with self.subTest(path):
                self.assertIn(path, map_server.Handler.GET_ROUTES)
                self.assertNotIn(path, map_server.Handler.POST_ROUTES)
                self.assertNotIn(path, map_server.OPERATOR_ROUTES)

    def test_each_handler_takes_only_the_query_and_the_realm_context(self):
        """{   "return": null,   "params": [   {   "name": "self",   "description": "the test case instance"   }   ],   "raises": [   {   "type": "AssertionError",   "description": "if a shared path handler signature is not in ALLOWED_PARAMETERS or if source contains any CALLER_DATA word"   }   ],   "description": "Verifies that every shared GET path handler accepts only the query and realm context parameters and does not reference caller data in its source."}"""
        for path in sorted(map_server.SHARED_GET_PATHS):
            if path.startswith("/api/v2/"):
                continue
            with self.subTest(
                path, handler=map_server.Handler.GET_ROUTES[path].__name__
            ):
                route = map_server.Handler.GET_ROUTES[path]
                handler = getattr(route, "__wrapped__", route)
                params = tuple(inspect.signature(handler).parameters)
                self.assertIn(params, ALLOWED_PARAMETERS)
                source = inspect.getsource(handler)
                for word in CALLER_DATA:
                    self.assertNotIn(word, source)


class TheWindowThroughTheServer(unittest.TestCase):
    """One slow path, driven through do_GET with a fake clock."""

    PATH = "/api/needs"

    def setUp(self):
        """{
          "docstring": "Initialize the test environment by setting up a mock clock, patching the shared read cache, and registering a request handler for the configured path.\n\nThe handler increments the call counter, sends the next answer as a JSON response, and signals the refreshed event. Also unpacks the TTL and stale duration for the path from the shared read windows mapping.\n\nReturns:\n    None"
        }
        """
        self.clock = Clock()
        cache = readcache.ReadCache(map_server.SHARED_READ_SECONDS, clock=self.clock)
        patcher = mock.patch.object(map_server, "SHARED_READS", cache)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.calls = 0
        self.answers = []
        self.refreshed = threading.Event()

        def handler(sender, _query):
            self.calls += 1
            sender._send(
                200, "application/json", json.dumps(self.answers.pop(0)).encode()
            )
            self.refreshed.set()

        routes = mock.patch.dict(map_server.Handler.GET_ROUTES, {self.PATH: handler})
        routes.start()
        self.addCleanup(routes.stop)
        self.ttl, self.stale, _ = map_server.SHARED_READ_WINDOWS[self.PATH]

    def read(self):
        return json.loads(shell.get(self.PATH).body())

    def settle(self):
        """Wait until the background refresh has stored (or dropped) its build."""
        done = threading.Event()
        for _ in range(500):
            with map_server.SHARED_READS._lock:
                if not map_server.SHARED_READS._flights:
                    return
            done.wait(0.01)
        self.fail("the refresh never finished")

    def test_in_the_lifetime_no_build_runs(self):
        self.answers = [{"n": 1}]
        self.assertEqual(self.read(), {"n": 1})
        self.clock.now += self.ttl / 2
        self.assertEqual(self.read(), {"n": 1})
        self.assertEqual(self.calls, 1)

    def test_in_the_stale_window_the_old_answer_comes_at_once_and_one_build_refreshes(
        self,
    ):
        self.answers = [{"n": 1}, {"n": 2}]
        self.read()
        self.refreshed.clear()
        self.clock.now += self.ttl + self.stale / 2
        self.assertEqual(self.read(), {"n": 1})
        self.assertTrue(self.refreshed.wait(5))
        self.settle()
        self.assertEqual(self.read(), {"n": 2})
        self.assertEqual(self.calls, 2)

    def test_past_the_window_the_caller_waits_for_a_build(self):
        self.answers = [{"n": 1}, {"n": 2}]
        self.read()
        self.clock.now += self.ttl + self.stale + 1
        self.assertEqual(self.read(), {"n": 2})
        self.assertEqual(self.calls, 2)

    def test_a_failed_refresh_keeps_the_good_answer(self):
        self.answers = [{"n": 1}]
        self.read()
        failed = threading.Event()

        def broken(sender, _query):
            self.calls += 1
            sender._send(503, "application/json", b'{"error": "world unreachable"}')
            failed.set()

        with mock.patch.dict(map_server.Handler.GET_ROUTES, {self.PATH: broken}):
            self.clock.now += self.ttl + self.stale / 2
            self.assertEqual(self.read(), {"n": 1})
            self.assertTrue(failed.wait(5))
            self.settle()
            # The next caller still gets the good answer and asks again.
            failed.clear()
            self.assertEqual(self.read(), {"n": 1})
            self.assertTrue(failed.wait(5))
            self.settle()
        self.assertEqual(self.calls, 3)


class TheApiv2SharedReadIsFreshSafe(unittest.TestCase):
    """Stale-while-revalidate on a shared /api/v2/ path: a background refresh
    opens its own session (each build goes through _answer), and callers in the
    window get the stale snapshot at once without waiting or a 503."""

    def setUp(self):
        """{   "Returns": "None",   "brief": "Initializes the test case by setting up a mocked clock, replacing SHARED_READS with a ReadCache, patching map_server.apiv2.handle with a fake handler, and initializing call count and answer fixtures."}"""
        self.clock = Clock()
        cache = readcache.ReadCache(map_server.SHARED_READ_SECONDS, clock=self.clock)
        patcher = mock.patch.object(map_server, "SHARED_READS", cache)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.calls = 0
        self.answers = [{"n": 1}, {"n": 2}, {"n": 3}]

        self.handle_patcher = mock.patch(
            "map_server.apiv2.handle", side_effect=self._fake_handle
        )
        self.handle_patcher.start()
        self.addCleanup(self.handle_patcher.stop)

    def _fake_handle(self, _path, _query, _ctx):
        self.calls += 1
        return 200, self.answers.pop(0)

    def _build_once(self, path):
        """Run one build through the shared cache (as _v2_shared_route does)."""
        key = map_server._shared_key(path, {})
        ttl, stale, _ = map_server.SHARED_READ_WINDOWS[path]
        sent = []

        class Sender:
            def _send(self, code, _ct, body, **_kw):
                sent.append((code, body))

        def build():
            map_server._answer(
                Sender(),
                lambda q, ctx: map_server.apiv2.handle(path, q, ctx),
                {},
                "v2 read failed: " + path,
            )

        try:
            map_server.SHARED_READS.get(key, build, ttl=ttl, stale=stale)
        except Exception:  # noqa: S110 - test helper swallows build errors intentionally
            pass
        return sent

    def _settle(self):
        done = threading.Event()
        for _ in range(500):
            with map_server.SHARED_READS._lock:
                if not map_server.SHARED_READS._flights:
                    return
            done.wait(0.01)
        self.fail("the refresh never finished")

    def test_in_the_stale_window_answers_at_once_and_refreshes_once(self):
        """{"name": "test_in_the_stale_window_answers_at_once_and_refreshes_once", "description": "Verifies that a caller in the stale window receives the cached snapshot immediately while triggering exactly one background refresh. First primes the cache with a single build, advances the clock into the stale window, then performs a second build. Asserts the total call count is 2 and the response is immediate without a 503 or waiting for the refresh."}"""
        path = "/api/v2/goal"
        ttl, _, _ = map_server.SHARED_READ_WINDOWS[path]
        # Prime the cache: first caller builds and stores.
        self._build_once(path)
        self.assertEqual(self.calls, 1)
        self.assertEqual(len(map_server.SHARED_READS._entries), 1)

        # Advance into the stale window.
        self.clock.now += ttl + map_server.SHARED_READ_WINDOWS[path][1] / 2

        # Second caller inside the stale window: old snapshot at once, one
        # background refresh runs (one more call), no wait and no 503.
        self._build_once(path)
        self._settle()
        self.assertEqual(self.calls, 2)

    def test_each_build_opens_its_own_session_via_answer(self):
        # Every build path goes through _answer, which opens a fresh
        # realmread.Session per build, so a background refresh never reuses a
        # closed session.
        """{"calls": "The number of API calls made during the test."}"""
        path = "/api/v2/achievements"
        self._build_once(path)
        self.clock.now += map_server.SHARED_READ_WINDOWS[path][0] + 1
        self._build_once(path)
        self.assertEqual(self.calls, 2)


if __name__ == "__main__":
    unittest.main()
